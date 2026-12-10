"""Convert ServiceNow Table API records (sysparm_display_value=all) into domain models.

Shared by the mock and the real adapter, so both behave identically.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.domain import Approval, CatalogItem, Ritm, Task, User, Variable

SN_DATETIME = "%Y-%m-%d %H:%M:%S"


def val(field: Any) -> str:
    """Raw value of a field (reference fields are {'value', 'display_value'})."""
    if isinstance(field, dict):
        return str(field.get("value", ""))
    return "" if field is None else str(field)


def disp(field: Any) -> str:
    """Display value of a field."""
    if isinstance(field, dict):
        return str(field.get("display_value", field.get("value", "")))
    return "" if field is None else str(field)


def dt(field: Any) -> datetime | None:
    raw = val(field)
    if not raw:
        return None
    return datetime.strptime(raw, SN_DATETIME).replace(tzinfo=timezone.utc)


def csv_list(field: Any) -> list[str]:
    return [x.strip() for x in val(field).split(",") if x.strip()]


def to_user(r: dict) -> User:
    # Optional fields use .get(): field-level ACLs can hide them from a least-privilege
    # integration user, and the app does not need them to decide anything.
    return User(
        sys_id=val(r["sys_id"]), key=val(r.get("u_key")), name=disp(r["name"]),
        email=val(r.get("email")), department=disp(r.get("department")), title=val(r.get("title")),
        location=disp(r.get("location")), grade=val(r["u_grade"]),
        manager_sys_id=val(r.get("manager")), manager_name=disp(r.get("manager")),
        active=val(r["active"]) == "true", roles=csv_list(r.get("u_app_roles")),
    )


def to_item(r: dict) -> CatalogItem:
    return CatalogItem(
        sys_id=val(r["sys_id"]), key=val(r.get("u_key")), name=val(r["name"]),
        short_description=val(r.get("short_description")), category=disp(r["category"]),
        policy_category=val(r["u_policy_category"]), refresh_months=int(val(r.get("u_refresh_months")) or 0),
        keywords=csv_list(r.get("u_keywords")), duplicate_variables=csv_list(r.get("u_duplicate_variables")),
        variables=[Variable(**v) for v in r.get("variables", [])],
    )


def to_ritm(r: dict) -> Ritm:
    return Ritm(
        sys_id=val(r["sys_id"]), number=val(r["number"]), request_number=disp(r.get("request")),
        item_sys_id=val(r["cat_item"]), item_name=disp(r["cat_item"]),
        requested_for_sys_id=val(r["requested_for"]), opened_at=dt(r["opened_at"]),
        updated_at=dt(r.get("sys_updated_on")), state=val(r["state"]), stage=val(r["stage"]),
        approval=val(r["approval"]), variables={k: str(v) for k, v in r.get("variables", {}).items()},
        correlation_id=val(r.get("correlation_id")),
    )


def to_approval(r: dict) -> Approval:
    return Approval(
        sys_id=val(r["sys_id"]), ritm_sys_id=val(r["sysapproval"]),
        approver_sys_id=val(r["approver"]), approver_name=disp(r["approver"]),
        state=val(r["state"]), created_at=dt(r["sys_created_on"]), updated_at=dt(r.get("sys_updated_on")),
    )


def to_task(r: dict) -> Task:
    return Task(
        sys_id=val(r["sys_id"]), number=val(r["number"]), ritm_sys_id=val(r["request_item"]),
        group=disp(r["assignment_group"]), assignee=disp(r["assigned_to"]),
        state=val(r["state"]), created_at=dt(r["sys_created_on"]),
    )
