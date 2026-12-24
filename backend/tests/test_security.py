import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.requests import Request

from app.core import config as config_module
from app.core.config import ConfigError, Settings, validate_settings
from app.core.errors import AppError
from app.core.http import client_ip
from app.core.ratelimit_memory import MemoryRateLimiter
from app.deps.auth import CurrentUser, get_current_user
from app.main import app, create_app
from app.routers.admin import CreateAdminBody
from app.services import crypto
from app.services.public_profile import PUBLIC_FIELDS

client = TestClient(app)

# The ONLY endpoints that may be called without signing in. Anything new must be added here deliberately.
PUBLIC_ENDPOINTS = {
    ("GET", "/health"),
    ("POST", "/auth/customer/otp/request"),
    ("POST", "/auth/customer/otp/verify"),
    ("POST", "/auth/register"),  # public customer sign-up (role is always set to customer server-side)
    ("POST", "/stations/register"),
    ("GET", "/public/banks"),
    ("GET", "/public/zones"),
}
DOC_PATHS = {"/docs", "/docs/oauth2-redirect", "/openapi.json", "/redoc"}


def all_operations():
    ops = []
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if method.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                ops.append((method.upper(), path))
    return ops


def concrete(path: str) -> str:
    import re
    return re.sub(r"\{[^}]+\}", "x", path)


def call(method: str, path: str, **kw):
    return client.request(method, concrete(path), **kw)


def as_user(role, **extra):
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(uid="u-test", role=role, **extra)


@pytest.fixture(autouse=True)
def _reset_overrides():
    yield
    app.dependency_overrides.clear()


# ---------------------------------------------------------------- authentication on every endpoint

def test_every_non_public_endpoint_requires_authentication():
    ops = [op for op in all_operations() if op not in PUBLIC_ENDPOINTS]
    assert len(ops) > 25, "route discovery failed, test would be meaningless"
    for method, path in ops:
        res = call(method, path)
        assert res.status_code == 401, f"{method} {path} is reachable without signing in ({res.status_code})"


def test_garbage_bearer_token_is_rejected():
    res = client.get("/admin/users", headers={"Authorization": "Bearer not-a-real-token"})
    assert res.status_code == 401


def test_public_allowlist_has_no_stale_entries():
    discovered = set(all_operations())
    assert PUBLIC_ENDPOINTS <= discovered


# ---------------------------------------------------------------- admin routes: super_admin only

@pytest.mark.parametrize("role", ["station_admin", "sales_staff", "delivery_operator", "customer"])
def test_admin_routes_reject_every_non_admin_role(role):
    as_user(role, station_id="s1", partner_id="p1")
    admin_ops = [(m, p) for m, p in all_operations() if p.startswith("/admin")]
    assert len(admin_ops) >= 15
    for method, path in admin_ops:
        res = call(method, path, json={})
        assert res.status_code == 403, f"{role} reached {method} {path} ({res.status_code})"


# ---------------------------------------------------------------- station isolation (no IDOR)

def test_station_admin_cannot_touch_another_station():
    as_user("station_admin", station_id="s1")
    for method, path, body in [
        ("GET", "/stations/OTHER/inventory", None),
        ("PUT", "/stations/OTHER/inventory/p1", {"pricePesewas": 100, "stock": 1, "available": True}),
        ("GET", "/stations/OTHER/zones", None),
        ("PUT", "/stations/OTHER/zones/z1", {"feePesewas": 100, "active": True}),
        ("GET", "/stations/OTHER/staff", None),
        ("POST", "/stations/OTHER/staff/u2/suspend", None),
    ]:
        res = client.request(method, path, json=body)
        assert res.status_code == 403, f"{method} {path} leaked across stations ({res.status_code})"
        assert res.json()["error"]["code"] == "wrong_station"


@pytest.mark.parametrize("role", ["customer", "delivery_operator"])
def test_customers_and_drivers_have_no_station_access(role):
    as_user(role, station_id="s1", partner_id="p1")
    for method, path in [("GET", "/stations/s1/inventory"), ("GET", "/stations/me"), ("GET", "/stations/s1/staff")]:
        assert client.request(method, path).status_code == 403


def test_sales_staff_cannot_change_prices_zones_or_staff():
    as_user("sales_staff", station_id="s1")
    assert client.put("/stations/s1/inventory/p1", json={"pricePesewas": 100, "stock": 1, "available": True}).status_code == 403
    assert client.put("/stations/s1/zones/z1", json={"feePesewas": 100, "active": True}).status_code == 403
    assert client.get("/stations/s1/staff").status_code == 403
    assert client.post("/stations/s1/staff", json={}).status_code == 403


# ---------------------------------------------------------------- input hardening

VALID_ADMIN = {"email": "a@example.com", "password": "Sup3rSecret-Pass", "name": "Test Admin"}


def test_unknown_fields_are_rejected_mass_assignment():
    with pytest.raises(ValidationError):
        CreateAdminBody(**VALID_ADMIN, role="super_admin")
    with pytest.raises(ValidationError):
        CreateAdminBody(**VALID_ADMIN, status="active")


def test_control_characters_are_stripped_from_text():
    body = CreateAdminBody(**{**VALID_ADMIN, "name": "Ama\x00\r\nSmith\x1b"})
    assert body.name == "AmaSmith"


def test_password_is_never_altered():
    body = CreateAdminBody(**{**VALID_ADMIN, "password": "  Sup3rSecret-Pass \t"})
    assert body.password == "  Sup3rSecret-Pass \t"


@pytest.mark.parametrize(
    "bad", ["short1", "alllettersnodigits", "123456789012", "Password12345", "aaaaaaaaaaaa1", "scholarshub2026x"]
)
def test_weak_passwords_rejected(bad):
    with pytest.raises(ValidationError):
        CreateAdminBody(**{**VALID_ADMIN, "password": bad})


def test_oversized_request_is_rejected():
    res = client.post("/auth/customer/otp/request", content=b"x", headers={"content-length": "70000"})
    assert res.status_code == 413


def test_station_registration_validates_before_touching_anything():
    res = client.post("/stations/register", json={})
    assert res.status_code == 422
    res = client.post("/stations/register", json={"role": "super_admin"})
    assert res.status_code == 422


# ---------------------------------------------------------------- headers + CORS + docs

def test_security_headers_present():
    h = client.get("/health").headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"
    assert h["cache-control"] == "no-store"
    assert "permissions-policy" in h
    assert "server" not in h or "uvicorn" not in h["server"].lower()


def test_cors_allows_put_for_listed_origin_and_blocks_others():
    ok = client.options(
        "/stations/s1/inventory/p1",
        headers={"Origin": "http://localhost:5500", "Access-Control-Request-Method": "PUT",
                 "Access-Control-Request-Headers": "authorization,content-type"},
    )
    assert ok.status_code == 200
    assert "PUT" in ok.headers["access-control-allow-methods"]
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5500"
    assert "access-control-allow-credentials" not in ok.headers

    evil = client.options(
        "/admin/users",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in evil.headers


def test_production_mode_hides_docs_and_adds_hsts_csp(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://app.example.com")
    monkeypatch.setenv("PAYOUT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    config_module.get_settings.cache_clear()
    try:
        prod = TestClient(create_app())
        assert prod.get("/docs").status_code == 404
        assert prod.get("/openapi.json").status_code == 404
        h = prod.get("/health").headers
        assert "max-age=" in h["strict-transport-security"]
        assert "default-src 'none'" in h["content-security-policy"]
    finally:
        config_module.get_settings.cache_clear()


# ---------------------------------------------------------------- client IP (rate-limit bypass)

def make_request(xff=None, peer="10.0.0.9"):
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "headers": headers, "client": (peer, 1234), "method": "GET", "path": "/"})


def test_client_ip_ignores_forged_first_entry():
    # attacker sends X-Forwarded-For: 6.6.6.6 ; Cloud Run appends the real address 1.2.3.4
    assert client_ip(make_request("6.6.6.6, 1.2.3.4")) == "1.2.3.4"
    assert client_ip(make_request("1.2.3.4")) == "1.2.3.4"


def test_client_ip_falls_back_to_socket_peer():
    assert client_ip(make_request(None)) == "10.0.0.9"


# ---------------------------------------------------------------- configuration validation

def settings(**kw):
    return Settings(_env_file=None, firebase_project_id="p", **kw)


KEY = Fernet.generate_key().decode()


def test_production_requires_encryption_key():
    with pytest.raises(ConfigError) as e:
        validate_settings(settings(env="production", allowed_origins=""))
    assert "PAYOUT_ENCRYPTION_KEY" in str(e.value)


def test_production_allows_empty_origins_when_api_serves_the_website():
    # Same-origin deployment: no cross-origin access is allowed at all, which is the safest setting.
    validate_settings(settings(env="production", allowed_origins="", payout_encryption_key=KEY))
    assert settings(env="production", allowed_origins="").origins_list == []


@pytest.mark.parametrize("origin", ["*", "http://app.example.com", "https://app.example.com/path", "app.example.com"])
def test_production_rejects_unsafe_origins(origin):
    with pytest.raises(ConfigError):
        validate_settings(settings(env="production", allowed_origins=origin, payout_encryption_key=KEY))


def test_production_valid_config_passes():
    validate_settings(settings(env="production", allowed_origins="https://app.example.com", payout_encryption_key=KEY))


def test_invalid_encryption_key_rejected():
    with pytest.raises(ConfigError):
        validate_settings(settings(env="development", payout_encryption_key="not-a-key"))


def test_unknown_env_value_is_treated_as_production():
    assert settings(env="staging").is_production
    assert settings(env="").is_production
    assert not settings(env="development").is_production


# ---------------------------------------------------------------- encryption at rest

class _S:
    def __init__(self, key):
        self.payout_encryption_key = key


def test_encryption_roundtrip_and_ciphertext_differs(monkeypatch):
    monkeypatch.setattr(crypto, "get_settings", lambda: _S(KEY))
    token = crypto.encrypt("0244123456789")
    assert "0244123456789" not in token
    assert crypto.decrypt(token) == "0244123456789"
    assert crypto.encrypt("0244123456789") != token  # random IV each time


def test_wrong_key_or_tampering_fails_closed(monkeypatch):
    monkeypatch.setattr(crypto, "get_settings", lambda: _S(KEY))
    token = crypto.encrypt("123456789012")
    monkeypatch.setattr(crypto, "get_settings", lambda: _S(Fernet.generate_key().decode()))
    with pytest.raises(AppError):
        crypto.decrypt(token)
    monkeypatch.setattr(crypto, "get_settings", lambda: _S(KEY))
    with pytest.raises(AppError):
        crypto.decrypt(token[:-4] + "AAAA")


def test_missing_key_refuses_to_store_plaintext(monkeypatch):
    monkeypatch.setattr(crypto, "get_settings", lambda: _S(""))
    with pytest.raises(AppError) as e:
        crypto.encrypt("123456789012")
    assert e.value.status == 503


# ---------------------------------------------------------------- public data exposure

def test_public_station_profile_excludes_private_fields():
    private = {"email", "phone", "ownerUid", "ownerName", "licenceNo", "npaPermitNo",
               "paystackSubaccountCode", "approvedBy", "rejectionReason", "status"}
    assert private.isdisjoint(PUBLIC_FIELDS)


# ---------------------------------------------------------------- rate limiter

def test_memory_rate_limiter_blocks_and_is_per_key():
    lim = MemoryRateLimiter(limit=3, window_seconds=60)
    assert [lim.allow("a") for _ in range(4)] == [True, True, True, False]
    assert lim.allow("b") is True


def test_memory_rate_limiter_memory_is_bounded():
    lim = MemoryRateLimiter(limit=1, window_seconds=60)
    lim.MAX_KEYS = 100
    for i in range(500):
        lim.allow(f"ip-{i}")
    # Table is purged/cleared whenever it exceeds MAX_KEYS, so it can never grow without bound.
    assert len(lim._hits) <= lim.MAX_KEYS + 1
