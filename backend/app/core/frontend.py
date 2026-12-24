"""Serves the existing GSH website (plain HTML/CSS/JS in /frontend) from the same FastAPI service.

Design rules:
  * API routes ALWAYS win. The website is a last-registered fallback, so /admin/users stays an API
    endpoint even though the website also has /admin/index.html.
  * Only files inside the frontend folder, with an allow-listed extension, and no hidden path parts,
    can ever be served. Source code, .env files, Markdown, maps and backend files are unreachable.
  * Same origin as the API means no CORS and no cross-site API URL to configure.
"""
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

from app.core.config import Settings

log = logging.getLogger("gsh.frontend")

MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}

# Friendly URLs that map onto existing pages (no new pages are invented).
CLEAN_URLS = {
    "login": "login.html",                  # the ONE login page for every user
    "signup": "signup.html",                # customer sign-up
    "register": "signup.html",              # alias for sign-up
    "customer/login": "customer/login.html",  # Google / Apple / phone-number options
}

# First path segments that belong to the API. Used only to decide whether a request is "static" for rate limiting.
API_PREFIXES = {"auth", "admin", "stations", "customers", "public", "health", "docs", "openapi.json"}


def find_frontend_dir(settings: Settings) -> Path | None:
    """Locate the website folder in both layouts: repo (backend/app/core -> ../../../frontend) and Docker (/srv/frontend)."""
    here = Path(__file__).resolve()
    candidates = []
    if settings.frontend_dir:
        candidates.append(Path(settings.frontend_dir))
    candidates += [here.parents[2] / "frontend", here.parents[3] / "frontend"]
    for c in candidates:
        if (c / "index.html").is_file():
            return c.resolve()
    return None


def is_static_request(method: str, path: str) -> bool:
    """True for website files/pages (not API calls). Page loads fetch many assets, and many Ghanaian mobile
    users share one carrier IP, so these must not count against the per-IP API flood limit."""
    if method not in ("GET", "HEAD"):
        return False
    suffix = Path(path).suffix.lower()
    first = path.strip("/").split("/", 1)[0]
    if suffix in MEDIA_TYPES:
        return True
    return first not in API_PREFIXES


def resolve_file(root: Path, rel: str) -> Path | None:
    """Map a URL path to a real file inside `root`, or None. Never returns anything outside `root`."""
    if "\x00" in rel or "\\" in rel:
        return None
    parts = [p for p in rel.split("/") if p]
    if any(p.startswith(".") for p in parts):  # blocks "..", ".env", ".git", ...
        return None
    clean = "/".join(parts)

    if not parts:
        candidates = ["index.html"]
    elif clean in CLEAN_URLS:
        candidates = [CLEAN_URLS[clean]]
    else:
        candidates = [clean, clean + ".html", clean + "/index.html"]

    for candidate in candidates:
        try:
            path = (root / candidate).resolve()
        except (OSError, ValueError):
            continue
        if path.is_file() and root in path.parents and path.suffix.lower() in MEDIA_TYPES:
            return path
    return None


def site_csp(settings: Settings) -> str:
    csp = (
        "default-src 'none'; "
        "script-src 'self' https://www.gstatic.com https://apis.google.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn-uicons.flaticon.com; "
        "font-src https://fonts.gstatic.com https://cdn-uicons.flaticon.com; "
        "img-src 'self' data:; "
        "connect-src 'self' https://identitytoolkit.googleapis.com https://securetoken.googleapis.com "
        "https://www.googleapis.com; "
        f"frame-src https://{settings.firebase_project_id}.firebaseapp.com https://accounts.google.com; "
        "base-uri 'none'; object-src 'none'; form-action 'self'; frame-ancestors 'none'"
    )
    if settings.is_production:
        csp += "; upgrade-insecure-requests"
    return csp


def register_frontend(app: FastAPI, root: Path, settings: Settings) -> None:
    csp = site_csp(settings)

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_site(path: str):
        file = resolve_file(root, path)
        if file is None:
            return JSONResponse(
                status_code=404, content={"error": {"code": "not_found", "message": "Not found."}}
            )
        is_page = file.suffix.lower() == ".html"
        headers = {
            "Content-Security-Policy": csp,
            # same-origin would sever the Google/Apple sign-in pop-up from the page that opened it.
            "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
            # Pages revalidate every time (so deploys show up at once); assets can be cached for an hour.
            "Cache-Control": "no-cache" if is_page else "public, max-age=3600",
        }
        if is_page:
            headers["Permissions-Policy"] = "geolocation=(self), camera=(), microphone=(), payment=()"
        return FileResponse(file, media_type=MEDIA_TYPES[file.suffix.lower()], headers=headers)

    log.info("Serving website from %s", root)
