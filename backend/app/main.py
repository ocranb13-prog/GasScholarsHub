import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import get_settings, validate_settings
from app.core.errors import register_handlers
from app.core.firebase import init_firebase
from app.core.http import client_ip
from app.core.ratelimit_memory import MemoryRateLimiter
from app.routers import admin, admin_catalogue, admin_stations, auth, customers, public, stations

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

MAX_BODY_BYTES = 64 * 1024  # every legitimate request body here is tiny


def create_app() -> FastAPI:
    settings = get_settings()
    validate_settings(settings)  # refuses to start on unsafe/incomplete configuration
    init_firebase()

    # Docs and schema are only exposed in development. ENV defaults to production.
    app = FastAPI(
        title="Gas Scholars Hub API",
        version="0.2.0",
        debug=False,
        docs_url="/docs" if settings.is_development else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.is_development else None,
    )

    limiter = MemoryRateLimiter(limit=settings.global_rate_limit_per_minute, window_seconds=60)

    @app.middleware("http")
    async def guard_and_headers(request: Request, call_next):
        # 1. Reject oversized bodies early.
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            return JSONResponse(
                status_code=413, content={"error": {"code": "payload_too_large", "message": "Request is too large."}}
            )

        # 2. Coarse per-IP flood protection (per instance). Fine-grained limits (OTP, registration,
        #    login) live in Firestore and apply across all instances.
        if request.method != "OPTIONS" and request.url.path != "/health" and not limiter.allow(client_ip(request)):
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": "60"},
                content={"error": {"code": "too_many_requests", "message": "Too many requests. Slow down."}},
            )

        response = await call_next(request)

        # 3. Security headers on every response.
        h = response.headers
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "no-referrer"
        h["Cache-Control"] = "no-store"
        h["Permissions-Policy"] = "geolocation=(), camera=(), microphone=(), payment=()"
        if settings.is_production:
            h["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
            # This service only returns JSON, so nothing is allowed to load or frame.
            h["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response

    # Added LAST so it is the outermost layer and 413/429 responses also carry CORS headers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origins_list,
        allow_credentials=False,  # we use Bearer tokens, never cookies
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

    register_handlers(app)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(admin_catalogue.router)
    app.include_router(admin_stations.router)
    app.include_router(customers.router)
    app.include_router(public.router)
    app.include_router(stations.router)

    @app.get("/health", tags=["system"])
    def health():
        return {"status": "ok"}

    return app


app = create_app()
