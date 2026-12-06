"""Admin usage dashboard API: T16-T20 and R14 alerts."""
from datetime import date, timedelta

A = {"X-Demo-User": "U13"}   # Yara Bos, admin


def test_summary_totals(client):
    c, _, _ = client
    s = c.get("/admin/usage/summary", headers=A).json()
    assert s["calls"] == 500 and s["total_tokens"] > 0 and s["total_cost"] > 0
    assert s["avg_cost_per_request"] > 0


def test_t16_filter_by_item_split_by_stage(client):
    c, _, _ = client
    q = {"catalog_item": "Second Monitor"}
    rows = c.get("/admin/usage/calls", params={**q, "page_size": 200}, headers=A).json()["rows"]
    assert rows and all(r["catalog_item"] == "Second Monitor" for r in rows)
    summary = c.get("/admin/usage/summary", params=q, headers=A).json()
    stages = c.get("/admin/usage/by-stage", params=q, headers=A).json()
    assert sum(s["tokens"] for s in stages) == summary["total_tokens"]
    assert abs(sum(s["cost"] for s in stages) - summary["total_cost"]) < 1e-4


def test_t17_rag_last_7_days(client):
    c, _, _ = client
    q = {"stage": "rag", "date_from": str(date.today() - timedelta(days=7)), "date_to": str(date.today())}
    stages = {s["stage"] for s in c.get("/admin/usage/by-stage", params=q, headers=A).json()}
    assert stages and stages <= {"rag_embedding", "rag_retrieval"}


def test_bad_stage_rejected(client):
    c, _, _ = client
    assert c.get("/admin/usage/summary", params={"stage": "drop table"}, headers=A).status_code == 422


def test_t18_filter_by_user(client):
    c, _, _ = client
    ruben = next(u for u in c.get("/admin/usage/options", headers=A).json()["users"] if u["name"] == "Ruben Kok")
    rows = c.get("/admin/usage/calls", params={"user": ruben["sys_id"], "page_size": 200}, headers=A).json()
    assert rows["total"] >= 60 and all(r["user_name"] == "Ruben Kok" for r in rows["rows"])
    top = c.get("/admin/usage/top-users", headers=A).json()
    assert top[0]["name"] == "Ruben Kok" and len(top) == 10


def test_trend_and_top_items(client):
    c, _, _ = client
    trend = c.get("/admin/usage/trend", headers=A).json()
    assert len(trend) >= 20 and trend == sorted(trend, key=lambda d: d["date"])
    assert c.get("/admin/usage/top-items", headers=A).json()[0]["cost"] > 0


def test_csv_export(client):
    c, _, _ = client
    r = c.get("/admin/usage/export.csv", params={"catalog_item": "Second Monitor"}, headers=A)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("id,timestamp") and len(lines) > 1


def test_csv_formula_injection_neutralised():
    from app.api_admin import _csv_safe
    assert _csv_safe("=HYPERLINK(1)") == "'=HYPERLINK(1)" and _csv_safe("ok") == "ok"


def test_r14_breaches_flag_heavy_user(client):
    c, _, _ = client
    b = c.get("/admin/alerts/breaches", headers=A).json()
    users = {x["user_name"] for x in b if x["scope"] == "user"}
    assert users == {"Ruben Kok"}
    assert any(x["scope"] == "overall" for x in b)


def test_alert_crud(client):
    c, _, _ = client
    r = c.post("/admin/alerts", json={"scope": "overall", "period": "monthly", "metric": "tokens",
                                      "threshold": 1000}, headers=A)
    assert r.status_code == 201
    assert any(x["alert_id"] == r.json()["id"] for x in c.get("/admin/alerts/breaches", headers=A).json())
    assert c.delete(f"/admin/alerts/{r.json()['id']}", headers=A).status_code == 204
    assert c.post("/admin/alerts", json={"scope": "x", "period": "daily", "metric": "cost", "threshold": 1},
                  headers=A).status_code == 422


def test_t20_new_price_for_new_calls_history_unchanged(client):
    from app import db
    from app.services.usage import CallContext, PriceTable, UsageLogger
    from sqlalchemy import select
    from tests.conftest import DATA
    c, _, _ = client
    with db.SessionLocal() as s:
        old = s.scalars(select(db.UsageLog).where(db.UsageLog.model == "llama3.2:3b")
                        .order_by(db.UsageLog.timestamp)).first()
        old_cost = old.cost
    logger = UsageLogger(PriceTable.from_json(DATA / "usage" / "price_table.json"), db.usage_sink)
    logger.log(ctx=CallContext("u" * 32, "Test", "IT", "s-new"), stage="intent", model="llama3.2:3b",
               prompt_tokens=1000, completion_tokens=1000, latency_ms=1)
    with db.SessionLocal() as s:
        new = s.scalars(select(db.UsageLog).where(db.UsageLog.session_id == "s-new")).one()
        again = s.get(db.UsageLog, old.id)
    assert abs(new.cost - (0.004 + 0.012)) < 1e-9          # new price
    assert again.cost == old_cost                           # history untouched
