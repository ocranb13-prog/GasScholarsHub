import pytest
from fastapi.testclient import TestClient

from app.deps.auth import CurrentUser, get_current_user
from app.main import app
from app.routers import auth as auth_router

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setattr(auth_router, "allow", lambda *a, **k: True)  # no Firestore in these tests
    yield
    app.dependency_overrides.clear()


def token(**over):
    base = {"uid": "u1", "email": "ama@gmail.com", "email_verified": True,
            "firebase": {"sign_in_provider": "google.com"}}
    base.update(over)
    return base


def post_session(monkeypatch, decoded):
    monkeypatch.setattr(auth_router, "decode_token", lambda creds: decoded)
    return client.post("/auth/social/session", headers={"Authorization": "Bearer x"})


def code(res):
    return res.json()["error"]["code"]


def test_password_accounts_cannot_use_social_endpoint(monkeypatch):
    res = post_session(monkeypatch, token(firebase={"sign_in_provider": "password"}))
    assert res.status_code == 403 and code(res) == "unsupported_provider"


def test_phone_provider_cannot_use_social_endpoint(monkeypatch):
    res = post_session(monkeypatch, token(firebase={"sign_in_provider": "custom"}))
    assert res.status_code == 403 and code(res) == "unsupported_provider"


def test_unverified_email_is_refused(monkeypatch):
    res = post_session(monkeypatch, token(email_verified=False))
    assert res.status_code == 403 and code(res) == "email_not_verified"


def test_missing_email_is_refused(monkeypatch):
    res = post_session(monkeypatch, token(email=None))
    assert res.status_code == 403 and code(res) == "email_not_verified"


@pytest.mark.parametrize("role", ["super_admin", "station_admin", "sales_staff", "delivery_operator"])
def test_staff_roles_can_never_use_social_login(monkeypatch, role):
    res = post_session(monkeypatch, token(role=role))
    assert res.status_code == 403 and code(res) == "not_a_customer"


def test_social_endpoint_without_token_is_401():
    assert client.post("/auth/social/session").status_code == 401


@pytest.mark.parametrize("role", ["station_admin", "sales_staff", "delivery_operator", "super_admin"])
def test_only_customers_can_manage_customer_phone(role):
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(uid="u", role=role, station_id="s1")
    assert client.post("/customers/phone/otp/request", json={"phone": "0244123456"}).status_code == 403
    assert client.post("/customers/phone/verify", json={"phone": "0244123456", "code": "123456"}).status_code == 403


def test_customer_phone_endpoints_reject_bad_input():
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(uid="u", role="customer")
    assert client.post("/customers/phone/otp/request", json={"phone": "12345"}).status_code == 422
    assert client.post("/customers/phone/otp/request", json={"phone": "0244123456", "role": "x"}).status_code == 422
    assert client.post("/customers/phone/verify", json={"phone": "0244123456", "code": "abc"}).status_code == 422
