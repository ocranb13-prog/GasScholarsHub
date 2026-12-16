from dataclasses import dataclass

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth

from app.core.errors import AppError
from app.core.firebase import db

ROLES = ("super_admin", "station_admin", "sales_staff", "delivery_operator", "customer")

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    uid: str
    role: str
    email: str | None = None
    phone: str | None = None
    station_id: str | None = None
    partner_id: str | None = None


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


def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> CurrentUser:
    """Verify the Firebase ID token (including revocation), then confirm the
    role claim matches the server-side user record and the account is active."""
    decoded = decode_token(creds)

    uid = decoded["uid"]
    role = decoded.get("role")
    if role not in ROLES:
        raise AppError(403, "no_role", "This account has no access to the platform.")

    snap = db().collection("users").document(uid).get()
    if not snap.exists:
        raise AppError(403, "no_profile", "This account has no profile.")
    profile = snap.to_dict()

    if profile.get("status") != "active":
        raise AppError(403, "account_inactive", "This account is not active.")
    if profile.get("role") != role:
        raise AppError(403, "role_mismatch", "Your access level has changed. Please sign in again.")

    return CurrentUser(
        uid=uid,
        role=role,
        email=profile.get("email"),
        phone=profile.get("phone"),
        station_id=profile.get("stationId"),
        partner_id=profile.get("partnerId"),
    )
