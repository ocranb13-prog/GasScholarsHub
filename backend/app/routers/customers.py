from fastapi import APIRouter, Depends, Request
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import Field

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.firebase import SERVER_TIMESTAMP, db
from app.core.http import client_ip
from app.core.schemas import StrictModel
from app.deps.auth import CurrentUser
from app.deps.roles import require_role
from app.services import arkesel
from app.services.audit import write_audit
from app.services.phone import normalize_gh_phone
from app.services.ratelimit import allow

customer_only = require_role("customer")
# Router-level guard: every route in this file is customer-only, even ones added later.
router = APIRouter(prefix="/customers", tags=["customers"], dependencies=[Depends(customer_only)])


class PhoneRequest(StrictModel):
    phone: str = Field(min_length=9, max_length=20)


class PhoneVerify(StrictModel):
    phone: str = Field(min_length=9, max_length=20)
    code: str = Field(pattern=r"^\d{4,8}$")


def _phone(raw: str) -> str:
    try:
        return normalize_gh_phone(raw)
    except ValueError:
        raise AppError(422, "invalid_phone", "Enter a valid Ghana mobile number, e.g. 024 412 3456.")


def _owned_by_someone_else(phone: str, uid: str) -> bool:
    q = db().collection("users").where(filter=FieldFilter("phone", "==", phone)).limit(2)
    return any(d.id != uid for d in q.stream())


@router.post("/phone/otp/request")
def request_phone_code(body: PhoneRequest, request: Request, user: CurrentUser = Depends(customer_only)):
    """Send a code to a number the signed-in customer wants to add to their account."""
    s = get_settings()
    phone = _phone(body.phone)
    ip = client_ip(request)

    if not (
        allow(f"phone-attach-req-user:{user.uid}", s.otp_max_requests_per_hour, 3600)
        and allow(f"phone-attach-req-phone:{phone}", s.otp_max_requests_per_hour, 3600)
        and allow(f"phone-attach-req-ip:{ip}", 30, 3600)
    ):
        raise AppError(429, "too_many_requests", "Too many code requests. Please try again later.")

    if _owned_by_someone_else(phone, user.uid):
        raise AppError(409, "phone_in_use", "That number is already linked to another account.")

    arkesel.generate_otp(phone)
    return {"sent": True, "expiresInSeconds": s.otp_expiry_minutes * 60}


@router.post("/phone/verify")
def verify_phone_code(body: PhoneVerify, request: Request, user: CurrentUser = Depends(customer_only)):
    s = get_settings()
    phone = _phone(body.phone)

    if not (
        allow(f"phone-attach-verify-user:{user.uid}", s.otp_max_verify_attempts_per_hour, 3600)
        and allow(f"phone-attach-verify-phone:{phone}", s.otp_max_verify_attempts_per_hour, 3600)
    ):
        raise AppError(429, "too_many_attempts", "Too many attempts. Please try again later.")

    if not arkesel.verify_otp(phone, body.code):
        raise AppError(401, "invalid_otp", "That code is incorrect or has expired.")

    # Re-check right before saving: another account may have claimed the number since the code was sent.
    if _owned_by_someone_else(phone, user.uid):
        raise AppError(409, "phone_in_use", "That number is already linked to another account.")

    batch = db().batch()
    batch.update(db().collection("users").document(user.uid), {"phone": phone, "phoneVerifiedAt": SERVER_TIMESTAMP})
    batch.update(db().collection("customers").document(user.uid), {"phone": phone})
    batch.commit()
    write_audit(
        actor_uid=user.uid, actor_role=user.role, action="customer.phone_verified", target_type="user",
        target_id=user.uid, ip=client_ip(request),
    )
    return {"phone": phone, "verified": True}
