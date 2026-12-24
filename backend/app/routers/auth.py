import time

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials
from firebase_admin import auth
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import EmailStr, Field
from app.core.schemas import PasswordText, StrictModel, StrongPassword

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.firebase import SERVER_TIMESTAMP, db
from app.core.http import client_ip, serialize
from app.deps.auth import ROLE_HOME, CurrentUser, bearer, decode_token, get_current_user_allow_pending
from app.services import arkesel
from app.services.audit import write_audit
from app.services.phone import normalize_gh_phone
from app.services.ratelimit import allow

router = APIRouter(prefix="/auth", tags=["auth"])


class OtpRequest(StrictModel):
    phone: str = Field(min_length=9, max_length=20)


class OtpVerify(StrictModel):
    phone: str = Field(min_length=9, max_length=20)
    code: str = Field(pattern=r"^\d{4,8}$")


def _phone(raw: str) -> str:
    try:
        return normalize_gh_phone(raw)
    except ValueError:
        raise AppError(422, "invalid_phone", "Enter a valid Ghana mobile number, e.g. 024 412 3456.")


@router.post("/customer/otp/request")
def request_otp(body: OtpRequest, request: Request):
    s = get_settings()
    phone = _phone(body.phone)
    ip = client_ip(request)

    if not allow(f"otp-req-phone:{phone}", s.otp_max_requests_per_hour, 3600) or not allow(
        f"otp-req-ip:{ip}", 30, 3600
    ):
        raise AppError(429, "too_many_requests", "Too many code requests. Please try again later.")

    arkesel.generate_otp(phone)
    return {"sent": True, "expiresInSeconds": s.otp_expiry_minutes * 60}


@router.post("/customer/otp/verify")
def verify_otp(body: OtpVerify, request: Request):
    s = get_settings()
    phone = _phone(body.phone)
    ip = client_ip(request)

    if not allow(f"otp-verify-phone:{phone}", s.otp_max_verify_attempts_per_hour, 3600) or not allow(
        f"otp-verify-ip:{ip}", 60, 3600
    ):
        raise AppError(429, "too_many_attempts", "Too many attempts. Please try again later.")

    if not arkesel.verify_otp(phone, body.code):
        raise AppError(401, "invalid_otp", "That code is incorrect or has expired.")

    # One person, one account: if this number is already attached to a customer account (for example one
    # created with Google or Apple), sign into THAT account instead of creating a duplicate.
    owners = list(db().collection("users").where(filter=FieldFilter("phone", "==", phone)).limit(1).stream())
    if owners:
        if owners[0].to_dict().get("role") != "customer":
            raise AppError(403, "not_a_customer", "This number belongs to a staff account. Use the staff login.")
        fb_user = auth.get_user(owners[0].id)
    else:
        e164 = f"+{phone}"
        try:
            fb_user = auth.get_user_by_phone_number(e164)
        except auth.UserNotFoundError:
            fb_user = auth.create_user(phone_number=e164)

    if fb_user.disabled:
        raise AppError(403, "account_disabled", "This account has been disabled.")

    existing_role = (fb_user.custom_claims or {}).get("role")
    if existing_role and existing_role != "customer":
        # A staff/partner phone number can never be used to sign in as a customer.
        raise AppError(403, "not_a_customer", "This number belongs to a staff account. Use the staff login.")

    users = db().collection("users").document(fb_user.uid)
    snap = users.get()
    if snap.exists:
        if snap.to_dict().get("status") != "active":
            raise AppError(403, "account_inactive", "This account is not active.")
    else:
        auth.set_custom_user_claims(fb_user.uid, {"role": "customer"})
        batch = db().batch()
        batch.set(
            users,
            {
                "uid": fb_user.uid,
                "role": "customer",
                "status": "active",
                "name": None,
                "email": None,
                "phone": phone,
                "createdAt": SERVER_TIMESTAMP,
            },
        )
        batch.set(
            db().collection("customers").document(fb_user.uid),
            {"uid": fb_user.uid, "phone": phone, "addresses": [], "createdAt": SERVER_TIMESTAMP},
        )
        batch.commit()
        write_audit(
            actor_uid=fb_user.uid,
            actor_role="customer",
            action="customer.registered",
            target_type="user",
            target_id=fb_user.uid,
            ip=ip,
        )

    token = auth.create_custom_token(fb_user.uid, {"role": "customer"})
    return {"token": token.decode() if isinstance(token, bytes) else token}


class RegisterBody(StrictModel):
    """Public customer sign-up. There is deliberately NO role field: unknown fields are rejected, and the role
    is always set to "customer" on the server."""
    fullName: str = Field(min_length=2, max_length=100)
    email: EmailStr
    phone: str = Field(min_length=9, max_length=20)
    password: StrongPassword
    confirmPassword: PasswordText


@router.post("/register", status_code=201)
def register_customer(body: RegisterBody, request: Request):
    ip = client_ip(request)
    if body.password != body.confirmPassword:
        raise AppError(422, "password_mismatch", "The two passwords do not match.")
    try:
        phone = normalize_gh_phone(body.phone)
    except ValueError:
        raise AppError(422, "invalid_phone", "Enter a valid Ghana mobile number, e.g. 024 412 3456.")

    email = body.email.lower()
    if not (allow(f"register-ip:{ip}", 10, 3600) and allow(f"register-email:{email}", 5, 3600)):
        raise AppError(429, "too_many_requests", "Too many sign-up attempts. Please try again later.")

    try:
        fb_user = auth.create_user(email=email, password=body.password, display_name=body.fullName)
    except auth.EmailAlreadyExistsError:
        raise AppError(409, "email_in_use", "An account with this email already exists. Please log in instead.")

    try:
        auth.set_custom_user_claims(fb_user.uid, {"role": "customer"})
        batch = db().batch()
        batch.set(
            db().collection("users").document(fb_user.uid),
            {
                "uid": fb_user.uid, "role": "customer", "status": "active", "name": body.fullName, "email": email,
                "username": None, "loginType": "email",
                # The number typed at sign-up is NOT verified, so it is kept apart from `phone`. Only a number
                # verified by SMS code becomes `phone` (and can then be used to sign in), which stops anyone
                # claiming another person's number just by typing it.
                "contactPhone": phone, "phone": None,
                "permissions": [], "mustChangePassword": False, "signInProvider": "password",
                "createdAt": SERVER_TIMESTAMP,
            },
        )
        batch.set(
            db().collection("customers").document(fb_user.uid),
            {"uid": fb_user.uid, "phone": None, "addresses": [], "createdAt": SERVER_TIMESTAMP},
        )
        batch.commit()
    except Exception:
        auth.delete_user(fb_user.uid)  # never leave a half-created account behind
        raise AppError(500, "registration_failed", "Could not create your account. Please try again.")

    write_audit(
        actor_uid=fb_user.uid, actor_role="customer", action="customer.registered", target_type="user",
        target_id=fb_user.uid, after={"provider": "password"}, ip=ip,
    )
    return {"registered": True}


class ChangePasswordBody(StrictModel):
    newPassword: StrongPassword
    confirmPassword: PasswordText


RECENT_LOGIN_SECONDS = 600


@router.post("/change-password")
def change_password(body: ChangePasswordBody, request: Request, user: CurrentUser = Depends(get_current_user_allow_pending)):
    """Change your own password. Required after an administrator gives you a temporary one.
    Needs a sign-in within the last 10 minutes, and ends every session so you sign in again with the new password."""
    if body.newPassword != body.confirmPassword:
        raise AppError(422, "password_mismatch", "The two passwords do not match.")
    if user.auth_time is None or time.time() - user.auth_time > RECENT_LOGIN_SECONDS:
        raise AppError(401, "reauth_required", "For your security, please sign in again, then change your password.")

    providers = {p.provider_id for p in auth.get_user(user.uid).provider_data}
    if "password" not in providers:
        raise AppError(409, "no_password_account", "This account signs in with Google, Apple or phone, not a password.")

    auth.update_user(user.uid, password=body.newPassword)
    db().collection("users").document(user.uid).update(
        {"mustChangePassword": False, "passwordChangedAt": SERVER_TIMESTAMP}
    )
    auth.revoke_refresh_tokens(user.uid)
    write_audit(
        actor_uid=user.uid, actor_role=user.role, action="auth.password_changed", target_type="user",
        target_id=user.uid, ip=client_ip(request),
    )
    return {"changed": True, "signInAgain": True}


SOCIAL_PROVIDERS = {"google.com", "apple.com"}


@router.post("/social/session")
def social_session(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(bearer)):
    """Called right after the browser signs in with Google or Apple.

    The browser can prove WHO the person is (Firebase verified it), but it can never choose a ROLE.
    Here the backend decides: social sign-in is for customers only, never staff, partners or admins.
    """
    decoded = decode_token(creds)  # authenticate FIRST: anonymous callers must never cause database writes
    ip = client_ip(request)
    if not allow(f"social:{ip}", 30, 3600):
        raise AppError(429, "too_many_requests", "Too many attempts. Please try again later.")

    uid = decoded["uid"]
    provider = (decoded.get("firebase") or {}).get("sign_in_provider")
    email = (decoded.get("email") or "").lower()

    if provider not in SOCIAL_PROVIDERS:
        raise AppError(403, "unsupported_provider", "This sign-in method is not allowed here.")
    if not email or not decoded.get("email_verified"):
        # Never trust an email the provider has not verified: it could belong to someone else.
        raise AppError(403, "email_not_verified", "Your email address is not verified with that provider.")
    if decoded.get("role") not in (None, "customer"):
        raise AppError(403, "not_a_customer", "Staff accounts must sign in with email and password.")

    users = db().collection("users")
    # A staff/partner/admin email can never be turned into a customer account through a social login.
    for doc in users.where(filter=FieldFilter("email", "==", email)).limit(5).stream():
        if doc.id != uid and doc.to_dict().get("role") != "customer":
            raise AppError(403, "not_a_customer", "This email belongs to a staff account. Use the staff login.")

    ref = users.document(uid)
    snap = ref.get()
    if snap.exists:
        profile = snap.to_dict()
        if profile.get("status") != "active":
            raise AppError(403, "account_inactive", "This account is not active.")
        if profile.get("role") != "customer":
            raise AppError(403, "not_a_customer", "Staff accounts must sign in with email and password.")
        return {"created": False}

    auth.set_custom_user_claims(uid, {"role": "customer"})
    batch = db().batch()
    batch.set(
        ref,
        {
            "uid": uid, "role": "customer", "status": "active", "name": decoded.get("name"), "email": email,
            "phone": None, "signInProvider": provider, "createdAt": SERVER_TIMESTAMP,
        },
    )
    batch.set(
        db().collection("customers").document(uid),
        {"uid": uid, "phone": None, "addresses": [], "createdAt": SERVER_TIMESTAMP},
    )
    batch.commit()
    write_audit(
        actor_uid=uid, actor_role="customer", action="customer.registered", target_type="user", target_id=uid,
        after={"provider": provider}, ip=ip,
    )
    # The browser must refresh its token to receive the new role claim.
    return {"created": True}


@router.get("/me")
def me(user: CurrentUser = Depends(get_current_user_allow_pending)):
    """Who am I, what may I do, and which dashboard is mine. The browser follows this answer; it never decides roles."""
    snap = db().collection("users").document(user.uid).get()
    profile = serialize(snap.to_dict())
    return {
        **profile,
        "permissions": profile.get("permissions") or [],
        "mustChangePassword": bool(profile.get("mustChangePassword")),
        "home": ROLE_HOME[user.role],
    }


@router.post("/revoke-sessions")
def revoke_sessions(request: Request, user: CurrentUser = Depends(get_current_user_allow_pending)):
    """Sign the user out of every device."""
    auth.revoke_refresh_tokens(user.uid)
    write_audit(
        actor_uid=user.uid,
        actor_role=user.role,
        action="auth.sessions_revoked",
        target_type="user",
        target_id=user.uid,
        ip=client_ip(request),
    )
    return {"revoked": True}
