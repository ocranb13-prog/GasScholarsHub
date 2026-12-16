from datetime import datetime

from fastapi import Request

from app.core.config import get_settings


def client_ip(request: Request) -> str:
    """Real client IP behind Cloud Run / a proxy.

    The FIRST X-Forwarded-For entry is supplied by the client and can be forged, which would let an
    attacker dodge every rate limit. Each trusted proxy appends the address it saw, so we read the
    entry added by our own proxy: the Nth from the END, where N = TRUSTED_PROXY_HOPS (Cloud Run = 1).
    """
    hops = get_settings().trusted_proxy_hops
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and hops > 0:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
    return request.client.host if request.client else "unknown"


def serialize(value):
    """Make Firestore documents JSON-safe (timestamps become ISO strings)."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: serialize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [serialize(v) for v in value]
    return value
