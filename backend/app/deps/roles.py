from fastapi import Depends

from app.core.errors import AppError
from app.core.firebase import db
from app.deps.auth import CurrentUser, get_current_user


# Delegated powers an ordinary Admin may be given by a Super Admin. Super Admin always has all of them.
PERMISSIONS = ("users.view", "stations.review", "catalogue.manage", "audit.view")


def check_permission(user: CurrentUser, permission: str) -> None:
    if user.role == "super_admin":
        return
    if user.role == "admin" and permission in user.permissions:
        return
    raise AppError(403, "forbidden", "You do not have permission to do this.")


def require_permission(permission: str):
    """FastAPI dependency factory: Super Admin, or an Admin who was explicitly granted `permission`."""
    if permission not in PERMISSIONS:
        raise ValueError(f"Unknown permission: {permission}")

    def dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        check_permission(user, permission)
        return user

    return dependency


def check_role(user: CurrentUser, allowed: tuple[str, ...]) -> None:
    if user.role not in allowed:
        raise AppError(403, "forbidden", "You do not have permission to do this.")


def require_role(*allowed: str):
    """FastAPI dependency factory: only the listed roles may call the endpoint."""

    def dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        check_role(user, allowed)
        return user

    return dependency


def check_station_scope(user: CurrentUser, station_id: str) -> None:
    """Super admins may act on any station. Station staff only on their own."""
    if user.role == "super_admin":
        return
    if user.role in ("station_admin", "sales_staff") and user.station_id == station_id:
        return
    raise AppError(403, "wrong_station", "You cannot access this station.")


def check_partner_scope(user: CurrentUser, partner_id: str) -> None:
    if user.role == "super_admin":
        return
    if user.role == "delivery_operator" and user.partner_id == partner_id:
        return
    raise AppError(403, "wrong_partner", "You cannot access this delivery profile.")


def ensure_station_approved(station_id: str) -> None:
    """Unapproved or suspended stations must not operate (used on every station-operational endpoint)."""
    snap = db().collection("stations").document(station_id).get()
    if not snap.exists:
        raise AppError(404, "station_not_found", "Station not found.")
    if snap.to_dict().get("status") != "approved":
        raise AppError(403, "station_not_approved", "This station is not approved to operate.")


def ensure_partner_approved(partner_id: str) -> None:
    snap = db().collection("deliveryPartners").document(partner_id).get()
    if not snap.exists:
        raise AppError(404, "partner_not_found", "Delivery partner not found.")
    if snap.to_dict().get("status") != "approved":
        raise AppError(403, "partner_not_approved", "This delivery partner is not approved to operate.")
