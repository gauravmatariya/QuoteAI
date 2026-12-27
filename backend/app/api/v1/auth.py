"""Authentication, email verification, session rotation, password reset, and /me routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, EmailStr

from backend.app.api.v1.deps import AuthCtxDep, DbDep, SettingsDep
from backend.app.core.config import get_settings
from backend.app.core.errors import QuoteAIError
from backend.app.core.security import (
    clear_auth_cookies,
    get_auth_context,
    set_auth_cookies,
)
from backend.app.models.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    VerifyEmailRequest,
)
from backend.app.services.auth.service import (
    forgot_password,
    get_me_payload,
    list_dev_outbox,
    login_user,
    logout_session,
    refresh_session,
    register_user,
    resend_verification_email,
    reset_password,
    verify_email_token,
)

router = APIRouter(tags=["auth"])


class ResendVerificationBody(BaseModel):
    email: EmailStr


class RefreshBody(BaseModel):
    refresh_token: str | None = None


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "local"


@router.post("/auth/register", status_code=201)
async def register(
    payload: RegisterRequest,
    request: Request,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    return await register_user(
        db,
        email=str(payload.email),
        password=payload.password,
        full_name=payload.full_name,
        client_ip=_client_ip(request),
        settings=settings,
    )


@router.post("/auth/verify-email")
async def verify_email(
    payload: VerifyEmailRequest,
    db: DbDep,
) -> dict[str, Any]:
    return await verify_email_token(db, token=payload.token)


@router.post("/auth/resend-verification")
async def resend_verification(
    payload: ResendVerificationBody,
    request: Request,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    return await resend_verification_email(
        db,
        email=str(payload.email),
        client_ip=_client_ip(request),
        settings=settings,
    )


@router.post("/auth/login")
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    res = await login_user(
        db,
        email=str(payload.email),
        password=payload.password,
        user_agent=request.headers.get("User-Agent", ""),
        client_ip=_client_ip(request),
        settings=settings,
    )
    tokens = res["tokens"]
    set_auth_cookies(
        response,
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        csrf_token=tokens["csrf_token"],
        settings=settings,
    )
    u = res["user_doc"]
    return {
        "user": {
            "id": str(u["_id"]),
            "email": str(u["email"]),
            "full_name": str(u.get("full_name", "")),
            "email_verified": bool(u.get("email_verified", False)),
        },
        "org_id": res["org_id"],
        "roles": [r.value for r in res["roles"]],
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "csrf_token": tokens["csrf_token"],
    }


@router.post("/auth/refresh")
async def refresh(
    request: Request,
    response: Response,
    db: DbDep,
    settings: SettingsDep,
    payload: RefreshBody | None = None,
) -> dict[str, Any]:
    cookie_refresh = request.cookies.get("quoteai_refresh")
    raw_refresh = (payload.refresh_token if payload and payload.refresh_token else cookie_refresh) or ""
    res = await refresh_session(
        db,
        refresh_token=raw_refresh,
        requested_org_id=request.headers.get("X-Workspace-Id"),
        user_agent=request.headers.get("User-Agent", ""),
        settings=settings,
    )
    tokens = res["tokens"]
    set_auth_cookies(
        response,
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        csrf_token=tokens["csrf_token"],
        settings=settings,
    )
    return {
        "org_id": res["org_id"],
        "roles": [r.value for r in res["roles"]],
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "csrf_token": tokens["csrf_token"],
    }


@router.post("/auth/logout")
async def logout(
    request: Request,
    response: Response,
    db: DbDep,
) -> dict[str, bool]:
    session_id: str | None = None
    try:
        ctx = await get_auth_context(request, db=db, settings=get_settings())
        session_id = ctx.session_id
    except QuoteAIError:
        session_id = None
    await logout_session(
        db,
        session_id=session_id,
        refresh_token=request.cookies.get("quoteai_refresh"),
    )
    clear_auth_cookies(response)
    return {"logged_out": True}


@router.post("/auth/forgot-password")
async def forgot(
    payload: ForgotPasswordRequest,
    request: Request,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    return await forgot_password(
        db,
        email=str(payload.email),
        client_ip=_client_ip(request),
        settings=settings,
    )


@router.post("/auth/reset-password")
async def reset(
    payload: ResetPasswordRequest,
    db: DbDep,
) -> dict[str, Any]:
    return await reset_password(db, token=payload.token, new_password=payload.new_password)


@router.get("/me")
async def get_me(
    ctx: AuthCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    return await get_me_payload(db, ctx=ctx)


@router.get("/dev/outbox")
async def dev_outbox(
    db: DbDep,
    settings: SettingsDep,
    to_email: Annotated[str | None, Query()] = None,
    email: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    """Non-production verification/reset email inspection endpoint."""
    items = await list_dev_outbox(db, to_email=to_email or email, settings=settings)
    return {"messages": items}
