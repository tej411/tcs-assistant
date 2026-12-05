"""Token usage capture (R11) and cost calculation (R12).

- Cost is computed AT LOG TIME with the price valid on that date and stored on
  the record, so later price changes never alter history (T20).
- Logging must never block or break the user flow: every failure is swallowed
  and written to the application log.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

STAGES = ("intent", "slot_extraction", "rag_embedding", "rag_retrieval", "eligibility")


@dataclass(frozen=True)
class Price:
    model: str
    input_per_1k: float
    output_per_1k: float
    currency: str
    effective_from: date


class PriceTable:
    def __init__(self, prices: list[Price]):
        self.prices = prices

    @classmethod
    def from_json(cls, path: Path) -> "PriceTable":
        rows = json.loads(path.read_text(encoding="utf-8"))
        return cls([Price(r["model"], r["input_per_1k"], r["output_per_1k"], r["currency"],
                          date.fromisoformat(r["effective_from"])) for r in rows])

    def price_for(self, model: str, on: date) -> Price | None:
        rows = [p for p in self.prices if p.model == model and p.effective_from <= on]
        return max(rows, key=lambda p: p.effective_from) if rows else None

    def cost(self, model: str, prompt_tokens: int, completion_tokens: int, on: date) -> tuple[float, str]:
        p = self.price_for(model, on)
        if p is None:
            return 0.0, "EUR"   # unknown model: cost 0, flagged in the record
        return (prompt_tokens / 1000 * p.input_per_1k + completion_tokens / 1000 * p.output_per_1k,
                p.currency)


@dataclass
class CallContext:
    """Who/what an LLM call belongs to. Built from the authenticated user, never from chat text."""
    user_sys_id: str
    user_name: str
    department: str
    session_id: str
    request_number: str | None = None
    catalog_item: str | None = None
    intent: str | None = None


class UsageLogger:
    def __init__(self, prices: PriceTable, sink: Callable[[dict], None]):
        self.prices = prices
        self.sink = sink     # e.g. a function that inserts into the usage DB table

    def log(self, *, ctx: CallContext | None, stage: str, model: str, prompt_tokens: int,
            completion_tokens: int, latency_ms: int, error: str | None = None) -> None:
        try:
            now = datetime.now(timezone.utc)
            cost, currency = self.prices.cost(model, prompt_tokens, completion_tokens, now.date())
            self.sink({
                "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
                "user_sys_id": ctx.user_sys_id if ctx else None,
                "user_name": ctx.user_name if ctx else None,
                "department": ctx.department if ctx else None,
                "session_id": ctx.session_id if ctx else None,
                "request_number": ctx.request_number if ctx else None,
                "catalog_item": ctx.catalog_item if ctx else None,
                "intent": ctx.intent if ctx else None,
                "stage": stage,
                "model": model,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
                "latency_ms": latency_ms,
                "cost": round(cost, 8),
                "currency": currency,
                "error": error,
            })
        except Exception:  # noqa: BLE001 - logging must never break the user flow
            log.exception("usage logging failed (ignored)")
