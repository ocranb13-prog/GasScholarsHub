import logging

from fastapi import APIRouter, Depends, Request
from firebase_admin import auth
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import EmailStr, Field, field_validator
from app.core.schemas import StrictModel, StrongPassword

from app.core.errors import AppError
from app.core.firebase import SERVER_TIMESTAMP, db
from app.core.http import client_ip, serialize
from app.deps.auth import CurrentUser
from app.deps.roles import check_station_scope, ensure_station_approved, require_role
from app.services.audit import write_audit
from app.services.crypto import encrypt
from app.services.geo import encode_geohash
from app.services.phone import normalize_gh_phone
from app.services.ratelimit import allow
from app.services.validators import in_ghana, normalize_ghanapost_gps

log = logging.getLogger("gsh.stations")
router = APIRouter(prefix="/stations", tags=["stations"])

station_admin_only = require_role("station_admin")
station_team = require_role("station_admin", "sales_staff", "super_admin")

MAX_STAFF = 20


# ---------------- registration (public) ----------------

class StationRegister(StrictModel):
    businessName: str = Field(min_length=3, max_length=120)
    ownerName: str = Field(min_length=3, max_length=100)
    email: EmailStr
    password: StrongPassword
    phone: str = Field(min_length=9, max_length=20)
    licenceNo: str = Field(min_length=3, max_length=60)
    npaPermitNo: str = Field(min_length=3, max_length=60)
    region: str = Field(min_length=2, max_length=60)
    district: str = Field(min_length=2, max_length=80)
    address: str = Field(min_length=5, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    ghanaPostGps: str = Field(min_length=7, max_length=14)
    bankCode: str = Field(min_length=1, max_length=20)
    accountNumber: str = Field(pattern=r"^\d{8,16}$")
    accountName: str = Field(min_length=3, max_length=100)

    @field_validator("businessName", "ownerName", "address", "region", "district", "accountName")
    @classmethod
    def strip(cls, v: str) -> str:
        return v.strip()


@router.post("/register", status_code=201)
def register_station(body: StationRegister, request: Request):
    ip = client_ip(request)
    if not allow(f"station-register:{ip}", 5, 3600):
        raise AppError(429, "too_many_requests", "Too many registrations from this network. Try again later.")

    try:
        phone = normalize_gh_phone(body.phone)
    except ValueError:
        raise AppError(422, "invalid_phone", "Enter a valid Ghana mobile number.")
    try:
        gps = normalize_ghanapost_gps(body.ghanaPostGps)
    except ValueError:
        raise AppError(422, "invalid_gps", "Enter a valid GhanaPostGPS address, e.g. AK-039-5028.")
    if not in_ghana(body.lat, body.lng):
        raise AppError(422, "invalid_location", "The map location must be inside Ghana.")

    # Encrypt first: if secure storage is misconfigured we fail before creating any account.
    encrypted_account = encrypt(body.accountNumber)

    station_ref = db().collection("stations").document()
    station_id = station_ref.id

    try:
        fb_user = auth.create_user(email=body.email, password=body.password, display_name=body.ownerName)
    except auth.EmailAlreadyExistsError:
        raise AppError(409, "email_in_use", "An account with this email already exists.")

    try:
        auth.set_custom_user_claims(fb_user.uid, {"role": "station_admin", "stationId": station_id})
        batch = db().batch()
        batch.set(
            station_ref,
            {
                "businessName": body.businessName,
                "ownerUid": fb_user.uid,
                "ownerName": body.ownerName,
                "email": body.email,
                "phone": phone,
                "licenceNo": body.licenceNo.strip(),
                "npaPermitNo": body.npaPermitNo.strip(),
                "region": body.region,
                "district": body.district,
                "address": body.address,
                "location": {"lat": body.lat, "lng": body.lng, "geohash": encode_geohash(body.lat, body.lng)},
                "ghanaPostGps": gps,
                "status": "pending",
                "createdAt": SERVER_TIMESTAMP,
            },
        )
        # Bank / MoMo details live in a backend-only collection (clients can never read it).
        batch.set(
            db().collection("stationPayouts").document(station_id),
            {
                "bankCode": body.bankCode,
                "accountNumberEnc": encrypted_account,
                "accountLast4": body.accountNumber[-4:],
                "accountName": body.accountName,
            },
        )
        batch.set(
            db().collection("users").document(fb_user.uid),
            {
                "uid": fb_user.uid, "role": "station_admin", "status": "active", "name": body.ownerName,
                "email": body.email, "username": None, "loginType": "email", "phone": phone, "stationId": station_id,
                "permissions": [], "mustChangePassword": False, "createdAt": SERVER_TIMESTAMP,
            },
        )
        batch.commit()
    except Exception:
        log.exception("Station registration failed; rolling back auth user")
        try:
            auth.delete_user(fb_user.uid)
        except Exception:
            log.exception("Rollback failed for %s", fb_user.uid)
        raise AppError(500, "registration_failed", "Could not complete registration. Please try again.")

    write_audit(
        actor_uid=fb_user.uid, actor_role="station_admin", action="station.registered",
        target_type="station", target_id=station_id, after={"businessName": body.businessName}, ip=ip,
    )
    return {"stationId": station_id, "status": "pending"}


# ---------------- own station ----------------

def _station_or_404(station_id: str) -> dict:
    snap = db().collection("stations").document(station_id).get()
    if not snap.exists:
        raise AppError(404, "station_not_found", "Station not found.")
    return snap.to_dict()


@router.get("/me")
def my_station(user: CurrentUser = Depends(station_team)):
    if not user.station_id:
        raise AppError(404, "no_station", "No station is linked to this account.")
    return {"id": user.station_id, **serialize(_station_or_404(user.station_id))}


# ---------------- inventory ----------------

class InventoryBody(StrictModel):
    pricePesewas: int = Field(gt=0, le=500_000)   # up to GHS 5,000
    stock: int = Field(ge=0, le=100_000)
    available: bool = True


@router.get("/{station_id}/inventory")
def get_inventory(station_id: str, user: CurrentUser = Depends(station_team)):
    check_station_scope(user, station_id)
    mine = {
        d.to_dict()["productId"]: d.to_dict()
        for d in db().collection("stationInventory").where(filter=FieldFilter("stationId", "==", station_id)).stream()
    }
    rows = []
    for p in db().collection("products").where(filter=FieldFilter("active", "==", True)).stream():
        inv = mine.get(p.id)
        rows.append(
            {
                "productId": p.id,
                **{k: p.to_dict().get(k) for k in ("name", "brand", "cylinderKg", "type", "depositPesewas", "requiresEmptyReturn")},
                "pricePesewas": inv["pricePesewas"] if inv else None,
                "stock": inv["stock"] if inv else 0,
                "available": inv["available"] if inv else False,
            }
        )
    rows.sort(key=lambda r: (r["cylinderKg"], r["type"], r["brand"]))
    return {"inventory": rows}


@router.put("/{station_id}/inventory/{product_id}")
def set_inventory(
    station_id: str, product_id: str, body: InventoryBody, request: Request,
    user: CurrentUser = Depends(station_admin_only),
):
    check_station_scope(user, station_id)
    ensure_station_approved(station_id)

    product = db().collection("products").document(product_id).get()
    if not product.exists or not product.to_dict().get("active"):
        raise AppError(404, "product_not_found", "That product is not available in the catalogue.")

    ref = db().collection("stationInventory").document(f"{station_id}_{product_id}")
    before = ref.get().to_dict()
    data = {
        "stationId": station_id, "productId": product_id, "pricePesewas": body.pricePesewas,
        "stock": body.stock, "available": body.available, "updatedAt": SERVER_TIMESTAMP, "updatedBy": user.uid,
    }
    ref.set(data, merge=True)
    write_audit(
        actor_uid=user.uid, actor_role=user.role, action="inventory.updated", target_type="stationInventory",
        target_id=ref.id,
        before={k: before.get(k) for k in ("pricePesewas", "stock", "available")} if before else None,
        after=body.model_dump(), ip=client_ip(request),
    )
    return {"productId": product_id, **body.model_dump()}


# ---------------- delivery zones ----------------

class ZoneFeeBody(StrictModel):
    feePesewas: int = Field(ge=0, le=100_000)  # up to GHS 1,000
    active: bool = True


@router.get("/{station_id}/zones")
def get_zones(station_id: str, user: CurrentUser = Depends(station_team)):
    check_station_scope(user, station_id)
    mine = {
        d.to_dict()["zoneId"]: d.to_dict()
        for d in db().collection("stationZones").where(filter=FieldFilter("stationId", "==", station_id)).stream()
    }
    rows = []
    for z in db().collection("zones").where(filter=FieldFilter("active", "==", True)).stream():
        s = mine.get(z.id)
        rows.append(
            {
                "zoneId": z.id, "name": z.to_dict()["name"], "region": z.to_dict()["region"],
                "districts": z.to_dict()["districts"],
                "feePesewas": s["feePesewas"] if s else None, "active": s["active"] if s else False,
            }
        )
    rows.sort(key=lambda r: (r["region"], r["name"]))
    return {"zones": rows}


@router.put("/{station_id}/zones/{zone_id}")
def set_zone_fee(
    station_id: str, zone_id: str, body: ZoneFeeBody, request: Request,
    user: CurrentUser = Depends(station_admin_only),
):
    check_station_scope(user, station_id)
    ensure_station_approved(station_id)
    zone = db().collection("zones").document(zone_id).get()
    if not zone.exists or not zone.to_dict().get("active"):
        raise AppError(404, "zone_not_found", "That delivery zone is not available.")

    ref = db().collection("stationZones").document(f"{station_id}_{zone_id}")
    ref.set(
        {"stationId": station_id, "zoneId": zone_id, "feePesewas": body.feePesewas, "active": body.active,
         "updatedAt": SERVER_TIMESTAMP},
        merge=True,
    )
    write_audit(
        actor_uid=user.uid, actor_role=user.role, action="station_zone.updated", target_type="stationZone",
        target_id=ref.id, after=body.model_dump(), ip=client_ip(request),
    )
    return {"zoneId": zone_id, **body.model_dump()}


# ---------------- staff ----------------

class StaffCreate(StrictModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    phone: str = Field(min_length=9, max_length=20)
    password: StrongPassword


def _team(station_id: str):
    q = db().collection("users").where(filter=FieldFilter("stationId", "==", station_id))
    return [d.to_dict() for d in q.stream() if d.to_dict().get("role") == "sales_staff"]


@router.get("/{station_id}/staff")
def list_staff(station_id: str, user: CurrentUser = Depends(station_admin_only)):
    check_station_scope(user, station_id)
    staff = sorted(_team(station_id), key=lambda s: s.get("name", ""))
    return {"staff": [serialize(s) for s in staff]}


@router.post("/{station_id}/staff", status_code=201)
def create_staff(station_id: str, body: StaffCreate, request: Request, user: CurrentUser = Depends(station_admin_only)):
    check_station_scope(user, station_id)
    ensure_station_approved(station_id)
    try:
        phone = normalize_gh_phone(body.phone)
    except ValueError:
        raise AppError(422, "invalid_phone", "Enter a valid Ghana mobile number.")
    if len(_team(station_id)) >= MAX_STAFF:
        raise AppError(409, "staff_limit", f"A station can have at most {MAX_STAFF} sales staff.")

    try:
        fb = auth.create_user(email=body.email, password=body.password, display_name=body.name)
    except auth.EmailAlreadyExistsError:
        raise AppError(409, "email_in_use", "An account with this email already exists.")

    try:
        auth.set_custom_user_claims(fb.uid, {"role": "sales_staff", "stationId": station_id})
        db().collection("users").document(fb.uid).set(
            {
                "uid": fb.uid, "role": "sales_staff", "status": "active", "name": body.name, "email": body.email,
                "username": None, "loginType": "email", "phone": phone, "stationId": station_id, "permissions": [],
                "mustChangePassword": True, "createdAt": SERVER_TIMESTAMP, "createdBy": user.uid,
            }
        )
    except Exception:
        log.exception("Staff creation failed; rolling back")
        auth.delete_user(fb.uid)
        raise AppError(500, "staff_create_failed", "Could not create the account. Please try again.")

    write_audit(
        actor_uid=user.uid, actor_role=user.role, action="staff.created", target_type="user", target_id=fb.uid,
        after={"name": body.name, "stationId": station_id}, ip=client_ip(request),
    )
    return {"uid": fb.uid}


def _set_staff_status(station_id: str, uid: str, new: str, request: Request, user: CurrentUser):
    check_station_scope(user, station_id)
    if uid == user.uid:
        raise AppError(400, "cannot_modify_self", "You cannot change your own status.")
    ref = db().collection("users").document(uid)
    snap = ref.get()
    target = snap.to_dict() if snap.exists else None
    # Station admins may only manage sales staff of their own station.
    if not target or target.get("role") != "sales_staff" or target.get("stationId") != station_id:
        raise AppError(404, "staff_not_found", "Staff member not found.")
    ref.update({"status": new, "statusChangedAt": SERVER_TIMESTAMP, "statusChangedBy": user.uid})
    auth.update_user(uid, disabled=(new == "suspended"))
    if new == "suspended":
        auth.revoke_refresh_tokens(uid)
    write_audit(
        actor_uid=user.uid, actor_role=user.role, action=f"staff.{new}", target_type="user", target_id=uid,
        before={"status": target.get("status")}, after={"status": new}, ip=client_ip(request),
    )
    return {"uid": uid, "status": new}


@router.post("/{station_id}/staff/{uid}/suspend")
def suspend_staff(station_id: str, uid: str, request: Request, user: CurrentUser = Depends(station_admin_only)):
    return _set_staff_status(station_id, uid, "suspended", request, user)


@router.post("/{station_id}/staff/{uid}/reactivate")
def reactivate_staff(station_id: str, uid: str, request: Request, user: CurrentUser = Depends(station_admin_only)):
    return _set_staff_status(station_id, uid, "active", request, user)
