"""Workspace onboarding, settings, branding preview PDF, and member/invite RBAC routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, File, Request, Response, UploadFile
from pydantic import BaseModel, Field

from backend.app.api.v1.deps import (
    AuthCtxDep,
    DbDep,
    OwnerCtxDep,
    SettingsDep,
    WorkspaceCtxDep,
)
from backend.app.core.errors import QuoteAIError
from backend.app.core.security import set_auth_cookies
from backend.app.core.storage import PrivateStorage
from backend.app.models.schemas import (
    MemberInviteRequest,
    MemberUpdateRequest,
    Role,
    WorkspaceCreate,
    WorkspaceUpdate,
)
from backend.app.services.auth.service import (
    accept_invitation,
    create_workspace,
    invite_member,
    list_members,
    list_workspaces,
    remove_member,
    update_member,
    update_workspace,
    upload_workspace_logo,
)
from backend.app.services.pdf.generator import generate_quote_pdf
from backend.app.services.pricing.calculator import calculate_quote_pricing

router = APIRouter(tags=["workspaces"])


class AcceptInviteBody(BaseModel):
    token: str = Field(min_length=16)


@router.post("/workspaces", status_code=201)
async def create_ws(
    payload: WorkspaceCreate,
    request: Request,
    response: Response,
    ctx: AuthCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    res = await create_workspace(
        db,
        ctx=ctx,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
        settings=settings,
    )
    refresh_cookie = request.cookies.get("quoteai_refresh") or ""
    if refresh_cookie:
        set_auth_cookies(
            response,
            access_token=res["access_token"],
            refresh_token=refresh_cookie,
            csrf_token=res["csrf_token"],
            settings=settings,
        )
    return res


@router.get("/workspaces")
async def list_ws(ctx: AuthCtxDep, db: DbDep) -> dict[str, Any]:
    items = await list_workspaces(db, ctx=ctx)
    return {"workspaces": items}


@router.get("/workspaces/current")
async def get_current_ws(ctx: WorkspaceCtxDep, db: DbDep) -> dict[str, Any]:
    items = await list_workspaces(db, ctx=ctx)
    current = next((w for w in items if w["_id"] == ctx.org_id), None)
    if not current:
        raise QuoteAIError(404, "WORKSPACE_NOT_FOUND", "Workspace not found.")
    return {"workspace": current}


@router.patch("/workspaces/current")
async def patch_current_ws(
    payload: WorkspaceUpdate,
    request: Request,
    ctx: OwnerCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    ws = await update_workspace(
        db,
        ctx=ctx,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"workspace": ws}


@router.post("/workspaces/current/logo")
async def upload_logo(
    request: Request,
    file: Annotated[UploadFile, File(...)],
    ctx: OwnerCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    data = await file.read()
    ws = await upload_workspace_logo(
        db,
        ctx=ctx,
        filename=file.filename or "logo.png",
        data=data,
        request_id=getattr(request.state, "request_id", None),
        settings=settings,
    )
    return {"workspace": ws}


@router.get("/workspaces/current/preview-pdf")
async def preview_workspace_pdf(
    ctx: WorkspaceCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> Response:
    if not ctx.has_any_role(Role.OWNER, Role.SALES_REP, Role.APPROVER) and not ctx.can_download_exports:
        raise QuoteAIError(403, "FORBIDDEN", "Not permitted to preview quotation PDFs.")

    org = await db.organizations.find_one({"_id": ctx.org_id})
    if not org:
        raise QuoteAIError(404, "WORKSPACE_NOT_FOUND", "Workspace not found.")

    logo_bytes: bytes | None = None
    if org.get("logo_blob_key"):
        try:
            logo_bytes = await PrivateStorage(settings).get_bytes(str(org["logo_blob_key"]))
        except (QuoteAIError, OSError):
            logo_bytes = None

    ccy = str(org.get("default_currency") or "INR")
    tax_cfg = list(
        org.get("tax_config")
        or [{"name": "CGST", "rate_pct": "9.00"}, {"name": "SGST", "rate_pct": "9.00"}]
    )
    sample_prod = {
        "_id": "preview_1",
        "sku": "PREVIEW-M10X40-304",
        "name": "Hex Bolt M10 × 40 mm DIN 933 SS 304 (±0.2 mm)",
        "selling_unit": "pcs",
        "moq": "50",
        "pack_multiple": "50",
        "standard_price": "16.50",
        "currency": ccy,
        "active": True,
    }
    priced = calculate_quote_pricing(
        line_inputs=[
            {
                "line_no": 1,
                "product_id": "preview_1",
                "sku": "PREVIEW-M10X40-304",
                "description": "Hex Bolt M10 × 40 mm DIN 933 SS 304 (Ø10 mm)",
                "requested_qty": "100",
                "quoted_qty": "100",
                "selling_unit": "pcs",
            }
        ],
        products_by_id={"preview_1": sample_prod},
        products_by_sku={"PREVIEW-M10X40-304": sample_prod},
        customer=None,
        price_books=[],
        stock_by_product_id={},
        quote_currency=ccy,
        tax_components=tax_cfg,
        charges=[],
    )
    now = datetime.now(UTC)
    pdf_bytes = generate_quote_pdf(
        workspace=org,
        customer={
            "name": "Sample Industrial Buyer Pvt Ltd",
            "bill_to": "Plot 12, Industrial Estate",
            "ship_to": "Receiving Gate 1",
            "payment_terms": "Net 30 days",
            "delivery_terms": "Ex-Works",
        },
        quote={
            "_id": "qte_preview",
            "quote_number": f"{org.get('quote_prefix', 'QAI')}-0001",
            "is_sample": bool(org.get("is_sample")),
            "created_at": now,
        },
        revision={
            "version": 1,
            "status": "draft",
            "currency": ccy,
            "valid_until": now + timedelta(days=int(org.get("validity_days", 30))),
            "lines": priced["lines"],
            "charges": priced["charges"],
            "totals": priced["totals"],
            "customer_terms": org.get("standard_terms") or [],
        },
        logo_bytes=logo_bytes,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'inline; filename="workspace-preview.pdf"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/members")
async def get_members(ctx: OwnerCtxDep, db: DbDep) -> dict[str, Any]:
    return await list_members(db, ctx=ctx)


@router.post("/members/invite", status_code=201)
async def create_invite(
    payload: MemberInviteRequest,
    request: Request,
    ctx: OwnerCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    return await invite_member(
        db,
        ctx=ctx,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
        settings=settings,
    )


@router.post("/members/accept-invite")
async def accept_invite(
    payload: AcceptInviteBody,
    request: Request,
    response: Response,
    ctx: AuthCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    res = await accept_invitation(
        db,
        ctx=ctx,
        token=payload.token,
        request_id=getattr(request.state, "request_id", None),
        settings=settings,
    )
    refresh_cookie = request.cookies.get("quoteai_refresh") or ""
    if refresh_cookie:
        set_auth_cookies(
            response,
            access_token=res["access_token"],
            refresh_token=refresh_cookie,
            csrf_token=res["csrf_token"],
            settings=settings,
        )
    return res


@router.patch("/members/{member_id}")
async def patch_member(
    member_id: str,
    payload: MemberUpdateRequest,
    request: Request,
    ctx: OwnerCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    return await update_member(
        db,
        ctx=ctx,
        member_id=member_id,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
    )


@router.delete("/members/{member_id}")
async def delete_member(
    member_id: str,
    request: Request,
    ctx: OwnerCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    return await remove_member(
        db,
        ctx=ctx,
        member_id=member_id,
        request_id=getattr(request.state, "request_id", None),
    )
