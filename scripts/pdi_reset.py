"""Remove all synthetic data from the PDI (records tagged u_synthetic=true, plus requests the app
created for synthetic users). Custom fields are kept, so pdi_seed.py can re-create everything.

    python scripts/pdi_reset.py --dry-run
    python scripts/pdi_reset.py --yes
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]

# Children first, so references never point at deleted records.
STEPS = [
    ("sc_task", "u_synthetic=true^ORrequest_item.requested_for.u_synthetic=true"),
    ("sysapproval_approver", "u_synthetic=true^ORsysapproval.ref_sc_req_item.requested_for.u_synthetic=true"),
    ("sc_req_item", "u_synthetic=true^ORrequested_for.u_synthetic=true"),
    ("sc_request", "u_synthetic=true^ORrequested_for.u_synthetic=true"),
    ("catalog_ui_policy_action", "catalog_item.u_synthetic=true"),
    ("catalog_ui_policy", "catalog_item.u_synthetic=true"),
    ("question_choice", "question.cat_item.u_synthetic=true"),
    ("item_option_new", "cat_item.u_synthetic=true"),
    ("sc_cat_item", "u_synthetic=true"),
    ("sc_category", "u_synthetic=true"),
    ("sys_user_grmember", "group.u_synthetic=true"),
    ("sys_user", "u_synthetic=true"),
    ("sys_user_group", "u_synthetic=true"),
    ("cmn_location", "u_synthetic=true"),
    ("cmn_department", "u_synthetic=true"),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="really delete")
    args = ap.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    url, user, pw = os.getenv("PDI_URL", ""), os.getenv("PDI_ADMIN_USER", ""), os.getenv("PDI_ADMIN_PASSWORD", "")
    if not (url.startswith("https://") and user and pw):
        sys.exit("Set PDI_URL, PDI_ADMIN_USER and PDI_ADMIN_PASSWORD.")
    if not args.dry_run and not args.yes:
        sys.exit("Refusing to delete without --yes (or use --dry-run).")
    http = httpx.Client(base_url=url.rstrip("/"), auth=(user, pw), timeout=30, headers={"Accept": "application/json"})
    for table, query in STEPS:
        rows = http.get(f"/api/now/table/{table}", params={"sysparm_query": query, "sysparm_fields": "sys_id",
                                                            "sysparm_limit": 1000}).json().get("result", [])
        print(f"{table}: {len(rows)} record(s)")
        if args.dry_run:
            continue
        for r in rows:
            resp = http.delete(f"/api/now/table/{table}/{r['sys_id']}")
            if resp.status_code >= 400:
                print(f"  ! could not delete {r['sys_id']}: HTTP {resp.status_code}")
    print("Done." if not args.dry_run else "Dry run only: nothing deleted.")


if __name__ == "__main__":
    main()
