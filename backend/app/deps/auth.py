from dataclasses import dataclass

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth

from app.core.errors import AppError
from app.core.firebase import db

ROLES = ("super_admin", "admin", "station_admin", "sales_staff", "delivery_operator", "customer")

# Single source of truth for "which dashboard does this role open". The browser follows what the backend says.
ROLE_HOME = {
    "super_admin": "/admin/index.html",
    "admin": "/admin/index.html",
    "station_admin": "/station/index.html",
    "sales_staff": "/sales/index.html",
    "delivery_operator": "/delivery/index.html",
    "customer": "/customer/index.html",
}

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    uid: str
    role: str
    email: str | None = None
    phone: str | None = None
    station_id: str | None = None
    partner_id: str | None = None
    name: str | None = None
    permissions: tuple[str, ...] = ()
    must_change_password: bool = False
    auth_time: int | None = None


def decode_token(creds: HTTPAuthorizationCredentials | None) -> dict:
    """Verify a Firebase ID token (signature, expiry, AND revocation). Shared by every authenticated entry point."""
    if creds is None or not creds.credentials:
        raise AppError(401, "unauthenticated", "Please sign in to continue.")
    try:
        return auth.verify_id_token(creds.credentials, check_revoked=True)
    except auth.RevokedIdTokenError:
        raise AppError(401, "session_revoked", "Your session has ended. Please sign in again.")
    except auth.UserDisabledError:
        raise AppError(403, "account_disabled", "This account has been disabled.")
    except Exception:
        raise AppError(401, "invalid_token", "Your session is invalid or has expired.")


def _load_user(
    creds: HTTPAuthorizationCredentials | None,
    allow_pending_password: bool
) -> CurrentUser:
    """Verify Firebase token and load the user's authorized Firestore profile."""

    decoded = decode_token(creds)
    uid = decoded["uid"]

    # Retrieve the user's profile from Firestore
    snap = db().collection("users").document(uid).get()

    if not snap.exists:
        raise AppError(
            403,
            "no_profile",
            "This account has no profile."
        )

    profile = snap.to_dict() or {}

    # Get role from the trusted Firestore record
    role = profile.get("role")

    if role not in ROLES:
        raise AppError(
            403,
            "no_role",
            "This account has no access to the platform."
        )

    # Confirm account is active
    if profile.get("status") != "active":
        raise AppError(
            403,
            "account_inactive",
            "This account is not active. Contact your administrator."
        )

    # Check password-change requirement
    must_change = bool(profile.get("mustChangePassword"))

    if must_change and not allow_pending_password:
        raise AppError(
            403,
            "password_change_required",
            "You must change your temporary password before continuing."
        )

    return CurrentUser(
        uid=uid,
        role=role,
        email=profile.get("email"),
        phone=profile.get("phone"),
        station_id=profile.get("stationId"),
        partner_id=profile.get("partnerId"),
        name=profile.get("name"),
        permissions=tuple(profile.get("permissions") or ()),
        must_change_password=must_change,
        auth_time=decoded.get("auth_time"),
    )


def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> CurrentUser:
    """Standard guard for every protected endpoint. Accounts with a temporary password are blocked until it is changed."""
    return _load_user(creds, allow_pending_password=False)


def get_current_user_allow_pending(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> CurrentUser:
    """Only for the few endpoints a user needs in order to FINISH changing a temporary password: /auth/me,
    /auth/change-password and /auth/revoke-sessions."""
    return _load_user(creds, allow_pending_password=True)
