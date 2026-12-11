"""Request status and 'where is it pending' (R10).

Only ever lists requests of the AUTHENTICATED user (T15): we fetch that user's
RITMs and look the number up inside that list, so another user's RITM number
simply returns nothing.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.domain import User
from app.servicenow.base import ServiceNowAdapter

STATE_LABELS = {"-5": "Pending", "1": "Open", "2": "Work in progress", "3": "Closed complete",
                "4": "Closed incomplete", "7": "Closed skipped"}
STAGE_LABELS = {"waiting_for_approval": "Waiting for approval", "request_approved": "Approved",
                "fulfillment": "Fulfilment", "complete": "Completed", "Request Cancelled": "Cancelled"}


class RequestStatus(BaseModel):
    number: str
    request_number: str
    item: str
    submitted: datetime
    state: str
    stage: str
    approval: str
    pending_type: str | None = None          # "approval" | "fulfilment" | None (closed)
    pending_with: list[str] = []             # approver names, or "group / assignee"
    pending_since: datetime | None = None
    pending_hours: float | None = None
    ai_decision: str = ""
    ai_policy_ref: str = ""
    ai_reason: str = ""                      # filled from our decision audit table (DecisionRecord)


def _human(hours: float) -> str:
    if hours < 1:
        return "less than an hour"
    return f"{hours / 24:.1f} days" if hours >= 24 else f"{hours:.0f} hours"


def describe(s: RequestStatus) -> str:
    """One-line chat answer, e.g. for T13/T14."""
    base = f"{s.number} ({s.item}) - {s.state}, stage: {s.stage}."
    if s.pending_type == "approval":
        return f"{base} Waiting for approval from {', '.join(s.pending_with)} for {_human(s.pending_hours)}."
    if s.pending_type == "fulfilment":
        return f"{base} Being fulfilled by {', '.join(s.pending_with)} for {_human(s.pending_hours)}."
    return base


def list_my_requests(sn: ServiceNowAdapter, user: User, now: datetime) -> list[RequestStatus]:
    out = []
    for r in sn.list_ritms_for_user(user.sys_id):
        s = RequestStatus(
            number=r.number, request_number=r.request_number, item=r.item_name, submitted=r.opened_at,
            state=STATE_LABELS.get(r.state, r.state), stage=STAGE_LABELS.get(r.stage, r.stage),
            approval=r.approval, ai_decision=r.variables.get("ai_eligibility", ""),
            ai_policy_ref=r.variables.get("ai_policy_ref", ""),
        )
        if r.is_open and r.approval == "requested":
            pending = [a for a in sn.get_approvals(r.sys_id) if a.state == "requested"]
            if pending:
                # ServiceNow sets the RITM stage to "request_approved" once the parent REQ is approved, even
                # while the item itself still waits for its own approval; show what the user is waiting for.
                s.stage = STAGE_LABELS["waiting_for_approval"]
                s.pending_type = "approval"
                s.pending_with = [a.approver_name for a in pending]
                s.pending_since = min(a.created_at for a in pending)
        elif r.is_open:
            tasks = [t for t in sn.get_tasks(r.sys_id) if t.is_open]
            if tasks:
                t = tasks[0]
                s.pending_type = "fulfilment"
                s.pending_with = [f"{t.group} / {t.assignee or 'unassigned'}"]
                s.pending_since = t.created_at
        if s.pending_since:
            s.pending_hours = round((now - s.pending_since).total_seconds() / 3600, 1)
        out.append(s)
    return out


def get_my_request(sn: ServiceNowAdapter, user: User, number: str, now: datetime) -> RequestStatus | None:
    number = number.strip().upper()
    return next((s for s in list_my_requests(sn, user, now) if s.number == number), None)
