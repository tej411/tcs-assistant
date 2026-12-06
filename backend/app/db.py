"""SQLite via SQLAlchemy ORM (parameterised queries only - never build SQL strings)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from sqlalchemy import JSON, Float, Integer, String, UniqueConstraint, create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


class UsageLog(Base):
    """One row per LLM / embedding call (R11). Cost is stored, never recomputed (R12/T20)."""
    __tablename__ = "usage_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(index=True)
    user_sys_id: Mapped[str | None] = mapped_column(String(32), index=True)
    user_name: Mapped[str | None] = mapped_column(String(100))
    department: Mapped[str | None] = mapped_column(String(50), index=True)
    session_id: Mapped[str | None] = mapped_column(String(64))
    request_number: Mapped[str | None] = mapped_column(String(20))
    catalog_item: Mapped[str | None] = mapped_column(String(100), index=True)
    intent: Mapped[str | None] = mapped_column(String(30), index=True)
    stage: Mapped[str] = mapped_column(String(30), index=True)
    model: Mapped[str] = mapped_column(String(60), index=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer)
    completion_tokens: Mapped[int] = mapped_column(Integer)
    total_tokens: Mapped[int] = mapped_column(Integer)
    latency_ms: Mapped[int] = mapped_column(Integer)
    cost: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3))
    error: Mapped[str | None] = mapped_column(String(50))
    synthetic: Mapped[bool] = mapped_column(default=False)


class IdempotencyKey(Base):
    """UNIQUE key -> correlation id: the database guarantees one RITM per click (T11)."""
    __tablename__ = "idempotency_key"
    __table_args__ = (UniqueConstraint("key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(64))
    correlation_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class DecisionRecord(Base):
    """Audit trail of every eligibility decision, also shown on My Requests (AI reason)."""
    __tablename__ = "decision"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    decision_id: Mapped[str] = mapped_column(String(64), unique=True)
    user_sys_id: Mapped[str] = mapped_column(String(32), index=True)
    catalog_item: Mapped[str] = mapped_column(String(100))
    decision: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(20))
    reasons: Mapped[list] = mapped_column(JSON)
    citations: Mapped[list] = mapped_column(JSON)
    ritm_number: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AlertRule(Base):
    """R14: thresholds overall or per user, daily or monthly, on tokens or cost."""
    __tablename__ = "alert_rule"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope: Mapped[str] = mapped_column(String(10))            # overall | user
    user_sys_id: Mapped[str | None] = mapped_column(String(32))  # None + scope=user -> applies to every user
    period: Mapped[str] = mapped_column(String(10))           # daily | monthly
    metric: Mapped[str] = mapped_column(String(10))           # tokens | cost
    threshold: Mapped[float] = mapped_column(Float)


engine = create_engine(settings.database_url, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def init_db(seed_dir: Path | None = None) -> None:
    Base.metadata.create_all(engine)
    seed_dir = seed_dir or settings.data_dir / "usage"
    with SessionLocal() as s:
        if s.scalar(select(func.count()).select_from(UsageLog)) == 0:
            for r in json.loads((seed_dir / "usage_seed.json").read_text()):
                s.add(UsageLog(**{k: v for k, v in r.items() if k not in ("id", "u_synthetic", "timestamp")},
                               timestamp=datetime.strptime(r["timestamp"], "%Y-%m-%d %H:%M:%S"),
                               error=None, synthetic=True))
        if s.scalar(select(func.count()).select_from(AlertRule)) == 0:
            for a in json.loads((seed_dir / "alerts.json").read_text()):
                s.add(AlertRule(scope=a["scope"], user_sys_id=a["user"], period=a["period"],
                                metric=a["metric"], threshold=a["threshold"]))
        s.commit()


def usage_sink(record: dict) -> None:
    """Pass this to UsageLogger(...) so every LLM call is stored."""
    with SessionLocal() as s:
        s.add(UsageLog(**{**record, "timestamp": datetime.strptime(record["timestamp"], "%Y-%m-%d %H:%M:%S")}))
        s.commit()


class SqlIdempotencyStore:
    """Real IdempotencyStore for submit_request(): relies on the UNIQUE constraint."""

    def reserve(self, key: str, correlation_id: str) -> str:
        from sqlalchemy.exc import IntegrityError
        with SessionLocal() as s:
            try:
                s.add(IdempotencyKey(key=key, correlation_id=correlation_id))
                s.commit()
                return correlation_id
            except IntegrityError:
                s.rollback()
                return s.scalar(select(IdempotencyKey.correlation_id).where(IdempotencyKey.key == key))


def attach_request_number(session_id: str, catalog_item: str, number: str) -> None:
    """After a RITM is created, link the session's earlier LLM calls for that item to it (R11)."""
    from sqlalchemy import update
    with SessionLocal() as s:
        s.execute(update(UsageLog)
                  .where(UsageLog.session_id == session_id, UsageLog.catalog_item == catalog_item,
                         UsageLog.request_number.is_(None))
                  .values(request_number=number))
        s.commit()


def get_session():
    """FastAPI dependency: def endpoint(db: Session = Depends(get_session))"""
    with SessionLocal() as s:
        yield s


__all__ = ["Session", "get_session", "init_db", "usage_sink", "SqlIdempotencyStore", "attach_request_number",
           "UsageLog", "IdempotencyKey", "DecisionRecord", "AlertRule"]
