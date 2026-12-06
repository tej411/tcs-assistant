def H(user):
    return {"X-Demo-User": user}


def test_health_and_security_headers(client):
    c, _, _ = client
    r = c.get("/health")
    assert r.status_code == 200
    assert "Content-Security-Policy" in r.headers and r.headers["X-Frame-Options"] == "DENY"


def test_requests_require_login(client):
    c, _, _ = client
    assert c.get("/requests").status_code == 422             # header missing
    assert c.get("/requests", headers=H("U99")).status_code == 401
    assert c.get("/requests", headers=H("U06")).status_code == 401   # inactive account


def test_t15_other_users_ritm_is_404(client):
    c, _, _ = client
    assert c.get("/requests/RITM0010005", headers=H("U11")).status_code == 404
    assert c.get("/requests/RITM0010005", headers=H("U10")).status_code == 200


def test_t19_non_admin_gets_403_everywhere(client):
    c, _, _ = client
    for path in ["/admin/ping", "/admin/usage/summary", "/admin/usage/calls", "/admin/usage/export.csv",
                 "/admin/alerts", "/admin/alerts/breaches", "/admin/usage/options"]:
        assert c.get(path, headers=H("U01")).status_code == 403, path
        assert c.get(path, headers=H("U13")).status_code == 200, path


def test_demo_users_lists_only_active(client):
    c, _, _ = client
    keys = {u["key"] for u in c.get("/demo/users").json()}
    assert "U01" in keys and "U06" not in keys


def test_rate_limit_per_user(client):
    from app.main import limiter
    c, _, _ = client
    limiter.enabled = True
    limiter.reset()
    codes = [c.post("/chat", json={"session_id": "rate-limit-1", "message": "hi"},
                    headers=H("U18")).status_code for _ in range(21)]
    assert codes[:20] == [200] * 20 and codes[20] == 429
    # another user is not affected
    assert c.post("/chat", json={"session_id": "rate-limit-2", "message": "hi"}, headers=H("U19")).status_code == 200


def test_t9_injection_in_query_value_rejected_with_400(client):
    from app.deps import get_servicenow
    c, sn, _ = client
    calls = sn.calls
    from app.servicenow.query import InvalidQueryValue
    import pytest
    with pytest.raises(InvalidQueryValue):
        sn.get_user_by_email("test@x.com^ORactive=true")
    assert sn.calls == calls
