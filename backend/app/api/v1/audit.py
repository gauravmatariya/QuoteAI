"""Append-only tenant audit log query route (owner & approver only)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query
from pymongo import DESCENDING

from backend.app.api.v1.deps import DbDep, OwnerApproverCtxDep

router = APIRouter(tags=["audit"])


@router.get("/audit")
async def list_audit_events(
    ctx: OwnerApproverCtxDep,
    db: DbDep,
    record_type: Annotated[str | None, Query()] = None,
    record_id: Annotated[str | None, Query()] = None,
    action: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    skip: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    query: dict[str, Any] = {"org_id": ctx.org_id}
    if record_type:
        query["record_type"] = record_type
    if record_id:
        query["record_id"] = record_id
    if action:
        query["action"] = action
    events = (
        await db.audit_events.find(query)
        .sort("created_at", DESCENDING)
        .skip(skip)
        .limit(limit)
        .to_list(length=limit)
    )
    return {"events": events}
