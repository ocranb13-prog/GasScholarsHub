from fastapi import APIRouter, Request
from google.cloud.firestore_v1.base_query import FieldFilter

from app.core.errors import AppError
from app.core.firebase import db
from app.core.http import client_ip
from app.services import paystack
from app.services.ratelimit import allow

router = APIRouter(prefix="/public", tags=["public"])


@router.get("/banks")
def banks(request: Request):
    if not allow(f"banks:{client_ip(request)}", 60, 3600):
        raise AppError(429, "too_many_requests", "Too many requests. Please try again later.")
    return {"banks": paystack.list_banks()}


@router.get("/zones")
def zones():
    q = db().collection("zones").where(filter=FieldFilter("active", "==", True))
    items = [{"id": d.id, **d.to_dict()} for d in q.stream()]
    for z in items:
        z.pop("createdAt", None)
        z.pop("updatedAt", None)
    return {"zones": sorted(items, key=lambda z: (z.get("region", ""), z.get("name", "")))}
