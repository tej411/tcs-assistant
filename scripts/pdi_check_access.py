"""Check that the app's integration user can read everything the app needs.

Run from the repo root (venv active), after seeding and creating the integration user:
    python scripts/pdi_check_access.py

Uses SERVICENOW_INSTANCE_URL / SERVICENOW_USERNAME / SERVICENOW_PASSWORD (+ client id/secret if set)
from .env: exactly the credentials the app will use. Read-only: makes no changes.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings  # noqa: E402  (reads .env)
from app.servicenow.real import RealServiceNow  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str, fn) -> None:
    try:
        ok, detail = fn()
    except Exception as e:  # noqa: BLE001 - report every failure, keep going
        ok, detail = False, f"{type(e).__name__}: {str(e)[:160]}"
    results.append((name, ok, detail))
    print(f"{'OK  ' if ok else 'FAIL'} {name}: {detail}")


def main() -> None:
    s = settings
    if not (s.servicenow_instance_url and s.servicenow_username and s.servicenow_password):
        sys.exit("Set SERVICENOW_INSTANCE_URL, SERVICENOW_USERNAME and SERVICENOW_PASSWORD in .env first.")
    sn = RealServiceNow.from_settings(s)
    print(f"Instance {s.servicenow_instance_url} as {s.servicenow_username} "
          f"({'OAuth' if s.servicenow_client_id else 'basic auth'})\n")

    state = {}

    def user():
        u = sn.get_user_by_key("U09")
        state["sara"] = u
        return (u is not None and u.grade == "C3", f"{u.name}, {u.department}, {u.grade}" if u else "not found")

    def table(name, query):
        def run():
            rows = sn._table(name, query, "sys_id", 5)
            return (bool(rows), f"{len(rows)} row(s) readable")
        return run

    def catalog():
        items = sn.list_catalog_items()
        vars_ = sum(len(i.user_variables) for i in items)
        choices = sum(len(v.choices) for i in items for v in i.variables)
        return (len(items) == 5 and vars_ > 0 and choices > 0,
                f"{len(items)} items, {vars_} variables, {choices} choices")

    def ritms():
        rs = sn.list_ritms_for_user(state["sara"].sys_id)
        state["r04"] = next((r for r in rs if r.number == "RITM0010004"), None)
        return (state["r04"] is not None, f"{len(rs)} request(s): {', '.join(r.number for r in rs)}")

    def approvals():
        a = sn.get_approvals(state["r04"].sys_id)
        state["appr"] = a[0] if a else None
        return (bool(a), ", ".join(f"{x.approver_name} ({x.state})" for x in a) or "none")

    def tasks():
        jesse = sn.get_user_by_key("U10")
        r05 = next(r for r in sn.list_ritms_for_user(jesse.sys_id) if r.number == "RITM0010005")
        t = sn.get_tasks(r05.sys_id)
        return (bool(t), ", ".join(f"{x.number}: {x.group} / {x.assignee}" for x in t) or "none")

    check("read user profile (sys_user)", user)
    check("read sc_cat_item", table("sc_cat_item", "u_synthetic=true"))

    def item_keys():
        items = sn.list_catalog_items()           # raises if a key is empty or repeated
        return (len(items) == 5, ", ".join(f"{i.key}={i.name}" for i in items))

    check("catalog item keys (u_key)", item_keys)
    # Variables and choices come from the Service Catalog API, not the raw
    # item_option_new / question_choice tables, so the integration user needs no ACLs there.
    def sc_api():
        item = sn._table("sc_cat_item", "u_synthetic=true^name=Second Monitor", "sys_id", 1)
        vs = sn._variables(item[0]["sys_id"]["value"] if isinstance(item[0]["sys_id"], dict) else item[0]["sys_id"])
        return (any(v.choices for v in vs), ", ".join(f"{v.name}({len(v.choices)})" for v in vs))

    check("Service Catalog API: item questions + choices", sc_api)
    check("read catalog + variables + choices (app call)", catalog)
    if state.get("sara"):
        check("read own requests (sc_req_item + variables)", ritms)
    if state.get("r04"):
        check("read approvals (sysapproval_approver)", approvals)
    check("read catalog tasks (sc_task)", tasks)

    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed.")
    if failed:
        print("Not yet: " + "; ".join(failed))
    print("order_now and work notes are tested end to end in step 6 (a real request through the app).")
    print("Approvals: not tested here on purpose. A test write cannot prove anything (ServiceNow ignores fields a user")
    print("may not write and still returns 200), and a real one would approve a request. Protection comes from")
    print("ServiceNow's approver-only approval ACLs, the app never writing approvals, and the flow re-checking confidence.")


if __name__ == "__main__":
    main()
