"""ERPNext read-only integration routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from backend.app.api.v1.deps import (
    CatalogCtxDep,
    DbDep,
    OwnerCtxDep,
    SettingsDep,
    WorkspaceCtxDep,
)
from backend.app.services.connectors.erpnext import (
    connect_erpnext,
    disconnect_erpnext,
    get_integrations_status,
    sync_erpnext,
    test_erpnext_connection,
)

router = APIRouter(tags=["integrations"])


class ERPNextConnectBody(BaseModel):
    base_url: str = Field(min_length=8)
    api_key: str = Field(min_length=4)
    api_secret: str = Field(min_length=4)


class ERPNextModeBody(BaseModel):
    use_contract_fixture: bool = False


@router.get("/integrations")
async def list_integrations(
    ctx: WorkspaceCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    items = await get_integrations_status(db, org_id=ctx.org_id, settings=settings)
    return {"integrations": items}


@router.post("/integrations/erpnext/connect")
async def erpnext_connect(
    payload: ERPNextConnectBody,
    request: Request,
    ctx: OwnerCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    return await connect_erpnext(
        db,
        ctx=ctx,
        base_url=payload.base_url,
        api_key=payload.api_key,
        api_secret=payload.api_secret,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post("/integrations/erpnext/test")
async def erpnext_test(
    ctx: CatalogCtxDep,
    db: DbDep,
    settings: SettingsDep,
    payload: ERPNextModeBody | None = None,
) -> dict[str, Any]:
    return await test_erpnext_connection(
        db,
        ctx=ctx,
        use_contract_fixture=bool(payload and payload.use_contract_fixture),
        settings=settings,
    )


@router.post("/integrations/erpnext/sync")
async def erpnext_sync(
    request: Request,
    ctx: CatalogCtxDep,
    db: DbDep,
    settings: SettingsDep,
    payload: ERPNextModeBody | None = None,
) -> dict[str, Any]:
    return await sync_erpnext(
        db,
        ctx=ctx,
        use_contract_fixture=bool(payload and payload.use_contract_fixture),
        request_id=getattr(request.state, "request_id", None),
        settings=settings,
    )


@router.delete("/integrations/erpnext")
async def erpnext_disconnect(
    request: Request,
    ctx: OwnerCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    return await disconnect_erpnext(
        db,
        ctx=ctx,
        request_id=getattr(request.state, "request_id", None),
    )
