"""Admin-only usage dashboard API (R13), alerts (R14). Every route requires the admin role (T19).

All queries use the SQLAlchemy ORM (parameterised); filters are shared by every endpoint.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Select, distinct, func, select

from app.db import AlertRule, UsageLog, get_session
from app.deps import require_admin
from app.services.usage import STAGES

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])
RAG_STAGES = ["rag_embedding", "rag_retrieval"]


class UsageFilter(BaseModel):
    date_from: date | None = None
    date_to: date | None = None
    catalog_item: str | None = Field(None, max_length=100)
    user: str | None = Field(None, max_length=32, description="user sys_id")
    department: str | None = Field(None, max_length=50)
    intent: str | None = Field(None, max_length=30)
    stage: str | None = Field(None, max_length=30, description="a pipeline stage, or 'rag' for all RAG stages")
    model: str | None = Field(None, max_length=60)


def usage_filter(date_from: date | None = None, date_to: date | None = None, catalog_item: str | None = None,
                 user: str | None = None, department: str | None = None, intent: str | None = None,
                 stage: str | None = None, model: str | None = None) -> UsageFilter:
    if stage and stage != "rag" and stage not in STAGES:
        raise HTTPException(status_code=422, detail=f"Unknown stage. Use one of {list(STAGES)} or 'rag'.")
    return UsageFilter(date_from=date_from, date_to=date_to, catalog_item=catalog_item, user=user,
                       department=department, intent=intent, stage=stage, model=model)


def apply_filters(q: Select, f: UsageFilter) -> Select:
    if f.date_from:
        q = q.where(UsageLog.timestamp >= datetime.combine(f.date_from, datetime.min.time()))
    if f.date_to:
        q = q.where(UsageLog.timestamp < datetime.combine(f.date_to + timedelta(days=1), datetime.min.time()))
    if f.catalog_item:
        q = q.where(UsageLog.catalog_item == f.catalog_item)
    if f.user:
        q = q.where(UsageLog.user_sys_id == f.user)
    if f.department:
        q = q.where(UsageLog.department == f.department)
    if f.intent:
        q = q.where(UsageLog.intent == f.intent)
    if f.stage == "rag":                                       # T17: "RAG" = embedding + retrieval
        q = q.where(UsageLog.stage.in_(RAG_STAGES))
    elif f.stage:
        q = q.where(UsageLog.stage == f.stage)
    if f.model:
        q = q.where(UsageLog.model == f.model)
    return q


TOKENS, COST = func.coalesce(func.sum(UsageLog.total_tokens), 0), func.coalesce(func.sum(UsageLog.cost), 0.0)


@router.get("/ping")
def ping() -> dict:
    return {"ok": True}


@router.get("/usage/options")
def options(db=Depends(get_session)) -> dict:
    """Values for the dashboard's filter dropdowns."""
    def values(col):
        return list(db.scalars(select(col).where(col.is_not(None)).distinct().order_by(col)).all())
    users = db.execute(select(UsageLog.user_sys_id, UsageLog.user_name).where(UsageLog.user_sys_id.is_not(None))
                       .group_by(UsageLog.user_sys_id, UsageLog.user_name).order_by(UsageLog.user_name)).all()
    return {"catalog_items": values(UsageLog.catalog_item), "departments": values(UsageLog.department),
            "intents": values(UsageLog.intent), "stages": list(STAGES), "models": values(UsageLog.model),
            "users": [{"sys_id": u, "name": n} for u, n in users]}


@router.get("/usage/summary")
def summary(f: UsageFilter = Depends(usage_filter), db=Depends(get_session)) -> dict:
    tokens, cost, calls, prompt, completion = db.execute(apply_filters(select(
        TOKENS, COST, func.count(UsageLog.id),
        func.coalesce(func.sum(UsageLog.prompt_tokens), 0), func.coalesce(func.sum(UsageLog.completion_tokens), 0)),
        f)).one()
    req_cost, requests = db.execute(apply_filters(select(COST, func.count(distinct(UsageLog.request_number)))
                                                  .where(UsageLog.request_number.is_not(None)), f)).one()
    return {"total_tokens": int(tokens), "prompt_tokens": int(prompt), "completion_tokens": int(completion),
            "total_cost": round(float(cost), 6), "currency": "EUR", "calls": calls, "requests": requests,
            "avg_cost_per_request": round(float(req_cost) / requests, 6) if requests else 0.0}


@router.get("/usage/trend")
def trend(f: UsageFilter = Depends(usage_filter), db=Depends(get_session)) -> list[dict]:
    day = func.date(UsageLog.timestamp)
    rows = db.execute(apply_filters(select(day, TOKENS, COST, func.count(UsageLog.id)), f)
                      .group_by(day).order_by(day)).all()
    return [{"date": str(d), "tokens": int(t), "cost": round(float(c), 6), "calls": n} for d, t, c, n in rows]


@router.get("/usage/top-users")
def top_users(f: UsageFilter = Depends(usage_filter), limit: int = Query(10, ge=1, le=50),
              db=Depends(get_session)) -> list[dict]:
    rows = db.execute(apply_filters(select(UsageLog.user_sys_id, UsageLog.user_name, UsageLog.department,
                                           TOKENS, COST, func.count(distinct(UsageLog.request_number))), f)
                      .where(UsageLog.user_sys_id.is_not(None))
                      .group_by(UsageLog.user_sys_id, UsageLog.user_name, UsageLog.department)
                      .order_by(COST.desc()).limit(limit)).all()
    return [{"sys_id": u, "name": n, "department": d, "tokens": int(t), "cost": round(float(c), 6), "requests": r}
            for u, n, d, t, c, r in rows]


@router.get("/usage/top-items")
def top_items(f: UsageFilter = Depends(usage_filter), db=Depends(get_session)) -> list[dict]:
    rows = db.execute(apply_filters(select(UsageLog.catalog_item, TOKENS, COST, func.count(UsageLog.id)), f)
                      .where(UsageLog.catalog_item.is_not(None))
                      .group_by(UsageLog.catalog_item).order_by(COST.desc())).all()
    return [{"catalog_item": i, "tokens": int(t), "cost": round(float(c), 6), "calls": n} for i, t, c, n in rows]


@router.get("/usage/by-stage")
def by_stage(f: UsageFilter = Depends(usage_filter), db=Depends(get_session)) -> list[dict]:
    rows = db.execute(apply_filters(select(UsageLog.stage, TOKENS, COST, func.count(UsageLog.id)), f)
                      .group_by(UsageLog.stage).order_by(COST.desc())).all()
    return [{"stage": s, "tokens": int(t), "cost": round(float(c), 6), "calls": n} for s, t, c, n in rows]


CALL_FIELDS = ["id", "timestamp", "user_name", "department", "session_id", "request_number", "catalog_item",
               "intent", "stage", "model", "prompt_tokens", "completion_tokens", "total_tokens", "latency_ms",
               "cost", "currency", "error"]


def _row(r: UsageLog) -> dict:
    d = {k: getattr(r, k) for k in CALL_FIELDS}
    d["timestamp"] = r.timestamp.strftime("%Y-%m-%d %H:%M:%S")
    return d


@router.get("/usage/calls")
def calls(f: UsageFilter = Depends(usage_filter), page: int = Query(1, ge=1),
          page_size: int = Query(50, ge=1, le=200), db=Depends(get_session)) -> dict:
    total = db.scalar(apply_filters(select(func.count(UsageLog.id)), f))
    rows = db.scalars(apply_filters(select(UsageLog), f).order_by(UsageLog.timestamp.desc())
                      .offset((page - 1) * page_size).limit(page_size)).all()
    return {"total": total, "page": page, "page_size": page_size, "rows": [_row(r) for r in rows]}


def _csv_safe(v) -> str:
    """Prevent CSV/Excel formula injection: cells starting with = + - @ are prefixed with '."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


@router.get("/usage/export.csv")
def export_csv(f: UsageFilter = Depends(usage_filter), db=Depends(get_session)):
    rows = db.scalars(apply_filters(select(UsageLog), f).order_by(UsageLog.timestamp)).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CALL_FIELDS)
    for r in rows:
        w.writerow([_csv_safe(v) for v in _row(r).values()])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=usage.csv"})


# ---- Alerts (R14) --------------------------------------------------------------------------------
class AlertIn(BaseModel):
    scope: str = Field(pattern="^(overall|user)$")
    user_sys_id: str | None = Field(None, pattern="^[0-9a-f]{32}$")
    period: str = Field(pattern="^(daily|monthly)$")
    metric: str = Field(pattern="^(tokens|cost)$")
    threshold: float = Field(gt=0)


def _alert_dict(a: AlertRule) -> dict:
    return {"id": a.id, "scope": a.scope, "user_sys_id": a.user_sys_id, "period": a.period,
            "metric": a.metric, "threshold": a.threshold}


@router.get("/alerts")
def list_alerts(db=Depends(get_session)) -> list[dict]:
    return [_alert_dict(a) for a in db.scalars(select(AlertRule).order_by(AlertRule.id)).all()]


@router.post("/alerts", status_code=201)
def create_alert(body: AlertIn, db=Depends(get_session)) -> dict:
    a = AlertRule(**body.model_dump())
    db.add(a)
    db.commit()
    return _alert_dict(a)


@router.delete("/alerts/{alert_id}", status_code=204)
def delete_alert(alert_id: int, db=Depends(get_session)) -> None:
    a = db.get(AlertRule, alert_id)
    if a is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    db.delete(a)
    db.commit()


@router.get("/alerts/breaches")
def breaches(db=Depends(get_session)) -> list[dict]:
    out = []
    for a in db.scalars(select(AlertRule)).all():
        period = (func.date(UsageLog.timestamp) if a.period == "daily"
                  else func.strftime("%Y-%m", UsageLog.timestamp))
        value = TOKENS if a.metric == "tokens" else COST
        cols = [period, value]
        group = [period]
        if a.scope == "user":
            cols += [UsageLog.user_sys_id, UsageLog.user_name]
            group += [UsageLog.user_sys_id, UsageLog.user_name]
        q = select(*cols).group_by(*group).having(value > a.threshold)
        if a.scope == "user" and a.user_sys_id:
            q = q.where(UsageLog.user_sys_id == a.user_sys_id)
        if a.scope == "user":
            q = q.where(UsageLog.user_sys_id.is_not(None))
        for row in db.execute(q).all():
            out.append({"alert_id": a.id, "scope": a.scope, "period": a.period, "metric": a.metric,
                        "threshold": a.threshold, "when": str(row[0]),
                        "value": round(float(row[1]), 6),
                        "user_sys_id": row[2] if a.scope == "user" else None,
                        "user_name": row[3] if a.scope == "user" else None})
    return sorted(out, key=lambda b: b["when"], reverse=True)
