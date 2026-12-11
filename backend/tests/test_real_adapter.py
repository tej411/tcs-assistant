"""Real adapter against a fake HTTP server (httpx.MockTransport): no PDI needed."""
import json

import httpx
import pytest

from app.servicenow.base import ServiceNowUnavailable
from app.servicenow.query import InvalidQueryValue
from app.servicenow.real import RealServiceNow, ServiceNowError
from tests.conftest import DATA

USERS = json.loads((DATA / "servicenow" / "sys_user.json").read_text())["result"]
U01 = next(u for u in USERS if u["u_key"] == "U01")


def wrap(v):
    return v if isinstance(v, dict) else {"value": v, "display_value": v}


class FakeSN:
    def __init__(self, fail_first_get=0):
        self.calls = []
        self.fail_first_get = fail_first_get
        self.ritms = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        path, q = req.url.path, dict(req.url.params)
        if path == "/oauth_token.do":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 1800})
        assert req.headers.get("Authorization") == "Bearer tok"
        if req.method == "GET" and self.fail_first_get > 0:
            self.fail_first_get -= 1
            return httpx.Response(503)
        if path == "/api/now/table/sys_user":
            rows = [{k: wrap(v) for k, v in U01.items()}] if U01["email"] in q["sysparm_query"] else []
            assert q["sysparm_display_value"] == "all"
            return httpx.Response(200, json={"result": rows})
        if path == "/api/sn_sc/servicecatalog/items/" + "a" * 32 + "/order_now":
            self.ritms.append({"sys_id": wrap("b" * 32), "number": wrap("RITM0099999"),
                               "request": {"value": "c" * 32, "display_value": "REQ0099999"},
                               "cat_item": {"value": "a" * 32, "display_value": "Second Monitor"},
                               "requested_for": wrap(U01["sys_id"]), "opened_at": wrap("2026-12-06 10:00:00"),
                               "sys_updated_on": wrap("2026-12-06 10:00:00"), "state": wrap("1"),
                               "stage": wrap("waiting_for_approval"), "approval": wrap("requested"),
                               "correlation_id": wrap(""), "variables.monitor_size": wrap("27 inch")})
            return httpx.Response(200, json={"result": {"sys_id": "c" * 32, "number": "REQ0099999"}})
        if path == "/api/now/table/sc_req_item" and req.method == "GET":
            query = q["sysparm_query"]
            rows = [r for r in self.ritms if r["request"]["value"] in query or
                    (r["correlation_id"]["value"] and r["correlation_id"]["value"] in query)]
            return httpx.Response(200, json={"result": rows})
        if path == "/api/now/table/sc_req_item/" + "b" * 32 and req.method == "PATCH":
            body = json.loads(req.content)
            if "correlation_id" in body:
                self.ritms[0]["correlation_id"] = wrap(body["correlation_id"])
            return httpx.Response(200, json={"result": {}})
        if path == "/api/now/table/sc_cat_item":
            return httpx.Response(200, json={"result": []})
        return httpx.Response(404)


def adapter(fake):
    return RealServiceNow("https://dev00000.service-now.com", username="svc", password="pw", client_id="cid",
                          client_secret="sec", transport=httpx.MockTransport(fake))


def test_reads_user_with_display_values():
    fake = FakeSN()
    u = adapter(fake).get_user_by_email(U01["email"])
    assert u.name == "Emma Jansen" and u.grade == "C4" and u.department == "Engineering" and u.active


def test_t9_injection_rejected_before_any_http_call():
    fake = FakeSN()
    with pytest.raises(InvalidQueryValue):
        adapter(fake).get_user_by_email("test@x.com^ORactive=true")
    assert fake.calls == []


def test_get_retried_on_503():
    fake = FakeSN(fail_first_get=2)
    assert adapter(fake).get_user_by_email(U01["email"]) is not None


def test_get_gives_up_with_unavailable():
    fake = FakeSN(fail_first_get=10)
    with pytest.raises(ServiceNowUnavailable):
        adapter(fake).get_user_by_email(U01["email"])


def test_order_now_stamps_correlation_id():
    fake = FakeSN()
    ritm = adapter(fake).order_now("a" * 32, U01["sys_id"], {"monitor_size": "27 inch"}, "corr-123")
    assert ritm.number == "RITM0099999" and ritm.correlation_id == "corr-123"
    assert ritm.variables["monitor_size"] == "27 inch"
    order = next(c for c in fake.calls if c.url.path.endswith("order_now"))
    assert json.loads(order.content)["sysparm_requested_for"] == U01["sys_id"]


def test_requires_https():
    with pytest.raises(ValueError):
        RealServiceNow("http://insecure", username="a", password="b")


def test_catalog_variables_via_service_catalog_api():
    item_id = "d" * 32

    def handler(req):
        if req.url.path == "/oauth_token.do":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 1800})
        if req.url.path == "/api/now/table/sc_cat_item":
            return httpx.Response(200, json={"result": [{
                "sys_id": wrap(item_id), "u_key": wrap("monitor"), "name": wrap("Second Monitor"),
                "short_description": wrap("x"),
                "category": {"value": "e" * 32, "display_value": "Hardware"}, "u_policy_category": wrap("hardware"),
                "u_refresh_months": wrap("36"), "u_keywords": wrap("monitor"), "u_duplicate_variables": wrap("")}]})
        if req.url.path == f"/api/sn_sc/servicecatalog/items/{item_id}":
            return httpx.Response(200, json={"result": {"variables": [
                {"name": "monitor_size", "label": "Which size?", "mandatory": True, "type": 5,
                 "choices": [{"label": "-- None --", "value": ""}, {"label": "24 inch", "value": "24 inch"},
                             {"label": "27 inch", "value": "27 inch"}]},
                {"name": "business_justification", "label": "Why?", "mandatory": False, "type": 6}]}})
        if "question_choice" in req.url.path or "item_option_new" in req.url.path:
            return httpx.Response(403, json={"error": {"message": "Insufficient rights"}})
        return httpx.Response(404)

    items = adapter(handler).list_catalog_items()
    assert len(items) == 1
    size, why = items[0].variables
    assert size.type == "choice" and size.choices == ["24 inch", "27 inch"] and size.mandatory
    assert why.type == "string" and not why.mandatory


def test_catalog_items_without_key_are_refused():
    """Found on the PDI: items without u_key all got key "" and the chat swapped monitor for laptop."""
    def handler(req):
        if req.url.path == "/oauth_token.do":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 1800})
        if req.url.path == "/api/now/table/sc_cat_item":
            return httpx.Response(200, json={"result": [
                {"sys_id": wrap(c * 32), "name": wrap(n), "short_description": wrap("x"),
                 "category": {"value": "e" * 32, "display_value": "Hardware"}, "u_policy_category": wrap("hardware"),
                 "u_refresh_months": wrap("36"), "u_keywords": wrap(n.lower()), "u_duplicate_variables": wrap("")}
                for c, n in (("a", "Second Monitor"), ("b", "Standard Laptop"))]})
        if req.url.path.startswith("/api/sn_sc/servicecatalog/items/"):
            return httpx.Response(200, json={"result": {"variables": [
                {"name": "business_justification", "label": "Why?", "mandatory": False, "type": 6}]}})
        return httpx.Response(404)

    with pytest.raises(ServiceNowError, match="unique u_key"):
        adapter(handler).list_catalog_items()
