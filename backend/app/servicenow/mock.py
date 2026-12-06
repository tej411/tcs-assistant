"""Mock ServiceNow adapter: serves the synthetic JSON in data/servicenow/.

Used for unit tests and offline demos (PRD: "keep a mock ServiceNow adapter
serving the same data"). It also simulates the Flow Designer approval flow, so
newly created requests show realistic status.

Test helpers:
  fail_next=N             -> next N calls raise ServiceNowUnavailable (503)   (T12)
  lose_response_next=True -> next order_now creates the RITM but then raises 503
                             (the dangerous case for duplicates)               (T12)
  calls                   -> number of calls that reached "ServiceNow"         (T9)
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from app.domain import Approval, CatalogItem, Ritm, Task, User
from app.servicenow import mapping
from app.servicenow.base import ServiceNowAdapter, ServiceNowUnavailable
from app.servicenow.query import validate_email, validate_sys_id, validate_value

FULFILMENT_GROUPS = {
    "Hardware": "IT Hardware Fulfilment",
    "Software": "Software Licensing",
    "Access": "Identity and Access Management",
    "Facilities": "Facilities",
}
TABLES = ["sys_user", "sc_cat_item", "sc_request", "sc_req_item", "sysapproval_approver", "sc_task"]


def _now() -> str:
    return datetime.now(timezone.utc).strftime(mapping.SN_DATETIME)


class MockServiceNow(ServiceNowAdapter):
    def __init__(self, data_dir: Path, fail_next: int = 0, lose_response_next: bool = False):
        self.tables: dict[str, list[dict]] = {}
        for t in TABLES:
            raw = json.loads((data_dir / "servicenow" / f"{t}.json").read_text(encoding="utf-8"))
            self.tables[t] = copy.deepcopy(raw["result"])
        self.fail_next = fail_next
        self.lose_response_next = lose_response_next
        self.calls = 0
        self.work_notes: dict[str, list[str]] = {}

    # -- helpers ------------------------------------------------------------
    def _call(self) -> None:
        """Every public method calls this AFTER input validation."""
        self.calls += 1
        if self.fail_next > 0:
            self.fail_next -= 1
            raise ServiceNowUnavailable("503 Service Unavailable (simulated)")

    def _next_number(self, table: str, prefix: str) -> str:
        nums = [int(r["number"][len(prefix):]) for r in self.tables[table] if r["number"].startswith(prefix)]
        return f"{prefix}{(max(nums) + 1 if nums else 10001):07d}"

    @staticmethod
    def _new_sys_id() -> str:
        import uuid
        return uuid.uuid4().hex

    # -- reads --------------------------------------------------------------
    def get_user(self, sys_id: str) -> User | None:
        validate_sys_id(sys_id)
        self._call()
        rec = next((u for u in self.tables["sys_user"] if u["sys_id"] == sys_id), None)
        return mapping.to_user(rec) if rec else None

    def get_user_by_email(self, email: str) -> User | None:
        validate_email(email)
        self._call()
        rec = next((u for u in self.tables["sys_user"] if u["email"].lower() == email.lower()), None)
        return mapping.to_user(rec) if rec else None

    def get_user_by_key(self, key: str) -> User | None:
        """Demo-only helper (U01, U02, ...)."""
        rec = next((u for u in self.tables["sys_user"] if u.get("u_key") == key), None)
        return mapping.to_user(rec) if rec else None

    def list_demo_users(self) -> list[User]:
        """Demo login screen: active synthetic users."""
        users = [mapping.to_user(r) for r in self.tables["sys_user"] if r.get("u_synthetic") == "true"]
        return sorted((u for u in users if u.active), key=lambda u: u.key)

    def list_catalog_items(self) -> list[CatalogItem]:
        self._call()
        return [mapping.to_item(r) for r in self.tables["sc_cat_item"] if r.get("active") == "true"]

    def list_ritms_for_user(self, user_sys_id: str) -> list[Ritm]:
        validate_sys_id(user_sys_id)
        self._call()
        recs = [r for r in self.tables["sc_req_item"] if mapping.val(r["requested_for"]) == user_sys_id]
        return sorted((mapping.to_ritm(r) for r in recs), key=lambda x: x.opened_at, reverse=True)

    def get_approvals(self, ritm_sys_id: str) -> list[Approval]:
        validate_sys_id(ritm_sys_id)
        self._call()
        return [mapping.to_approval(r) for r in self.tables["sysapproval_approver"]
                if mapping.val(r["sysapproval"]) == ritm_sys_id]

    def get_tasks(self, ritm_sys_id: str) -> list[Task]:
        validate_sys_id(ritm_sys_id)
        self._call()
        return [mapping.to_task(r) for r in self.tables["sc_task"]
                if mapping.val(r["request_item"]) == ritm_sys_id]

    def find_ritm_by_correlation_id(self, correlation_id: str) -> Ritm | None:
        validate_value(correlation_id)
        self._call()
        rec = next((r for r in self.tables["sc_req_item"] if r.get("correlation_id") == correlation_id), None)
        return mapping.to_ritm(rec) if rec else None

    # -- writes -------------------------------------------------------------
    def order_now(self, item_sys_id: str, requested_for: str, variables: dict[str, str],
                  correlation_id: str) -> Ritm:
        validate_sys_id(item_sys_id)
        validate_sys_id(requested_for)
        validate_value(correlation_id)
        # Variable values go in the JSON body (not in a query string), so '^' is harmless there.
        self._call()

        item = next(r for r in self.tables["sc_cat_item"] if r["sys_id"] == item_sys_id)
        user = next(r for r in self.tables["sys_user"] if r["sys_id"] == requested_for)
        now = _now()
        req_id, ritm_id = self._new_sys_id(), self._new_sys_id()
        req_no = self._next_number("sc_request", "REQ")
        ritm_no = self._next_number("sc_req_item", "RITM")
        self.tables["sc_request"].append({
            "sys_id": req_id, "number": req_no, "opened_at": now,
            "requested_for": {"value": requested_for, "display_value": user["name"]},
        })
        ritm = {
            "sys_id": ritm_id, "number": ritm_no,
            "request": {"value": req_id, "display_value": req_no},
            "cat_item": {"value": item_sys_id, "display_value": item["name"]},
            "requested_for": {"value": requested_for, "display_value": user["name"]},
            "opened_at": now, "sys_created_on": now, "sys_updated_on": now,
            "state": "1", "stage": "waiting_for_approval", "approval": "requested",
            "variables": dict(variables), "correlation_id": correlation_id,
        }
        self.tables["sc_req_item"].append(ritm)
        self._simulate_flow(ritm, item, user)

        if self.lose_response_next:
            self.lose_response_next = False
            raise ServiceNowUnavailable("503 after create (simulated lost response)")
        return mapping.to_ritm(ritm)

    def _simulate_flow(self, ritm: dict, item: dict, user: dict) -> None:
        """Mimics the Flow Designer flow: auto-approve ELIGIBLE, otherwise Ask for Approval."""
        v = ritm["variables"]
        try:
            confidence = float(v.get("ai_confidence") or 0)
        except ValueError:
            confidence = 0.0
        eligible = v.get("ai_eligibility") == "ELIGIBLE" and confidence >= 0.85 and bool(v.get("ai_policy_ref"))
        now = _now()
        if eligible:
            ritm.update(approval="approved", stage="fulfillment", state="1")
            group = FULFILMENT_GROUPS.get(mapping.disp(item["category"]), "Service Desk")
            self.tables["sc_task"].append({
                "sys_id": self._new_sys_id(), "number": self._next_number("sc_task", "SCTASK"),
                "request_item": {"value": ritm["sys_id"], "display_value": ritm["number"]},
                "assignment_group": {"value": "", "display_value": group},
                "assigned_to": {"value": "", "display_value": ""},
                "state": "1", "sys_created_on": now,
            })
        else:
            mgr = user.get("manager") or {}
            self.tables["sysapproval_approver"].append({
                "sys_id": self._new_sys_id(),
                "sysapproval": {"value": ritm["sys_id"], "display_value": ritm["number"]},
                "approver": {"value": mapping.val(mgr), "display_value": mapping.disp(mgr) or "Service Desk"},
                "state": "requested", "sys_created_on": now, "sys_updated_on": now,
            })

    def add_work_note(self, ritm_sys_id: str, note: str) -> None:
        validate_sys_id(ritm_sys_id)
        self._call()
        self.work_notes.setdefault(ritm_sys_id, []).append(note)
