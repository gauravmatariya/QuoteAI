"""Quotation CRUD, revision state machine, approval workflow, PDF and XLSX download routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Header, Request, Response
from pydantic import BaseModel
from pymongo.asynchronous.database import AsyncDatabase

from backend.app.api.v1.deps import (
    DbDep,
    IssueCtxDep,
    OwnerApproverCtxDep,
    SalesCtxDep,
    SettingsDep,
    WorkspaceCtxDep,
)
from backend.app.core.errors import QuoteAIError
from backend.app.core.security import AuthContext
from backend.app.core.storage import PrivateStorage, sha256_bytes
from backend.app.models.schemas import QuoteCreateRequest, QuoteRevisionUpdateRequest, Role
from backend.app.services.exports.xlsx_export import generate_quote_xlsx
from backend.app.services.pdf.generator import generate_quote_pdf
from backend.app.services.quotes.workflow import (
    accept_quote_revision,
    approve_quote_revision,
    create_quote,
    create_quote_revision,
    decline_quote_revision,
    get_quote_detail,
    issue_quote_revision,
    list_quotes,
    request_changes_quote_revision,
    submit_quote_revision,
    update_quote_revision,
)

router = APIRouter(tags=["quotes"])


class VersionLockBody(BaseModel):
    lock_version: int | None = None


class ApprovalCommentBody(BaseModel):
    comment: str | None = None
    lock_version: int | None = None


class RequestChangesBody(BaseModel):
    comment: str
    lock_version: int | None = None


class OutcomeBody(BaseModel):
    note: str | None = None


def _ensure_export_allowed(ctx: AuthContext) -> None:
    if ctx.has_any_role(Role.OWNER, Role.SALES_REP, Role.APPROVER):
        return
    if ctx.has_any_role(Role.VIEWER) and ctx.can_download_exports:
        return
    raise QuoteAIError(
        403,
        "EXPORT_DOWNLOAD_FORBIDDEN",
        "You do not have permission to download or preview customer quotation exports.",
    )


async def _load_quote_artifacts_context(
    db: AsyncDatabase[dict[str, Any]],
    *,
    org_id: str,
    quote_id: str,
    version: int,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any] | None]:
    org = await db.organizations.find_one({"_id": org_id})
    if not org:
        raise QuoteAIError(404, "WORKSPACE_NOT_FOUND", "Workspace not found.")
    quote = await db.quotes.find_one({"_id": quote_id, "org_id": org_id})
    if not quote:
        raise QuoteAIError(404, "QUOTE_NOT_FOUND", "Quote not found.")
    rev = await db.quote_revisions.find_one(
        {"quote_id": quote_id, "org_id": org_id, "version": version}
    )
    if not rev:
        raise QuoteAIError(404, "REVISION_NOT_FOUND", f"Quote revision v{version} not found.")
    customer = (
        await db.customers.find_one({"_id": quote["customer_id"], "org_id": org_id})
        if quote.get("customer_id")
        else None
    )
    return org, quote, rev, customer


@router.get("/quotes")
async def get_quotes(ctx: WorkspaceCtxDep, db: DbDep) -> dict[str, Any]:
    items = await list_quotes(db, ctx=ctx)
    return {"quotes": items}


@router.post("/quotes", status_code=201)
async def create_new_quote(
    payload: QuoteCreateRequest,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    quote = await create_quote(
        db,
        ctx=ctx,
        req=payload,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"quote": quote}


@router.get("/quotes/{quote_id}")
async def get_quote(quote_id: str, ctx: WorkspaceCtxDep, db: DbDep) -> dict[str, Any]:
    quote = await get_quote_detail(db, ctx=ctx, quote_id=quote_id)
    return {"quote": quote}


@router.post("/quotes/{quote_id}/revisions", status_code=201)
async def create_new_quote_revision(
    quote_id: str,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    quote = await create_quote_revision(
        db,
        ctx=ctx,
        quote_id=quote_id,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"quote": quote}


@router.patch("/quotes/{quote_id}/revisions/{version}")
async def patch_quote_revision(
    quote_id: str,
    version: int,
    payload: QuoteRevisionUpdateRequest,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    quote = await update_quote_revision(
        db,
        ctx=ctx,
        quote_id=quote_id,
        version=version,
        req=payload,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"quote": quote}


@router.post("/quotes/{quote_id}/revisions/{version}/submit")
async def submit_revision(
    quote_id: str,
    version: int,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
    payload: VersionLockBody | None = None,
) -> dict[str, Any]:
    quote = await submit_quote_revision(
        db,
        ctx=ctx,
        quote_id=quote_id,
        version=version,
        lock_version=payload.lock_version if payload else None,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"quote": quote}


@router.post("/quotes/{quote_id}/revisions/{version}/approve")
async def approve_revision(
    quote_id: str,
    version: int,
    request: Request,
    ctx: OwnerApproverCtxDep,
    db: DbDep,
    payload: ApprovalCommentBody | None = None,
) -> dict[str, Any]:
    quote = await approve_quote_revision(
        db,
        ctx=ctx,
        quote_id=quote_id,
        version=version,
        comment=payload.comment if payload else None,
        lock_version=payload.lock_version if payload else None,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"quote": quote}


@router.post("/quotes/{quote_id}/revisions/{version}/request-changes")
async def request_changes_revision(
    quote_id: str,
    version: int,
    payload: RequestChangesBody,
    request: Request,
    ctx: OwnerApproverCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    quote = await request_changes_quote_revision(
        db,
        ctx=ctx,
        quote_id=quote_id,
        version=version,
        comment=payload.comment,
        lock_version=payload.lock_version,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"quote": quote}


@router.post("/quotes/{quote_id}/revisions/{version}/issue")
async def issue_revision(
    quote_id: str,
    version: int,
    request: Request,
    ctx: IssueCtxDep,
    db: DbDep,
    settings: SettingsDep,
    payload: VersionLockBody | None = None,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    quote = await issue_quote_revision(
        db,
        ctx=ctx,
        quote_id=quote_id,
        version=version,
        lock_version=payload.lock_version if payload else None,
        idempotency_key=idempotency_key,
        request_id=getattr(request.state, "request_id", None),
        settings=settings,
    )
    return {"quote": quote}


@router.post("/quotes/{quote_id}/revisions/{version}/accept")
async def accept_revision(
    quote_id: str,
    version: int,
    request: Request,
    ctx: IssueCtxDep,
    db: DbDep,
    payload: OutcomeBody | None = None,
) -> dict[str, Any]:
    quote = await accept_quote_revision(
        db,
        ctx=ctx,
        quote_id=quote_id,
        version=version,
        note=payload.note if payload else None,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"quote": quote}


@router.post("/quotes/{quote_id}/revisions/{version}/decline")
async def decline_revision(
    quote_id: str,
    version: int,
    request: Request,
    ctx: IssueCtxDep,
    db: DbDep,
    payload: OutcomeBody | None = None,
) -> dict[str, Any]:
    quote = await decline_quote_revision(
        db,
        ctx=ctx,
        quote_id=quote_id,
        version=version,
        note=payload.note if payload else None,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"quote": quote}


@router.get("/quotes/{quote_id}/revisions/{version}/preview-pdf")
async def preview_quote_pdf(
    quote_id: str,
    version: int,
    ctx: WorkspaceCtxDep,
    db: DbDep,
    settings: SettingsDep,
    customer_view: bool = False,
) -> Response:
    assert ctx.org_id is not None
    _ensure_export_allowed(ctx)
    org, quote, rev, customer = await _load_quote_artifacts_context(
        db, org_id=ctx.org_id, quote_id=quote_id, version=version
    )
    storage = PrivateStorage(settings)
    if rev.get("pdf_blob_key") and rev.get("status") in ("issued", "accepted", "superseded"):
        pdf_bytes = await storage.get_bytes(str(rev["pdf_blob_key"]))
    else:
        logo_bytes: bytes | None = None
        if org.get("logo_blob_key"):
            try:
                logo_bytes = await storage.get_bytes(str(org["logo_blob_key"]))
            except (QuoteAIError, OSError):
                logo_bytes = None
        rev_for_preview = {**rev, "_customer_view": customer_view} if customer_view else rev
        pdf_bytes = generate_quote_pdf(
            workspace=org,
            customer=customer,
            quote=quote,
            revision=rev_for_preview,
            logo_bytes=logo_bytes,
        )

    qno = quote.get("quote_number") or f"DRAFT-{quote_id[-6:]}"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{qno}-v{version}.pdf"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/quotes/{quote_id}/revisions/{version}/download-pdf")
async def download_quote_pdf(
    quote_id: str,
    version: int,
    ctx: WorkspaceCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> Response:
    assert ctx.org_id is not None
    _ensure_export_allowed(ctx)
    org, quote, rev, customer = await _load_quote_artifacts_context(
        db, org_id=ctx.org_id, quote_id=quote_id, version=version
    )
    storage = PrivateStorage(settings)
    if rev.get("pdf_blob_key"):
        pdf_bytes = await storage.get_bytes(str(rev["pdf_blob_key"]))
        expected_sha = rev.get("pdf_sha256")
        if expected_sha and sha256_bytes(pdf_bytes) != expected_sha:
            raise QuoteAIError(500, "ARTIFACT_INTEGRITY_ERROR", "Stored PDF checksum mismatch.")
    else:
        logo_bytes: bytes | None = None
        if org.get("logo_blob_key"):
            try:
                logo_bytes = await storage.get_bytes(str(org["logo_blob_key"]))
            except (QuoteAIError, OSError):
                logo_bytes = None
        pdf_bytes = generate_quote_pdf(
            workspace=org, customer=customer, quote=quote, revision=rev, logo_bytes=logo_bytes
        )

    qno = quote.get("quote_number") or f"DRAFT-{quote_id[-6:]}"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{qno}-v{version}.pdf"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/quotes/{quote_id}/revisions/{version}/download-xlsx")
async def download_quote_xlsx(
    quote_id: str,
    version: int,
    ctx: WorkspaceCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> Response:
    assert ctx.org_id is not None
    _ensure_export_allowed(ctx)
    org, quote, rev, customer = await _load_quote_artifacts_context(
        db, org_id=ctx.org_id, quote_id=quote_id, version=version
    )
    storage = PrivateStorage(settings)
    if rev.get("xlsx_blob_key"):
        xlsx_bytes = await storage.get_bytes(str(rev["xlsx_blob_key"]))
    else:
        xlsx_bytes = generate_quote_xlsx(
            workspace=org, customer=customer, quote=quote, revision=rev
        )

    qno = quote.get("quote_number") or f"DRAFT-{quote_id[-6:]}"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{qno}-v{version}.xlsx"',
            "X-Content-Type-Options": "nosniff",
        },
    )
