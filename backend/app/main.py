"""FastAPI app. Run from backend/:  uvicorn app.main:app --reload   ->  http://localhost:8000/docs"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from app.deps import current_user, get_servicenow, require_admin
from app.domain import User
from app.services.status import RequestStatus, get_my_request, list_my_requests

app = FastAPI(title="AI ServiceNow Request Assistant")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Demo-User", "Idempotency-Key"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith(("/docs", "/openapi.json", "/redoc")):
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    return {"name": user.name, "department": user.department, "grade": user.grade, "is_admin": user.is_admin}


@app.get("/requests", response_model=list[RequestStatus])
def my_requests(user: User = Depends(current_user), sn=Depends(get_servicenow)):
    return list_my_requests(sn, user, datetime.now(timezone.utc))


@app.get("/requests/{number}", response_model=RequestStatus)
def my_request(number: str, user: User = Depends(current_user), sn=Depends(get_servicenow)):
    status = get_my_request(sn, user, number, datetime.now(timezone.utc))
    if status is None:
        raise HTTPException(status_code=404, detail="Request not found")   # same answer for "not yours" (T15)
    return status


@app.get("/admin/ping")
def admin_ping(user: User = Depends(require_admin)) -> dict:
    return {"ok": True, "admin": user.name}

# TODO (see PLANE_PLAN.md): POST /chat, POST /requests (submit), /admin/usage, /admin/usage/export.csv, alerts
