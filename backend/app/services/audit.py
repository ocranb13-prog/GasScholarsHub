import logging

from app.core.firebase import SERVER_TIMESTAMP, db

log = logging.getLogger("gsh.audit")


def write_audit(
    *,
    actor_uid: str | None,
    actor_role: str | None,
    action: str,
    target_type: str,
    target_id: str,
    before: dict | None = None,
    after: dict | None = None,
    ip: str | None = None,
) -> None:
    """Append-only audit record. Never raises: a failed audit write is logged loudly
    but must not hide the outcome of an action that already succeeded."""
    try:
        db().collection("auditLogs").add(
            {
                "actorUid": actor_uid,
                "actorRole": actor_role,
                "action": action,
                "targetType": target_type,
                "targetId": target_id,
                "before": before,
                "after": after,
                "ip": ip,
                "at": SERVER_TIMESTAMP,
            }
        )
    except Exception:
        log.exception("AUDIT WRITE FAILED action=%s target=%s/%s", action, target_type, target_id)
