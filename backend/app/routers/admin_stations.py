import logging
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from firebase_admin import auth, firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import Field
from app.core.schemas import StrictModel

from app.core.errors import AppError
from app.core.firebase import SERVER_TIMESTAMP, db
from app.core.http import client_ip, serialize
from app.deps.auth import CurrentUser
from app.deps.roles import require_permission, require_role
from app.services import arkesel, paystack
from app.services.crypto import decrypt
from app.services.public_profile import sync_public_profile
from app.services.audit import write_audit

log = logging.getLogger("gsh.stations")
stations_review = require_permission("stations.review")
# Only Super Admin or Admin can reach these routes, and an Admin additionally needs the stations.review permission.
router = APIRouter(prefix="/admin/stations", tags=["admin-stations"], dependencies=[Depends(require_role("super_admin", "admin"))])


def _notify(phone: str | None, message: str) -> None:
    """Best-effort SMS. A failed SMS must never undo an approval decision."""
    if not phone:
        return
    try:
        arkesel.send_sms([phone], message)
    except Exception:
        log.exception("Station notification SMS failed")


def _get_station(station_id: str):
    ref = db().collection("stations").document(station_id)
    snap = ref.get()
    if not snap.exists:
        raise AppError(404, "station_not_found", "Station not found.")
    return ref, snap.to_dict()


@router.get("")
def list_stations(
    status: Literal["pending", "approved", "rejected", "suspended"] | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    _: CurrentUser = Depends(stations_review),
):
    q = db().collection("stations")
    if status:
        q = q.where(filter=FieldFilter("status", "==", status))
    q = q.order_by("createdAt", direction=firestore.Query.DESCENDING).limit(limit)
    return {"stations": [{"id": d.id, **serialize(d.to_dict())} for d in q.stream()]}


@router.get("/{station_id}")
def station_detail(station_id: str, _: CurrentUser = Depends(stations_review)):
    _, station = _get_station(station_id)
    payout = db().collection("stationPayouts").document(station_id).get()
    p = payout.to_dict() if payout.exists else {}
    return {
        "id": station_id,
        **serialize(station),
        "payout": {
            "bankCode": p.get("bankCode"),
            "accountName": p.get("accountName"),
            "accountNumberMasked": "••••" + (p.get("accountLast4") or ""),
        },
    }


@router.post("/{station_id}/approve")
def approve_station(station_id: str, request: Request, actor: CurrentUser = Depends(stations_review)):
    ref, station = _get_station(station_id)
    if station["status"] not in ("pending", "rejected"):
        raise AppError(409, "invalid_state", f"A {station['status']} station cannot be approved.")

    payout_ref = db().collection("stationPayouts").document(station_id)
    payout = payout_ref.get().to_dict() or {}

    # Create the Paystack subaccount first; if it fails the station stays unapproved.
    code = payout.get("subaccountCode")
    if not code:
        code = paystack.create_subaccount(
            business_name=station["businessName"],
            bank_code=payout["bankCode"],
            account_number=decrypt(payout["accountNumberEnc"]),
            contact_name=station["ownerName"],
            contact_phone=station["phone"],
        )
        payout_ref.update({"subaccountCode": code})

    ref.update(
        {
            "status": "approved",
            "paystackSubaccountCode": code,
            "approvedBy": actor.uid,
            "approvedAt": SERVER_TIMESTAMP,
            "rejectionReason": None,
        }
    )
    sync_public_profile(station_id, {**station, "status": "approved"})
    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="station.approved", target_type="station",
        target_id=station_id, before={"status": station["status"]}, after={"status": "approved"},
        ip=client_ip(request),
    )
    _notify(station.get("phone"), "Gas Scholars Hub: your station has been approved. Sign in to set your prices and stock.")
    return {"id": station_id, "status": "approved"}


class RejectBody(StrictModel):
    reason: str = Field(min_length=5, max_length=300)


@router.post("/{station_id}/reject")
def reject_station(station_id: str, body: RejectBody, request: Request, actor: CurrentUser = Depends(stations_review)):
    ref, station = _get_station(station_id)
    if station["status"] != "pending":
        raise AppError(409, "invalid_state", "Only pending stations can be rejected.")
    ref.update({"status": "rejected", "rejectionReason": body.reason, "reviewedBy": actor.uid, "reviewedAt": SERVER_TIMESTAMP})
    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="station.rejected", target_type="station",
        target_id=station_id, before={"status": "pending"}, after={"status": "rejected", "reason": body.reason},
        ip=client_ip(request),
    )
    _notify(station.get("phone"), f"Gas Scholars Hub: your station application was not approved. Reason: {body.reason}")
    return {"id": station_id, "status": "rejected"}


def _set_operating_status(station_id: str, new: str, request: Request, actor: CurrentUser):
    ref, station = _get_station(station_id)
    allowed_from = "approved" if new == "suspended" else "suspended"
    if station["status"] != allowed_from:
        raise AppError(409, "invalid_state", f"Cannot move a {station['status']} station to {new}.")
    if new == "approved" and not station.get("paystackSubaccountCode"):
        raise AppError(409, "no_subaccount", "This station has no payout account. Approve it properly first.")

    ref.update({"status": new, "statusChangedBy": actor.uid, "statusChangedAt": SERVER_TIMESTAMP})
    if new == "suspended":
        # Station staff lose access immediately.
        for u in db().collection("users").where(filter=FieldFilter("stationId", "==", station_id)).stream():
            try:
                auth.revoke_refresh_tokens(u.id)
            except Exception:
                log.exception("Could not revoke tokens for %s", u.id)
    sync_public_profile(station_id, {**station, "status": new})
    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action=f"station.{'suspended' if new == 'suspended' else 'reactivated'}",
        target_type="station", target_id=station_id, before={"status": station["status"]}, after={"status": new},
        ip=client_ip(request),
    )
    return {"id": station_id, "status": new}


@router.post("/{station_id}/suspend")
def suspend_station(station_id: str, request: Request, actor: CurrentUser = Depends(stations_review)):
    return _set_operating_status(station_id, "suspended", request, actor)


@router.post("/{station_id}/reactivate")
def reactivate_station(station_id: str, request: Request, actor: CurrentUser = Depends(stations_review)):
    return _set_operating_status(station_id, "approved", request, actor)
