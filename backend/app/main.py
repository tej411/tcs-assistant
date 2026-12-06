"""FastAPI app. Run from backend/:  uvicorn app.main:app --reload   ->  http://localhost:8000/docs"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import select

from app.api_admin import router as admin_router
from app.config import settings
from app.db import DecisionRecord, SqlIdempotencyStore, attach_request_number, get_session, init_db
from app.deps import current_user, get_chat_deps, get_servicenow
from app.domain import User
from app.services.chat import SESSIONS, ChatDeps, ChatIn, ChatOut, ChatState, handle_message, run_eligibility
from app.services.status import RequestStatus, describe, get_my_request, list_my_requests
from app.services.submission import SubmissionFailed, submit_request
from app.services.usage import CallContext
from app.servicenow.base import ServiceNowUnavailable
from app.servicenow.query import InvalidQueryValue

log = logging.getLogger(__name__)
STALE_DECISION = timedelta(minutes=10)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


def _rate_key(request: Request) -> str:
    """Rate-limit per user (not per IP: many users can share one corporate IP)."""
    return request.headers.get("X-Demo-User") or (request.client.host if request.client else "anon")


limiter = Limiter(key_func=_rate_key)
app = FastAPI(title="AI ServiceNow Request Assistant", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-Demo-User", "Idempotency-Key"],
    expose_headers=["Content-Disposition"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith(("/docs", "/openapi.json", "/redoc")):
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(ServiceNowUnavailable)
async def servicenow_down(_: Request, exc: ServiceNowUnavailable):
    log.warning("ServiceNow unavailable: %s", exc)
    return JSONResponse(status_code=503, content={"detail": "ServiceNow is temporarily unavailable. "
                                                            "Nothing was lost - please try again."})


@app.exception_handler(InvalidQueryValue)
async def invalid_value(_: Request, exc: InvalidQueryValue):
    return JSONResponse(status_code=400, content={"detail": f"Invalid input: {exc}"})   # T9, before any SN call


app.include_router(admin_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/demo/users")
def demo_users(sn=Depends(get_servicenow)) -> list[dict]:
    """DEMO ONLY: lets the login screen list synthetic users. Remove when real auth is added."""
    users = sn.list_demo_users()
    return [{"key": u.key, "name": u.name, "department": u.department, "title": u.title, "grade": u.grade,
             "is_admin": u.is_admin} for u in users]


@app.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    return {"key": user.key, "name": user.name, "department": user.department, "grade": user.grade,
            "is_admin": user.is_admin}


# ---- Chat ------------------------------------------------------------------------------------
@app.post("/chat", response_model=ChatOut)
@limiter.limit(settings.rate_limit)
def chat(request: Request, body: ChatIn, user: User = Depends(current_user),
         deps: ChatDeps = Depends(get_chat_deps)) -> ChatOut:
    state = SESSIONS.setdefault((user.sys_id, body.session_id), ChatState())
    return handle_message(user, body.session_id, state, body.message, deps)


# ---- Requests ---------------------------------------------------------------------------------
class SubmitIn(BaseModel):
    session_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


class SubmitOut(BaseModel):
    number: str
    approval: str
    message: str


@app.post("/requests", response_model=SubmitOut)
@limiter.limit(settings.rate_limit)
def submit(request: Request, body: SubmitIn,
           idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=64,
                                         pattern=r"^[A-Za-z0-9-]+$"),
           user: User = Depends(current_user), deps: ChatDeps = Depends(get_chat_deps),
           db=Depends(get_session)) -> SubmitOut:
    state = SESSIONS.get((user.sys_id, body.session_id))
    if not state or state.stage != "confirming" or not state.decision or not state.item_key:
        raise HTTPException(status_code=409, detail="Nothing to submit. Start a new request in the chat.")
    item = next(i for i in deps.sn.list_catalog_items() if i.key == state.item_key)

    # Re-check a stale decision (data may have changed since the card was shown)
    if state.decided_at and deps.now() - state.decided_at > STALE_DECISION:
        ctx = CallContext(user.sys_id, user.name, user.department, body.session_id, catalog_item=item.name,
                          intent="REQUEST_ITEM")
        state.decision = run_eligibility(user, item, state, deps, ctx)
        state.decided_at = deps.now()

    decision = state.decision
    try:
        ritm = submit_request(deps.sn, SqlIdempotencyStore(), idempotency_key=idempotency_key, item=item,
                              user=user, collected=state.collected, result=decision)
    except SubmissionFailed:
        raise HTTPException(status_code=503, detail="ServiceNow is temporarily unavailable. "
                                                    "Nothing was lost - please try again.")

    if db.scalar(select(DecisionRecord).where(DecisionRecord.decision_id == decision.decision_id)) is None:
        db.add(DecisionRecord(decision_id=decision.decision_id, user_sys_id=user.sys_id, catalog_item=item.name,
                              decision=decision.decision.value, confidence=decision.confidence,
                              source=decision.source, reasons=decision.reasons,
                              citations=[c.ref for c in decision.citations], ritm_number=ritm.number))
        db.commit()
    try:
        attach_request_number(body.session_id, item.name, ritm.number)
    except Exception:  # noqa: BLE001 - usage bookkeeping must never fail the request
        log.exception("could not link usage rows to %s", ritm.number)

    status = get_my_request(deps.sn, user, ritm.number, deps.now())
    state.reset()
    return SubmitOut(number=ritm.number, approval=ritm.approval,
                     message=describe(status) if status else f"Submitted {ritm.number}.")


def _with_ai_reason(statuses: list[RequestStatus], db) -> list[RequestStatus]:
    numbers = [s.number for s in statuses]
    if not numbers:
        return statuses
    rows = db.scalars(select(DecisionRecord).where(DecisionRecord.ritm_number.in_(numbers))).all()
    reasons = {r.ritm_number: "; ".join(r.reasons) for r in rows}
    for s in statuses:
        s.ai_reason = reasons.get(s.number, "")
    return statuses


@app.get("/requests", response_model=list[RequestStatus])
def my_requests(user: User = Depends(current_user), deps: ChatDeps = Depends(get_chat_deps),
                db=Depends(get_session)):
    return _with_ai_reason(list_my_requests(deps.sn, user, deps.now()), db)


@app.get("/requests/{number}", response_model=RequestStatus)
def my_request(number: str, user: User = Depends(current_user), deps: ChatDeps = Depends(get_chat_deps),
               db=Depends(get_session)):
    status = get_my_request(deps.sn, user, number, deps.now())
    if status is None:
        raise HTTPException(status_code=404, detail="Request not found")   # same answer for "not yours" (T15)
    return _with_ai_reason([status], db)[0]
