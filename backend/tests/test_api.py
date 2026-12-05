from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_and_csp():
    r = client.get("/health")
    assert r.status_code == 200 and "Content-Security-Policy" in r.headers


def test_requests_require_login():
    assert client.get("/requests").status_code == 422     # header missing


def test_t15_other_users_ritm_is_404():
    assert client.get("/requests/RITM0010005", headers={"X-Demo-User": "U11"}).status_code == 404
    assert client.get("/requests/RITM0010005", headers={"X-Demo-User": "U10"}).status_code == 200


def test_t19_non_admin_gets_403():
    assert client.get("/admin/ping", headers={"X-Demo-User": "U01"}).status_code == 403
    assert client.get("/admin/ping", headers={"X-Demo-User": "U13"}).status_code == 200
