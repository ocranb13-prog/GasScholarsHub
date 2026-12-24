import logging
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from firebase_admin import auth, firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import EmailStr, Field, model_validator

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.firebase import SERVER_TIMESTAMP, db
from app.core.http import client_ip, serialize
from app.core.schemas import StrictModel, StrongPassword
from app.deps.auth import ROLES, CurrentUser
from app.deps.roles import PERMISSIONS, require_permission, require_role
from app.services.accounts import (
    ACCOUNT_STATUSES,
    CREATABLE_ROLES,
    STATION_ROLES,
    normalize_username,
    username_login_email,
)
from app.services.audit import write_audit
from app.services.phone import normalize_gh_phone

log = logging.getLogger("gsh.admin")

super_admin = require_role("super_admin")
users_view = require_permission("users.view")
audit_view = require_permission("audit.view")

# Router-level guard: only a Super Admin or an Admin can reach ANY /admin route. Each endpoint then demands its own
# power (Super Admin only, or a specific permission). tests/test_accounts.py fails if an endpoint forgets to.
router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_role("super_admin", "admin"))])


# ============================================================================ helpers

def _count(role: str | None = None, status: str | None = None) -> int:
    q = db().collection("users")
    if role:
        q = q.where(filter=FieldFilter("role", "==", role))
    if status:
        q = q.where(filter=FieldFilter("status", "==", status))
    return q.count().get()[0][0].value


def _get_user(uid: str):
    ref = db().collection("users").document(uid)
    snap = ref.get()
    if not snap.exists:
        raise AppError(404, "user_not_found", "User not found.")
    return ref, snap.to_dict()


def _phone_or_none(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return normalize_gh_phone(raw)
    except ValueError:
        raise AppError(422, "invalid_phone", "Enter a valid Ghana mobile number.")


def _station_must_exist(station_id: str) -> None:
    if not db().collection("stations").document(station_id).get().exists:
        raise AppError(404, "station_not_found", f"Station '{station_id}' does not exist.")


# ============================================================================ overview + listing

@router.get("/stats")
def stats(_: CurrentUser = Depends(users_view)):
    return {
        "usersByRole": {role: _count(role=role) for role in ROLES},
        "suspendedUsers": _count(status="suspended"),
        "deactivatedUsers": _count(status="deactivated"),
    }


@router.get("/users")
def list_users(
    role: str | None = Query(default=None),
    status: Literal["active", "suspended", "deactivated"] | None = Query(default=None),
    q: str | None = Query(default=None, max_length=64, description="Search name, email, username, phone or station ID"),
    limit: int = Query(default=100, ge=1, le=500),
    _: CurrentUser = Depends(users_view),
):
    if role and role not in ROLES:
        raise AppError(422, "invalid_role", "Unknown role.")
    query = db().collection("users")
    if role:
        query = query.where(filter=FieldFilter("role", "==", role))
    if status:
        query = query.where(filter=FieldFilter("status", "==", status))
    # Firestore cannot do "contains" searches, so a search scans the newest 500 matching accounts.
    query = query.order_by("createdAt", direction=firestore.Query.DESCENDING).limit(500 if q else limit)
    users = [serialize(d.to_dict()) for d in query.stream()]
    if q:
        needle = q.strip().lower()
        keys = ("name", "email", "username", "phone", "contactPhone", "stationId", "uid")
        users = [u for u in users if needle in " ".join(str(u.get(k) or "") for k in keys).lower()][:limit]
    return {"users": users}


@router.get("/users/{uid}")
def get_user(uid: str, _: CurrentUser = Depends(users_view)):
    _, user = _get_user(uid)
    return serialize(user)


# ============================================================================ create accounts

class CreateAccountBody(StrictModel):
    role: Literal["admin", "station_admin", "sales_staff", "delivery_operator"]
    name: str = Field(min_length=2, max_length=100)
    loginType: Literal["email", "username"]
    email: EmailStr | None = None
    username: str | None = Field(default=None, max_length=32)
    phone: str | None = Field(default=None, max_length=20)
    temporaryPassword: StrongPassword
    stationId: str | None = Field(default=None, max_length=64)
    stationIds: list[str] = Field(default_factory=list, max_length=50)
    permissions: list[str] = Field(default_factory=list, max_length=len(PERMISSIONS))

    @model_validator(mode="after")
    def _consistent(self):
        if self.loginType == "email":
            if not self.email or self.username:
                raise ValueError("Provide an email address (and no username) for email login.")
        else:
            if not self.username or self.email:
                raise ValueError("Provide a username (and no email address) for username login.")
            self.username = normalize_username(self.username)
        if self.role in STATION_ROLES and not self.stationId:
            raise ValueError("A station ID is required for station administrators and sales staff.")
        if self.role not in STATION_ROLES and self.stationId:
            raise ValueError("A station ID applies only to station administrators and sales staff.")
        if self.role != "delivery_operator" and self.stationIds:
            raise ValueError("Linked stations apply only to delivery partners.")
        if self.role != "admin" and self.permissions:
            raise ValueError("Permissions apply only to Administrators.")
        if not set(self.permissions) <= set(PERMISSIONS):
            raise ValueError("Unknown permission.")
        if self.role == "delivery_operator" and not self.phone:
            raise ValueError("A phone number is required for delivery partners.")
        return self


@router.post("/users", status_code=201)
def create_account(body: CreateAccountBody, request: Request, actor: CurrentUser = Depends(super_admin)):
    """Super Admin creates every privileged account. The temporary password is set in Firebase Authentication
    only: it is never stored in Firestore, never logged and never returned. The account must change it on first login."""
    phone = _phone_or_none(body.phone)
    if body.stationId:
        _station_must_exist(body.stationId)
    for station_id in body.stationIds:
        _station_must_exist(station_id)

    login_email = body.email.lower() if body.loginType == "email" else username_login_email(body.username)
    partner_ref = db().collection("deliveryPartners").document() if body.role == "delivery_operator" else None

    try:
        fb = auth.create_user(email=login_email, password=body.temporaryPassword, display_name=body.name)
    except auth.EmailAlreadyExistsError:
        raise AppError(409, "login_in_use", "That email address or username is already in use.")

    claims: dict = {"role": body.role}
    if body.stationId:
        claims["stationId"] = body.stationId
    if partner_ref:
        claims["partnerId"] = partner_ref.id

    profile = {
        "uid": fb.uid,
        "role": body.role,
        "status": "active",
        "name": body.name,
        "email": body.email.lower() if body.email else None,
        "username": body.username,
        "loginType": body.loginType,
        "phone": phone,
        "permissions": sorted(set(body.permissions)),
        "mustChangePassword": True,
        "createdBy": actor.uid,
        "createdAt": SERVER_TIMESTAMP,
    }
    if body.stationId:
        profile["stationId"] = body.stationId
    if partner_ref:
        profile["partnerId"] = partner_ref.id
        profile["stationIds"] = body.stationIds

    try:
        auth.set_custom_user_claims(fb.uid, claims)
        batch = db().batch()
        batch.set(db().collection("users").document(fb.uid), profile)
        if partner_ref:
            batch.set(
                partner_ref,
                {
                    "partnerId": partner_ref.id, "uid": fb.uid, "name": body.name, "phone": phone,
                    "stationIds": body.stationIds, "status": "approved", "approvedBy": actor.uid,
                    "createdAt": SERVER_TIMESTAMP,
                },
            )
        batch.commit()
    except Exception:
        log.exception("Account creation failed; rolling back the Firebase user")
        try:
            auth.delete_user(fb.uid)
        except Exception:
            log.exception("Rollback failed for %s", fb.uid)
        raise AppError(500, "account_create_failed", "Could not create the account. Please try again.")

    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="user.created", target_type="user", target_id=fb.uid,
        after={k: profile[k] for k in ("role", "name", "email", "username", "stationId", "partnerId", "permissions") if k in profile},
        ip=client_ip(request),
    )
    return {
        "uid": fb.uid,
        "role": body.role,
        "loginIdentifier": body.email.lower() if body.email else body.username,
        "mustChangePassword": True,
    }


class CreateAdminBody(StrictModel):
    email: EmailStr
    password: StrongPassword
    name: str = Field(min_length=2, max_length=100)
    phone: str | None = Field(default=None, max_length=20)


@router.post("/users/super-admins", status_code=201)
def create_super_admin(body: CreateAdminBody, request: Request, actor: CurrentUser = Depends(super_admin)):
    """Create another Scholars Hub Super Admin. Only an existing Super Admin can do this; no other role, and no
    public endpoint, can ever create one."""
    try:
        fb_user = auth.create_user(
            email=body.email, password=body.password, display_name=body.name, email_verified=False
        )
    except auth.EmailAlreadyExistsError:
        raise AppError(409, "email_in_use", "An account with this email already exists.")

    auth.set_custom_user_claims(fb_user.uid, {"role": "super_admin"})
    profile = {
        "uid": fb_user.uid,
        "role": "super_admin",
        "status": "active",
        "name": body.name,
        "email": body.email,
        "username": None,
        "loginType": "email",
        "phone": body.phone,
        "permissions": [],
        "mustChangePassword": True,
        "createdBy": actor.uid,
        "createdAt": SERVER_TIMESTAMP,
    }
    db().collection("users").document(fb_user.uid).set(profile)
    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="user.super_admin_created", target_type="user",
        target_id=fb_user.uid, after={"email": body.email, "name": body.name}, ip=client_ip(request),
    )
    return {"uid": fb_user.uid, "email": body.email}


# ============================================================================ edit accounts + permissions

class EditAccountBody(StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    stationId: str | None = Field(default=None, max_length=64)
    stationIds: list[str] | None = Field(default=None, max_length=50)
    permissions: list[str] | None = Field(default=None, max_length=len(PERMISSIONS))


@router.patch("/users/{uid}")
def edit_account(uid: str, body: EditAccountBody, request: Request, actor: CurrentUser = Depends(super_admin)):
    """Edit name, phone, station assignment (staff), linked stations (delivery) or permissions (admins).
    A role can never be changed: create a new account instead, so claims and records cannot drift apart."""
    ref, target = _get_user(uid)
    role = target.get("role")
    if role == "customer":
        raise AppError(409, "customer_not_editable", "Customer profiles are managed by the customers themselves.")

    sent = body.model_fields_set
    changes: dict = {}
    if "name" in sent and body.name:
        changes["name"] = body.name
    if "phone" in sent:
        changes["phone"] = _phone_or_none(body.phone)
    if "stationId" in sent:
        if role not in STATION_ROLES or not body.stationId:
            raise AppError(422, "invalid_field", "A station ID applies only to station administrators and sales staff.")
        _station_must_exist(body.stationId)
        changes["stationId"] = body.stationId
    if "stationIds" in sent:
        if role != "delivery_operator" or body.stationIds is None:
            raise AppError(422, "invalid_field", "Linked stations apply only to delivery partners.")
        for station_id in body.stationIds:
            _station_must_exist(station_id)
        changes["stationIds"] = body.stationIds
    if "permissions" in sent:
        if role != "admin" or body.permissions is None:
            raise AppError(422, "invalid_field", "Permissions apply only to Administrators.")
        if not set(body.permissions) <= set(PERMISSIONS):
            raise AppError(422, "invalid_permission", "Unknown permission.")
        changes["permissions"] = sorted(set(body.permissions))
    if not changes:
        raise AppError(422, "nothing_to_update", "No changes supplied.")

    ref.update({**changes, "updatedAt": SERVER_TIMESTAMP, "updatedBy": actor.uid})
    if "name" in changes:
        auth.update_user(uid, display_name=changes["name"])

    partner_id = target.get("partnerId")
    if role == "delivery_operator" and partner_id:
        partner_changes = {k: changes[k] for k in ("name", "phone", "stationIds") if k in changes}
        if partner_changes:
            partner_ref = db().collection("deliveryPartners").document(partner_id)
            if partner_ref.get().exists:
                partner_ref.update(partner_changes)

    if "stationId" in changes:
        # Keep the sign-in claim in step with the record, and end old sessions so the new station applies at once.
        claims = dict(auth.get_user(uid).custom_claims or {})
        claims["stationId"] = changes["stationId"]
        auth.set_custom_user_claims(uid, claims)
        auth.revoke_refresh_tokens(uid)

    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="user.updated", target_type="user", target_id=uid,
        before={k: target.get(k) for k in changes}, after=changes, ip=client_ip(request),
    )
    return {"uid": uid, **changes}


# ============================================================================ status: activate / suspend / deactivate

_STATUS_ACTIONS = {"active": "user.reactivated", "suspended": "user.suspended", "deactivated": "user.deactivated"}


def _set_status(uid: str, new_status: str, request: Request, actor: CurrentUser):
    if new_status not in ACCOUNT_STATUSES:  # a real check: unlike assert, it cannot be stripped by `python -O`
        raise ValueError(f"Unknown account status: {new_status}")
    if uid == actor.uid:
        raise AppError(400, "cannot_modify_self", "You cannot change your own status.")

    ref, before = _get_user(uid)
    if before.get("status") == new_status:
        return {"uid": uid, "status": new_status}

    if new_status != "active" and before.get("role") == "super_admin" and before.get("status") == "active":
        if _count(role="super_admin", status="active") <= 1:
            raise AppError(409, "last_super_admin", "You cannot suspend or deactivate the last active Super Admin.")

    ref.update({"status": new_status, "statusChangedAt": SERVER_TIMESTAMP, "statusChangedBy": actor.uid})
    auth.update_user(uid, disabled=(new_status != "active"))
    if new_status != "active":
        auth.revoke_refresh_tokens(uid)  # signed out everywhere, immediately

    partner_id = before.get("partnerId")
    if before.get("role") == "delivery_operator" and partner_id:
        partner_ref = db().collection("deliveryPartners").document(partner_id)
        if partner_ref.get().exists:  # an unapproved or suspended partner must never operate
            partner_ref.update({"status": "approved" if new_status == "active" else "suspended"})

    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action=_STATUS_ACTIONS[new_status], target_type="user",
        target_id=uid, before={"status": before.get("status")}, after={"status": new_status}, ip=client_ip(request),
    )
    return {"uid": uid, "status": new_status}


@router.post("/users/{uid}/suspend")
def suspend_user(uid: str, request: Request, actor: CurrentUser = Depends(super_admin)):
    return _set_status(uid, "suspended", request, actor)


@router.post("/users/{uid}/deactivate")
def deactivate_user(uid: str, request: Request, actor: CurrentUser = Depends(super_admin)):
    return _set_status(uid, "deactivated", request, actor)


@router.post("/users/{uid}/reactivate")
def reactivate_user(uid: str, request: Request, actor: CurrentUser = Depends(super_admin)):
    return _set_status(uid, "active", request, actor)


# ============================================================================ reset password

class ResetPasswordBody(StrictModel):
    temporaryPassword: StrongPassword


@router.post("/users/{uid}/reset-password")
def reset_password(uid: str, body: ResetPasswordBody, request: Request, actor: CurrentUser = Depends(super_admin)):
    """Super Admin sets a new TEMPORARY password for a staff/partner/admin account. The person must change it at
    their next sign-in, and every existing session is ended now."""
    if uid == actor.uid:
        raise AppError(400, "cannot_modify_self", "Change your own password from your account page.")
    ref, target = _get_user(uid)
    if target.get("role") == "customer":
        raise AppError(422, "invalid_target", "Customers reset their own password (or use Google, Apple or phone sign-in).")

    auth.update_user(uid, password=body.temporaryPassword)
    ref.update({"mustChangePassword": True, "passwordResetAt": SERVER_TIMESTAMP, "passwordResetBy": actor.uid})
    auth.revoke_refresh_tokens(uid)
    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="user.password_reset", target_type="user", target_id=uid,
        ip=client_ip(request),
    )
    return {"uid": uid, "mustChangePassword": True}


# ============================================================================ audit log + diagnostics

@router.get("/audit-logs")
def audit_logs(limit: int = Query(default=50, ge=1, le=200), _: CurrentUser = Depends(audit_view)):
    q = db().collection("auditLogs").order_by("at", direction=firestore.Query.DESCENDING).limit(limit)
    return {"logs": [{"id": d.id, **serialize(d.to_dict())} for d in q.stream()]}


@router.get("/diagnostics/client-ip")
def diagnostics_client_ip(request: Request, _: CurrentUser = Depends(super_admin)):
    """Use after every deploy or hosting change to confirm rate limiting sees the REAL visitor address.

    Call it normally, then again with a forged header (curl -H "X-Forwarded-For: 6.6.6.6" ...).
    `detectedIp` must be your real public IP in BOTH calls. If it shows 6.6.6.6 or the host's internal
    address, TRUSTED_PROXY_HOPS is wrong and rate limiting can be bypassed or will punish everyone together.
    """
    return {
        "detectedIp": client_ip(request),
        "xForwardedFor": request.headers.get("x-forwarded-for"),
        "socketPeer": request.client.host if request.client else None,
        "trustedProxyHops": get_settings().trusted_proxy_hops,
    }
