"""Set up and seed the ServiceNow PDI from data/ (idempotent: safe to re-run after a PDI reset).

Run from the repo root with the backend venv active:
    python scripts/pdi_seed.py --dry-run         # print what would happen, no calls
    python scripts/pdi_seed.py                   # do it

Needs ADMIN credentials (only for setup; the app itself uses the least-privilege integration user):
    PDI_URL=https://devXXXXX.service-now.com  PDI_ADMIN_USER=admin  PDI_ADMIN_PASSWORD=...
(put them in .env or export them; never commit them)

What it creates (all tagged u_synthetic=true, same sys_ids as data/servicenow/*.json):
  1. Custom fields: sys_user.u_grade/u_app_roles/u_key/u_synthetic, sc_cat_item.u_key/u_policy_category/
     u_refresh_months/u_keywords/u_duplicate_variables/u_synthetic, u_synthetic on the request tables
  2. Departments, locations, assignment groups, catalog categories
  3. 30 users, 5 catalog items with variables (+ choices) incl. the four ai_* variables
  4. 20 historical requests/RITMs, approvals and catalog tasks
NOT scripted (do it in the UI, see docs/PDI_SETUP.md): the Flow Designer approval flow, the
integration user's roles and the OAuth application. Capture those in your update set.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SN = ROOT / "data" / "servicenow"
SERVICE_CATALOG = "e0d08b13c3330100c8b837659bba8fb4"   # sys_id of the out-of-the-box "Service Catalog"
VAR_TYPE = {"choice": "5", "string": "6"}               # 5 = Select Box, 6 = Single Line Text

CUSTOM_FIELDS = [
    ("sys_user", "u_grade", "Grade", "string", 10),
    ("sys_user", "u_app_roles", "App roles (demo)", "string", 100),
    ("sys_user", "u_key", "Demo key", "string", 10),
    ("sc_cat_item", "u_key", "Item key", "string", 40),
    ("sc_cat_item", "u_policy_category", "Policy category", "string", 40),
    ("sc_cat_item", "u_refresh_months", "Refresh months", "integer", 0),
    ("sc_cat_item", "u_keywords", "Keywords", "string", 400),
    ("sc_cat_item", "u_duplicate_variables", "Duplicate variables", "string", 200),
] + [(t, "u_synthetic", "Synthetic", "boolean", 0) for t in (
    "sys_user", "sc_cat_item", "sc_request", "sc_req_item", "sysapproval_approver", "sc_task",
    "cmn_department", "cmn_location", "sys_user_group", "sc_category")]


def load(name: str) -> list[dict]:
    return json.loads((SN / f"{name}.json").read_text(encoding="utf-8"))["result"]


def v(field) -> str:
    return field.get("value", "") if isinstance(field, dict) else ("" if field is None else str(field))


def d(field) -> str:
    return field.get("display_value", "") if isinstance(field, dict) else v(field)


class Client:
    def __init__(self, url: str, user: str, password: str, dry_run: bool):
        self.dry = dry_run
        self.http = None if dry_run else httpx.Client(base_url=url.rstrip("/"), auth=(user, password), timeout=30,
                                                      headers={"Accept": "application/json"})
        self.count = 0

    def upsert(self, table: str, record: dict, key: str = "sys_id") -> None:
        """Create the record, or update it if a record with the same key already exists."""
        self.count += 1
        label = record.get("name") or record.get("number") or record.get("element") or record.get(key)
        if self.dry:
            print(f"  [dry-run] upsert {table}: {label}")
            return
        if table == "sys_dictionary":                    # fields are identified by table + column name
            q = f"name={record['name']}^element={record['element']}"
        else:
            q = f"{key}={record[key]}"
        resp = self.http.get(f"/api/now/table/{table}", params={"sysparm_query": q, "sysparm_fields": "sys_id",
                                                                 "sysparm_limit": 1})
        if resp.status_code == 401:
            sys.exit("401 Unauthorized: check PDI_ADMIN_USER / PDI_ADMIN_PASSWORD in .env")
        if resp.status_code >= 400:
            print(f"  ! {table} {label}: lookup failed HTTP {resp.status_code} {resp.text[:200]}")
            return
        found = resp.json().get("result", [])
        if found:
            r = self.http.patch(f"/api/now/table/{table}/{found[0]['sys_id']}", json=record)
        else:
            r = self.http.post(f"/api/now/table/{table}", json=record)
        if r.status_code >= 400:
            print(f"  ! {table} {label}: HTTP {r.status_code} {r.text[:200]}")
        else:
            print(f"  ok {table}: {label}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    url, user, pw = os.getenv("PDI_URL", ""), os.getenv("PDI_ADMIN_USER", ""), os.getenv("PDI_ADMIN_PASSWORD", "")
    if not args.dry_run and not (url.startswith("https://") and user and pw):
        sys.exit("Set PDI_URL (https://...), PDI_ADMIN_USER and PDI_ADMIN_PASSWORD (in .env or the environment).")
    c = Client(url, user, pw, args.dry_run)

    print("1/5 custom fields")
    for table, element, label, itype, length in CUSTOM_FIELDS:
        rec = {"name": table, "element": element, "column_label": label, "internal_type": itype}
        if length:
            rec["max_length"] = str(length)
        c.upsert("sys_dictionary", rec)

    users = load("sys_user")
    items = load("sc_cat_item")
    tasks = load("sc_task")
    print("2/5 departments, locations, groups, categories")
    for dept_id, name in {v(u["department"]): d(u["department"]) for u in users}.items():
        c.upsert("cmn_department", {"sys_id": dept_id, "name": name, "u_synthetic": "true"})
    for loc_id, name in {v(u["location"]): d(u["location"]) for u in users}.items():
        c.upsert("cmn_location", {"sys_id": loc_id, "name": name, "u_synthetic": "true"})
    for grp_id, name in {v(t["assignment_group"]): d(t["assignment_group"]) for t in tasks}.items():
        c.upsert("sys_user_group", {"sys_id": grp_id, "name": name, "u_synthetic": "true"})
    for cat_id, name in {v(i["category"]): d(i["category"]) for i in items}.items():
        c.upsert("sc_category", {"sys_id": cat_id, "title": name, "sc_catalog": SERVICE_CATALOG,
                                 "active": "true", "u_synthetic": "true"})

    print("3/5 users")
    for u in users:
        c.upsert("sys_user", {
            "sys_id": u["sys_id"], "user_name": u["user_name"], "first_name": u["first_name"],
            "last_name": u["last_name"], "email": u["email"], "phone": u["phone"], "title": u["title"],
            "department": v(u["department"]), "location": v(u["location"]), "manager": v(u["manager"]),
            "active": u["active"], "u_grade": u["u_grade"], "u_app_roles": u["u_app_roles"],
            "u_key": u["u_key"], "u_synthetic": "true"})

    print("4/5 catalog items + variables")
    for it in items:
        c.upsert("sc_cat_item", {
            "sys_id": it["sys_id"], "u_key": it["u_key"], "name": it["name"],
            "short_description": it["short_description"],
            "category": v(it["category"]), "sc_catalogs": SERVICE_CATALOG, "active": "true",
            "u_policy_category": it["u_policy_category"], "u_refresh_months": it["u_refresh_months"],
            "u_keywords": it["u_keywords"], "u_duplicate_variables": it["u_duplicate_variables"],
            "u_synthetic": "true"})
        for order, var in enumerate(it["variables"], start=1):
            var_id = _derived_id(it["sys_id"], var["name"])
            c.upsert("item_option_new", {
                "sys_id": var_id, "cat_item": it["sys_id"], "name": var["name"], "question_text": var["question"],
                "type": VAR_TYPE.get(var["type"], "6"), "mandatory": str(var.get("mandatory", False)).lower(),
                "order": str(order * 100), "active": "true",
                # Must stay "visible standalone": the catalog engine drops values of variables that are
                # not, so ai_* values sent by the app were lost. They are hidden by the UI policy below.
                "visible_standalone": "true"})
            for corder, choice in enumerate(var.get("choices", []), start=1):
                c.upsert("question_choice", {"sys_id": _derived_id(var_id, choice), "question": var_id,
                                             "text": choice, "value": choice, "order": str(corder * 100)})

        # Hide the ai_* variables on the order form (portal / catalog). They stay visible on the RITM for
        # fulfillers. A requester could still un-hide them in the browser, so the flow only trusts them
        # when the request was opened by the integration user (see docs/PDI_SETUP.md).
        policy_id = _derived_id(it["sys_id"], "hide_ai_variables")
        c.upsert("catalog_ui_policy", {
            "sys_id": policy_id, "catalog_item": it["sys_id"], "short_description": "Hide AI decision variables",
            "active": "true", "on_load": "true", "reverse_if_false": "true", "applies_catalog": "true",
            "applies_req_item": "false", "applies_sc_task": "false"})
        for var in it["variables"]:
            if var.get("system"):
                var_id = _derived_id(it["sys_id"], var["name"])
                c.upsert("catalog_ui_policy_action", {
                    "sys_id": _derived_id(policy_id, var["name"]), "ui_policy": policy_id,
                    "catalog_item": it["sys_id"], "catalog_variable": f"IO:{var_id}",
                    "visible": "false", "mandatory": "ignore", "disabled": "ignore"})

    print("5/5 historical requests, RITMs, approvals, tasks")
    for r in load("sc_request"):
        c.upsert("sc_request", {"sys_id": r["sys_id"], "number": r["number"], "requested_for": v(r["requested_for"]),
                                "opened_at": r["opened_at"], "u_synthetic": "true"})
    for r in load("sc_req_item"):
        c.upsert("sc_req_item", {
            "sys_id": r["sys_id"], "number": r["number"], "request": v(r["request"]), "cat_item": v(r["cat_item"]),
            "requested_for": v(r["requested_for"]), "opened_at": r["opened_at"], "state": r["state"],
            "stage": r["stage"], "approval": r["approval"], "u_synthetic": "true",
            "short_description": d(r["cat_item"])})
    for a in load("sysapproval_approver"):
        c.upsert("sysapproval_approver", {"sys_id": a["sys_id"], "sysapproval": v(a["sysapproval"]),
                                          "approver": v(a["approver"]), "state": a["state"], "u_synthetic": "true"})
    # sc_task has a business rule: the assignee must be a member of the assignment group
    for grp_id, user_id in sorted({(v(t["assignment_group"]), v(t["assigned_to"])) for t in tasks if v(t["assigned_to"])}):
        c.upsert("sys_user_grmember", {"sys_id": _derived_id(grp_id, user_id), "group": grp_id, "user": user_id})
    for t in tasks:
        c.upsert("sc_task", {"sys_id": t["sys_id"], "number": t["number"], "request_item": v(t["request_item"]),
                             "assignment_group": v(t["assignment_group"]), "assigned_to": v(t["assigned_to"]),
                             "state": t["state"], "u_synthetic": "true", "short_description": "Fulfil request"})
    print(f"\nDone: {c.count} records {'planned' if args.dry_run else 'processed'}.")
    print("Note: variables of the 20 historical RITMs are not seeded (ServiceNow stores them in separate tables).")
    print("Next: build the Flow Designer flow (docs/PDI_SETUP.md), then verify the T13/T14 records in the UI.")


def _derived_id(*parts: str) -> str:
    import uuid
    return uuid.uuid5(uuid.NAMESPACE_URL, "/".join(parts)).hex


if __name__ == "__main__":
    main()
