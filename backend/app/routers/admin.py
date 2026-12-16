from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from firebase_admin import auth, firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import EmailStr, Field
from app.core.schemas import StrictModel, StrongPassword

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.firebase import SERVER_TIMESTAMP, db
from app.core.http import client_ip, serialize
from app.deps.auth import ROLES, CurrentUser
from app.deps.roles import require_role
from app.services.audit import write_audit

super_admin = require_role("super_admin")
# Router-level guard: every route in this file requires a Super Admin, even ones added later.
router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(super_admin)])


class CreateAdminBody(StrictModel):
    email: EmailStr
    password: StrongPassword
    name: str = Field(min_length=2, max_length=100)
    phone: str | None = Field(default=None, max_length=20)


def _count(role: str | None = None, status: str | None = None) -> int:
    q = db().collection("users")
    if role:
        q = q.where(filter=FieldFilter("role", "==", role))
    if status:
        q = q.where(filter=FieldFilter("status", "==", status))
    return q.count().get()[0][0].value


@router.get("/stats")
def stats(_: CurrentUser = Depends(super_admin)):
    return {
        "usersByRole": {role: _count(role=role) for role in ROLES},
        "suspendedUsers": _count(status="suspended"),
    }


@router.get("/users")
def list_users(
    role: str | None = Query(default=None),
    status: Literal["active", "suspended"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _: CurrentUser = Depends(super_admin),
):
    if role and role not in ROLES:
        raise AppError(422, "invalid_role", "Unknown role.")
    q = db().collection("users")
    if role:
        q = q.where(filter=FieldFilter("role", "==", role))
    if status:
        q = q.where(filter=FieldFilter("status", "==", status))
    q = q.order_by("createdAt", direction=firestore.Query.DESCENDING).limit(limit)
    return {"users": [serialize(d.to_dict()) for d in q.stream()]}


@router.post("/users/super-admins", status_code=201)
def create_super_admin(body: CreateAdminBody, request: Request, actor: CurrentUser = Depends(super_admin)):
    """Create another Scholars Hub super admin. Station, sales and delivery accounts are
    created through the station / partner approval flows (Phase 2 onward), never here."""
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
        "phone": body.phone,
        "createdAt": SERVER_TIMESTAMP,
    }
    db().collection("users").document(fb_user.uid).set(profile)
    write_audit(
        actor_uid=actor.uid,
        actor_role=actor.role,
        action="user.super_admin_created",
        target_type="user",
        target_id=fb_user.uid,
        after={"email": body.email, "name": body.name},
        ip=client_ip(request),
    )
    return {"uid": fb_user.uid, "email": body.email}


def _set_status(uid: str, new_status: str, request: Request, actor: CurrentUser):
    if uid == actor.uid:
        raise AppError(400, "cannot_modify_self", "You cannot change your own status.")

    ref = db().collection("users").document(uid)
    snap = ref.get()
    if not snap.exists:
        raise AppError(404, "user_not_found", "User not found.")
    before = snap.to_dict()
    if before.get("status") == new_status:
        return {"uid": uid, "status": new_status}

    if new_status == "suspended" and before.get("role") == "super_admin":
        if _count(role="super_admin", status="active") <= 1:
            raise AppError(409, "last_super_admin", "You cannot suspend the last active Super Admin.")

    ref.update({"status": new_status, "statusChangedAt": SERVER_TIMESTAMP, "statusChangedBy": actor.uid})
    auth.update_user(uid, disabled=(new_status == "suspended"))
    if new_status == "suspended":
        auth.revoke_refresh_tokens(uid)

    write_audit(
        actor_uid=actor.uid,
        actor_role=actor.role,
        action=f"user.{new_status}",
        target_type="user",
        target_id=uid,
        before={"status": before.get("status")},
        after={"status": new_status},
        ip=client_ip(request),
    )
    return {"uid": uid, "status": new_status}


@router.post("/users/{uid}/suspend")
def suspend_user(uid: str, request: Request, actor: CurrentUser = Depends(super_admin)):
    return _set_status(uid, "suspended", request, actor)


@router.post("/users/{uid}/reactivate")
def reactivate_user(uid: str, request: Request, actor: CurrentUser = Depends(super_admin)):
    return _set_status(uid, "active", request, actor)


@router.get("/audit-logs")
def audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    _: CurrentUser = Depends(super_admin),
):
    q = db().collection("auditLogs").order_by("at", direction=firestore.Query.DESCENDING).limit(limit)
    return {"logs": [{"id": d.id, **serialize(d.to_dict())} for d in q.stream()]}


@router.get("/diagnostics/client-ip")
def diagnostics_client_ip(request: Request):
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
