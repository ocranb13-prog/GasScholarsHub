from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field, model_validator
from app.core.schemas import StrictModel

from app.core.errors import AppError
from app.core.firebase import SERVER_TIMESTAMP, db
from app.core.http import client_ip, serialize
from app.deps.auth import CurrentUser
from app.deps.roles import require_permission, require_role
from app.services.audit import write_audit
from app.services.platform import DEFAULTS, get_platform_settings

super_admin = require_role("super_admin")
catalogue_manage = require_permission("catalogue.manage")
# Only Super Admin or Admin can reach these routes; products and zones then need the catalogue.manage permission,
# and commission settings stay Super Admin only.
router = APIRouter(prefix="/admin", tags=["admin-catalogue"], dependencies=[Depends(require_role("super_admin", "admin"))])


# ---------------- products ----------------

class ProductBody(StrictModel):
    name: str = Field(min_length=2, max_length=80)
    brand: str = Field(min_length=1, max_length=60)
    cylinderKg: float = Field(gt=0, le=100)
    type: Literal["refill", "exchange", "new"]
    depositPesewas: int = Field(default=0, ge=0, le=500_000)  # only meaningful for type "new"
    active: bool = True

    @model_validator(mode="after")
    def deposit_only_for_new(self):
        if self.type != "new" and self.depositPesewas:
            raise ValueError("A deposit can only be set on 'new' cylinders.")
        return self


class ProductPatch(StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    brand: str | None = Field(default=None, min_length=1, max_length=60)
    depositPesewas: int | None = Field(default=None, ge=0, le=500_000)
    active: bool | None = None


@router.get("/products")
def list_products(_: CurrentUser = Depends(catalogue_manage)):
    items = [{"id": d.id, **serialize(d.to_dict())} for d in db().collection("products").stream()]
    return {"products": sorted(items, key=lambda p: (p["cylinderKg"], p["type"], p["brand"]))}


@router.post("/products", status_code=201)
def create_product(body: ProductBody, request: Request, actor: CurrentUser = Depends(catalogue_manage)):
    data = body.model_dump()
    # An exchange always requires the customer to hand over an empty cylinder.
    data["requiresEmptyReturn"] = body.type == "exchange"
    data["createdAt"] = SERVER_TIMESTAMP
    ref = db().collection("products").document()
    ref.set(data)
    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="product.created",
        target_type="product", target_id=ref.id, after=body.model_dump(), ip=client_ip(request),
    )
    return {"id": ref.id}


@router.patch("/products/{product_id}")
def update_product(product_id: str, body: ProductPatch, request: Request, actor: CurrentUser = Depends(catalogue_manage)):
    ref = db().collection("products").document(product_id)
    snap = ref.get()
    if not snap.exists:
        raise AppError(404, "product_not_found", "Product not found.")
    before = snap.to_dict()
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise AppError(422, "nothing_to_update", "No changes supplied.")
    if "depositPesewas" in changes and changes["depositPesewas"] and before.get("type") != "new":
        raise AppError(422, "invalid_deposit", "A deposit can only be set on 'new' cylinders.")
    ref.update({**changes, "updatedAt": SERVER_TIMESTAMP})
    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="product.updated", target_type="product",
        target_id=product_id, before={k: before.get(k) for k in changes}, after=changes, ip=client_ip(request),
    )
    return {"id": product_id, **changes}


# ---------------- delivery zones ----------------

class ZoneBody(StrictModel):
    name: str = Field(min_length=2, max_length=80)
    region: str = Field(min_length=2, max_length=60)
    districts: list[str] = Field(min_length=1, max_length=50)
    active: bool = True


class ZonePatch(StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    districts: list[str] | None = Field(default=None, min_length=1, max_length=50)
    active: bool | None = None


@router.get("/zones")
def list_zones(_: CurrentUser = Depends(catalogue_manage)):
    items = [{"id": d.id, **serialize(d.to_dict())} for d in db().collection("zones").stream()]
    return {"zones": sorted(items, key=lambda z: (z.get("region", ""), z.get("name", "")))}


@router.post("/zones", status_code=201)
def create_zone(body: ZoneBody, request: Request, actor: CurrentUser = Depends(catalogue_manage)):
    ref = db().collection("zones").document()
    ref.set({**body.model_dump(), "createdAt": SERVER_TIMESTAMP})
    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="zone.created", target_type="zone",
        target_id=ref.id, after=body.model_dump(), ip=client_ip(request),
    )
    return {"id": ref.id}


@router.patch("/zones/{zone_id}")
def update_zone(zone_id: str, body: ZonePatch, request: Request, actor: CurrentUser = Depends(catalogue_manage)):
    ref = db().collection("zones").document(zone_id)
    snap = ref.get()
    if not snap.exists:
        raise AppError(404, "zone_not_found", "Zone not found.")
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise AppError(422, "nothing_to_update", "No changes supplied.")
    before = snap.to_dict()
    ref.update({**changes, "updatedAt": SERVER_TIMESTAMP})
    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="zone.updated", target_type="zone",
        target_id=zone_id, before={k: before.get(k) for k in changes}, after=changes, ip=client_ip(request),
    )
    return {"id": zone_id, **changes}


# ---------------- platform settings (commission) ----------------

class PlatformSettingsBody(StrictModel):
    commissionPercentBps: int = Field(ge=0, le=3000)    # 0 to 30.00%
    commissionFlatPesewas: int = Field(ge=0, le=10_000)  # 0 to GHS 100 per cylinder


@router.get("/settings/platform")
def read_settings(_: CurrentUser = Depends(super_admin)):
    return get_platform_settings()


@router.put("/settings/platform")
def update_settings(body: PlatformSettingsBody, request: Request, actor: CurrentUser = Depends(super_admin)):
    before = get_platform_settings()
    after = body.model_dump()
    db().collection("settings").document("platform").set(
        {**after, "updatedAt": SERVER_TIMESTAMP, "updatedBy": actor.uid}, merge=True
    )
    write_audit(
        actor_uid=actor.uid, actor_role=actor.role, action="settings.commission_updated",
        target_type="settings", target_id="platform", before={k: before[k] for k in DEFAULTS}, after=after,
        ip=client_ip(request),
    )
    return after
