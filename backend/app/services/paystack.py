"""Paystack wrapper (documented endpoints only: bank list, subaccount).

Instant settlement works through Paystack split payments: each station has a subaccount and
every transaction names it (Phase 4). Confirm with Paystack that subaccounts and split payments
are enabled for your Ghana merchant account, including mobile-money settlement accounts.
"""
import logging
import time

import httpx

from app.core.config import get_settings
from app.core.errors import AppError

log = logging.getLogger("gsh.paystack")

BASE = "https://api.paystack.co"
TIMEOUT = httpx.Timeout(20.0)
_bank_cache: dict = {"at": 0.0, "data": []}


def _headers() -> dict:
    key = get_settings().paystack_secret_key
    if not key:
        raise AppError(503, "payments_not_configured", "Payment service is not configured.")
    return {"Authorization": f"Bearer {key}"}


def list_banks() -> list[dict]:
    """Ghana banks and mobile-money providers, cached for an hour."""
    if time.time() - _bank_cache["at"] < 3600 and _bank_cache["data"]:
        return _bank_cache["data"]
    items: list[dict] = []
    for kind in ("ghipss", "mobile_money"):
        try:
            res = httpx.get(
                f"{BASE}/bank",
                headers=_headers(),
                params={"country": "ghana", "type": kind, "perPage": 100},
                timeout=TIMEOUT,
            )
            body = res.json()
        except (httpx.HTTPError, ValueError):
            log.exception("Paystack bank list failed (%s)", kind)
            continue
        for b in body.get("data") or []:
            items.append({"name": b.get("name"), "code": b.get("code"), "type": kind})
    if not items:
        raise AppError(502, "banks_unavailable", "Could not load banks. Please try again shortly.")
    _bank_cache.update(at=time.time(), data=items)
    return items


def create_subaccount(
    *, business_name: str, bank_code: str, account_number: str, contact_name: str, contact_phone: str
) -> str:
    """Create the station's settlement subaccount and return its code."""
    payload = {
        "business_name": business_name,
        "settlement_bank": bank_code,
        "account_number": account_number,
        "percentage_charge": 0,  # real split is set per transaction in Phase 4
        "primary_contact_name": contact_name,
        "primary_contact_phone": contact_phone,
    }
    try:
        res = httpx.post(f"{BASE}/subaccount", headers=_headers(), json=payload, timeout=TIMEOUT)
        body = res.json()
    except (httpx.HTTPError, ValueError):
        log.exception("Paystack subaccount creation failed")
        raise AppError(502, "paystack_unavailable", "Payment provider is unavailable. Try again shortly.")

    code = (body.get("data") or {}).get("subaccount_code")
    if not body.get("status") or not code:
        log.warning("Paystack rejected subaccount: %s", body.get("message"))
        raise AppError(
            502, "subaccount_failed", f"Paystack rejected the payout account: {body.get('message', 'unknown error')}"
        )
    return code
