"""Append-only audit trail writer with sensitive-field scrubbing."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

_REDACTED_KEYS = {"password", "password_hash", "token", "secret", "api_key", "api_secret"}


def _sanitize(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: ("[REDACTED]" if str(k).lower() in _REDACTED_KEYS else _sanitize(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_sanitize(item) for item in obj]
    return obj


async def record_audit_event(
    db: AsyncDatabase[dict[str, Any]],
    *,
    org_id: str,
    actor_id: str,
    actor_email: str,
    action: str,
    record_type: str,
    record_id: str,
    version: int | str | None = None,
    details: dict[str, Any] | None = None,
    request_id: str | None = None,
    session: AsyncClientSession | None = None,
) -> str:
    """Append an immutable audit log entry for the tenant."""
    event_id = f"aud_{uuid.uuid4().hex[:16]}"
    doc = {
        "_id": event_id,
        "org_id": org_id,
        "actor_id": actor_id,
        "actor_email": actor_email,
        "action": action,
        "record_type": record_type,
        "record_id": record_id,
        "version": version,
        "details": _sanitize(details or {}),
        "request_id": request_id,
        "created_at": datetime.now(UTC),
    }
    await db.audit_events.insert_one(doc, session=session)
    return event_id
