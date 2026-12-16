import hashlib
from datetime import datetime, timedelta, timezone

from firebase_admin import firestore

from app.core.firebase import db


@firestore.transactional
def _consume(txn, ref, limit: int, window_seconds: int, now: datetime) -> bool:
    snap = ref.get(transaction=txn)
    data = snap.to_dict() if snap.exists else {}
    start = data.get("windowStart")
    count = data.get("count", 0)

    if start is None or (now - start).total_seconds() > window_seconds:
        start, count = now, 0
    if count >= limit:
        return False

    txn.set(
        ref,
        {
            "windowStart": start,
            "count": count + 1,
            # Enable a Firestore TTL policy on rateLimits.expireAt to auto-clean old docs.
            "expireAt": start + timedelta(seconds=window_seconds * 2),
        },
    )
    return True


def allow(key: str, limit: int, window_seconds: int) -> bool:
    """Atomic fixed-window limiter. Returns False when the caller is over the limit."""
    doc_id = hashlib.sha256(key.encode()).hexdigest()
    ref = db().collection("rateLimits").document(doc_id)
    now = datetime.now(timezone.utc)
    return _consume(db().transaction(), ref, limit, window_seconds, now)
