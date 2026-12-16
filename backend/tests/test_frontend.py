import re

import pytest
from fastapi.testclient import TestClient

from app.core.frontend import find_frontend_dir, is_static_request, resolve_file
from app.core.config import get_settings
from app.main import app

client = TestClient(app)
ROOT = find_frontend_dir(get_settings())


def test_frontend_folder_is_found():
    assert ROOT is not None and (ROOT / "index.html").is_file()


# ---------------------------------------------------------------- the original bug

def test_homepage_is_served_not_404():
    res = client.get("/")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    assert "Gas Scholars Hub" in res.text


def test_health_still_works():
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/login", "/register", "/customer/login", "/login.html", "/customer/login.html", "/admin", "/admin/"])
def test_pages_and_clean_urls_load(path):
    res = client.get(path)
    assert res.status_code == 200, path
    assert res.headers["content-type"].startswith("text/html")


def test_register_maps_to_the_customer_sign_in_page():
    assert client.get("/register").text == client.get("/customer/login.html").text


# ---------------------------------------------------------------- every asset a page references must load

def referenced_local_assets(html: str):
    return {m for m in re.findall(r'(?:href|src)="(/[^"#?]+)"', html)}


@pytest.mark.parametrize("page", ["/", "/login", "/customer/login", "/admin"])
def test_every_local_asset_referenced_by_each_page_loads(page):
    assets = referenced_local_assets(client.get(page).text)
    assert assets, "page references no local assets: test would be meaningless"
    for asset in assets:
        res = client.get(asset)
        assert res.status_code == 200, f"{page} references {asset} but it returns {res.status_code}"


def test_modules_imported_by_scripts_load():
    for path in ["/shared/js/auth.js", "/shared/js/api.js", "/shared/js/ui.js", "/shared/js/firebase.js", "/shared/js/config.js"]:
        assert client.get(path).status_code == 200, path


def test_content_types_are_correct():
    assert client.get("/shared/css/glass.css").headers["content-type"].startswith("text/css")
    assert client.get("/shared/js/ui.js").headers["content-type"].startswith("text/javascript")
    assert client.get("/shared/assets/logo.jpg").headers["content-type"] == "image/jpeg"


def test_images_are_real_bytes():
    res = client.get("/shared/assets/logo.jpg")
    assert res.content[:3] == b"\xff\xd8\xff"  # JPEG magic number


# ---------------------------------------------------------------- API routes always win

def test_api_routes_are_not_shadowed_by_website_files():
    # /admin/users is an API route; the website also has an /admin folder.
    res = client.get("/admin/users")
    assert res.status_code == 401
    assert res.headers["content-type"].startswith("application/json")
    assert client.get("/auth/me").headers["content-type"].startswith("application/json")  # 401 JSON, not HTML


def test_unknown_paths_are_json_404_not_html():
    for path in ["/nope", "/auth/does-not-exist", "/admin/does-not-exist.js", "/shared/js/missing.js"]:
        res = client.get(path)
        assert res.status_code == 404, path
        assert res.json()["error"]["code"] == "not_found"


def test_website_only_answers_get_and_head():
    assert client.post("/").status_code == 405
    assert client.delete("/login").status_code == 405
    assert client.head("/").status_code == 200


# ---------------------------------------------------------------- nothing private can be downloaded

@pytest.mark.parametrize(
    "path",
    [
        "/../backend/app/main.py",
        "/%2e%2e/backend/app/main.py",
        "/%2e%2e%2f%2e%2e%2fbackend/.env",
        "/shared/../../backend/app/core/config.py",
        "/shared/%2e%2e/%2e%2e/backend/requirements.txt",
        "/..%5c..%5cbackend%5capp%5cmain.py",
        "/shared/js/%00.js",
        "/.env",
        "/.git/config",
        "/shared/.hidden",
        "/render.yaml",
        "/README.md",
        "/docs/SECURITY.md",
        "/backend/app/main.py",
        "/firebase/firestore.rules",
    ],
)
def test_private_files_and_traversal_are_never_served(path):
    res = client.get(path)
    assert res.status_code in (404, 400), f"{path} returned {res.status_code}"
    body = res.text
    assert "PAYOUT_ENCRYPTION_KEY" not in body and "firebase_admin" not in body and "rules_version" not in body


def test_only_allow_listed_extensions_resolve(tmp_path):
    (tmp_path / "index.html").write_text("ok")
    (tmp_path / "secret.py").write_text("x")
    (tmp_path / "notes.md").write_text("x")
    (tmp_path / "app.js.map").write_text("x")
    (tmp_path / "page.html").write_text("x")
    root = tmp_path.resolve()
    assert resolve_file(root, "page") == root / "page.html"
    for blocked in ["secret.py", "notes.md", "app.js.map", "../secret.py"]:
        assert resolve_file(root, blocked) is None


def test_symlink_escaping_the_site_folder_is_refused(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("ok")
    outside = tmp_path / "outside.html"
    outside.write_text("private")
    try:
        (site / "link.html").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks not supported here")
    assert resolve_file(site.resolve(), "link.html") is None


# ---------------------------------------------------------------- headers

def test_pages_carry_a_working_csp_and_popup_safe_opener_policy():
    h = client.get("/login").headers
    csp = h["content-security-policy"]
    assert "script-src 'self' https://www.gstatic.com" in csp
    assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]  # scripts: no inline allowed
    assert "frame-ancestors 'none'" in csp
    assert "connect-src 'self'" in csp
    assert h["cross-origin-opener-policy"] == "same-origin-allow-popups"
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["cache-control"] == "no-cache"


def test_assets_are_cacheable_but_api_is_never_cached():
    assert "max-age" in client.get("/shared/css/glass.css").headers["cache-control"]
    assert client.get("/health").headers["cache-control"] == "no-store"
    assert client.get("/admin/users").headers["cache-control"] == "no-store"


def test_api_json_keeps_the_strict_default_csp_in_production(monkeypatch):
    from cryptography.fernet import Fernet
    from app.core import config as config_module
    from app.main import create_app

    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("ALLOWED_ORIGINS", "")
    monkeypatch.setenv("PAYOUT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    config_module.get_settings.cache_clear()
    try:
        prod = TestClient(create_app())
        assert prod.get("/").status_code == 200  # the website works in production mode too
        page = prod.get("/")
        assert "upgrade-insecure-requests" in page.headers["content-security-policy"]
        assert "max-age=" in page.headers["strict-transport-security"]
        api = prod.get("/health")
        assert api.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
        assert prod.get("/docs").status_code == 404
    finally:
        config_module.get_settings.cache_clear()


def test_missing_website_is_a_startup_error_in_production(monkeypatch, tmp_path):
    from cryptography.fernet import Fernet
    from app.core import config as config_module, frontend as frontend_module
    from app.core.config import ConfigError
    from app.main import create_app

    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("ALLOWED_ORIGINS", "")
    monkeypatch.setenv("PAYOUT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    config_module.get_settings.cache_clear()
    monkeypatch.setattr("app.main.find_frontend_dir", lambda s: None)
    try:
        with pytest.raises(ConfigError):
            create_app()
    finally:
        config_module.get_settings.cache_clear()


# ---------------------------------------------------------------- rate-limit classification

@pytest.mark.parametrize("method,path,expected", [
    ("GET", "/", True),
    ("GET", "/login", True),
    ("GET", "/shared/css/glass.css", True),
    ("GET", "/admin/admin.js", True),
    ("GET", "/admin/users", False),
    ("GET", "/public/zones", False),
    ("POST", "/auth/customer/otp/request", False),
    ("POST", "/", False),
    ("GET", "/auth/me", False),
])
def test_static_vs_api_classification(method, path, expected):
    assert is_static_request(method, path) is expected
