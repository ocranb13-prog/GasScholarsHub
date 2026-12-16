"""Arkesel OTP + SMS wrapper. Every call to Arkesel in the platform goes through here.

Endpoints follow Arkesel's public API docs (OTP generate/verify, SMS v2 send).
Confirm against https://developers.arkesel.com before go-live.
"""
import logging

import httpx

from app.core.config import get_settings
from app.core.errors import AppError

log = logging.getLogger("gsh.arkesel")

OTP_BASE = "https://sms.arkesel.com/api/otp"
SMS_V2_SEND = "https://sms.arkesel.com/api/v2/sms/send"
TIMEOUT = httpx.Timeout(15.0)


def _headers() -> dict:
    key = get_settings().arkesel_api_key
    if not key:
        raise AppError(503, "sms_not_configured", "SMS service is not configured.")
    return {"api-key": key}


def generate_otp(number: str) -> None:
    s = get_settings()
    payload = {
        "expiry": s.otp_expiry_minutes,
        "length": s.otp_length,
        "medium": "sms",
        "message": f"Your Gas Scholars Hub code is %otp_code%. It expires in {s.otp_expiry_minutes} minutes. Do not share it.",
        "number": number,
        "sender_id": s.arkesel_sender_id,
        "type": "numeric",
    }
    try:
        res = httpx.post(f"{OTP_BASE}/generate", headers=_headers(), json=payload, timeout=TIMEOUT)
        data = res.json()
    except (httpx.HTTPError, ValueError):
        log.exception("Arkesel OTP generate failed")
        raise AppError(502, "sms_unavailable", "Could not send the code. Please try again shortly.")

    if str(data.get("code")) != "1000":
        log.warning("Arkesel OTP generate rejected: %s", data)
        raise AppError(502, "sms_failed", "Could not send the code. Please try again shortly.")


def verify_otp(number: str, code: str) -> bool:
    payload = {"code": code, "number": number}
    try:
        res = httpx.post(f"{OTP_BASE}/verify", headers=_headers(), json=payload, timeout=TIMEOUT)
        data = res.json()
    except (httpx.HTTPError, ValueError):
        log.exception("Arkesel OTP verify failed")
        raise AppError(502, "sms_unavailable", "Could not verify the code. Please try again shortly.")
    return str(data.get("code")) == "1100"


def send_sms(numbers: list[str], message: str) -> bool:
    """Transactional SMS (used from Phase 4 onward). Returns True when Arkesel accepts the request."""
    s = get_settings()
    payload = {"sender": s.arkesel_sender_id, "message": message, "recipients": numbers}
    try:
        res = httpx.post(SMS_V2_SEND, headers=_headers(), json=payload, timeout=TIMEOUT)
        data = res.json()
    except (httpx.HTTPError, ValueError):
        log.exception("Arkesel SMS send failed")
        return False
    return str(data.get("status")).lower() == "success"
