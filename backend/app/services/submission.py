"""Request creation (R7) + audit note (R9): idempotent and retry-safe.

T11 double-click: the frontend sends the same idempotency key twice.
T12 ServiceNow 503: we retry, and before every retry we check whether the
previous attempt actually created the RITM (correlation_id = ai_decision_id),
so a lost response can never create a duplicate.

In the real app, IdempotencyStore is a DB table with a UNIQUE constraint on the
key (see the plan). The in-memory version below is for tests and the prototype.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Protocol

from app.domain import CatalogItem, EligibilityResult, Ritm, User
from app.servicenow.base import ServiceNowAdapter, ServiceNowUnavailable

log = logging.getLogger(__name__)


class SubmissionFailed(Exception):
    """ServiceNow stayed unavailable. Show a friendly 'try again later' message."""


class IdempotencyStore(Protocol):
    def reserve(self, key: str, correlation_id: str) -> str:
        """Atomically store key -> correlation_id if the key is new.
        Returns the correlation_id that is stored for the key (existing one if repeated)."""


class InMemoryIdempotencyStore:
    def __init__(self):
        self._data: dict[str, str] = {}
        self._lock = threading.Lock()

    def reserve(self, key: str, correlation_id: str) -> str:
        with self._lock:
            return self._data.setdefault(key, correlation_id)


def build_variables(item: CatalogItem, collected: dict[str, str], result: EligibilityResult) -> dict[str, str]:
    allowed = {v.name for v in item.user_variables}
    variables = {k: v for k, v in collected.items() if k in allowed}
    variables.update({
        "ai_eligibility": result.decision.value,          # ELIGIBLE only if the auto-approve rule passed
        "ai_confidence": f"{result.confidence:.2f}",
        "ai_policy_ref": result.policy_refs,
        "ai_decision_id": result.decision_id,
    })
    return variables


def work_note(result: EligibilityResult) -> str:
    route = "auto-approval" if result.auto_approve else "approval workflow"
    return (f"[AI Request Assistant] Decision: {result.decision.value} (confidence {result.confidence:.2f}, "
            f"source {result.source}, id {result.decision_id}). Routed to {route}.\n"
            f"Reasons: {'; '.join(result.reasons) or '-'}\n"
            f"Policy citations: {result.policy_refs or 'none'}")


def submit_request(sn: ServiceNowAdapter, store: IdempotencyStore, *, idempotency_key: str,
                   item: CatalogItem, user: User, collected: dict[str, str], result: EligibilityResult,
                   attempts: int = 3, backoff_s: float = 0.5,
                   sleep: Callable[[float], None] = time.sleep) -> Ritm:
    correlation_id = store.reserve(idempotency_key, result.decision_id)

    # Repeated key (double-click / page refresh): return what already exists.
    existing = _safe_find(sn, correlation_id)
    if existing:
        return existing

    variables = build_variables(item, collected, result)
    variables["ai_decision_id"] = correlation_id
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            ritm = sn.order_now(item.sys_id, user.sys_id, variables, correlation_id)
            break
        except ServiceNowUnavailable as e:
            last_error = e
            log.warning("order_now attempt %s/%s failed: %s", attempt, attempts, e)
            sleep(backoff_s * 2 ** (attempt - 1))
            existing = _safe_find(sn, correlation_id)    # did the failed call actually create it?
            if existing:
                ritm = existing
                break
    else:
        raise SubmissionFailed("ServiceNow is unavailable, please try again later.") from last_error

    try:
        sn.add_work_note(ritm.sys_id, work_note(result))
    except ServiceNowUnavailable:
        log.error("work note failed for %s; queue it for retry", ritm.number)
    return ritm


def _safe_find(sn: ServiceNowAdapter, correlation_id: str) -> Ritm | None:
    try:
        return sn.find_ritm_by_correlation_id(correlation_id)
    except ServiceNowUnavailable:
        return None
