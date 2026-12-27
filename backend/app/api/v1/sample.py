"""Isolated public guest sample workspace bootstrap and reset routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from pymongo.asynchronous.database import AsyncDatabase

from backend.app.api.v1.deps import DbDep, SettingsDep
from backend.app.core.config import Settings
from backend.app.core.errors import QuoteAIError
from backend.app.core.security import AuthContext, get_auth_context, set_auth_cookies
from backend.app.services.auth.service import bootstrap_sample_session, reset_sample_session

router = APIRouter(tags=["sample"])


async def _optional_sample_ctx(
    request: Request,
    db: AsyncDatabase[dict[str, Any]],
    settings: Settings,
) -> AuthContext | None:
    try:
        ctx = await get_auth_context(request, db=db, settings=settings)
        return ctx if ctx.is_sample else None
    except QuoteAIError:
        return None


@router.get("/sample/bootstrap")
async def sample_bootstrap(
    request: Request,
    response: Response,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    ctx = await _optional_sample_ctx(request, db, settings)
    res = await bootstrap_sample_session(
        db,
        existing_sample_org_id=ctx.org_id if ctx and ctx.is_sample else None,
        settings=settings,
    )
    set_auth_cookies(
        response,
        access_token=res["access_token"],
        refresh_token=res["refresh_token"],
        csrf_token=res["csrf_token"],
        settings=settings,
    )
    return res


@router.post("/sample/reset")
async def sample_reset(
    request: Request,
    response: Response,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    ctx = await _optional_sample_ctx(request, db, settings)
    res = await reset_sample_session(db, ctx=ctx, settings=settings)
    set_auth_cookies(
        response,
        access_token=res["access_token"],
        refresh_token=res["refresh_token"],
        csrf_token=res["csrf_token"],
        settings=settings,
    )
    return res
