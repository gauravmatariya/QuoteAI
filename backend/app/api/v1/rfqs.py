"""RFQ intake, document download, line review/split-merge/confirm, clarifications, and jobs routes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request, Response, UploadFile
from pydantic import BaseModel, Field

from backend.app.api.v1.deps import (
    DbDep,
    JobControlCtxDep,
    SalesCtxDep,
    SettingsDep,
    WorkspaceCtxDep,
)
from backend.app.core.errors import QuoteAIError
from backend.app.core.storage import PrivateStorage
from backend.app.models.schemas import (
    RfqLineConfirmRequest,
    RfqLineCorrectionRequest,
    RfqLineExcludeRequest,
    Role,
)
from backend.app.services.quotes.workflow import (
    add_rfq_document,
    bulk_confirm_rfq_lines,
    confirm_rfq_line,
    create_rfq,
    draft_clarification,
    exclude_rfq_line,
    get_rfq_detail,
    list_rfqs,
    record_clarification_reply,
    rematch_rfq,
    split_merge_rfq_lines,
    update_rfq_line,
)

router = APIRouter(tags=["rfqs"])


class SplitPartBody(BaseModel):
    description: str = Field(min_length=1)
    qty: str | None = None
    unit: str | None = None


class SplitMergeBody(BaseModel):
    action: str = Field(pattern="^(split|merge)$")
    line_id: str | None = None
    parts: list[SplitPartBody] | None = None
    split_texts: list[str] | None = None
    line_ids: list[str] | None = None
    merged_description: str | None = None
    merged_qty: str | None = None
    merged_unit: str | None = None
    reason: str | None = None


class BulkConfirmBody(BaseModel):
    line_ids: list[str] | None = None


class ClarificationDraftBody(BaseModel):
    line_ids: list[str] | None = None


class ClarificationReplyBody(BaseModel):
    reply_text: str = Field(min_length=2)
    reply_source: str = "email"
    line_updates: dict[str, dict[str, Any]] | None = None


def _parse_optional_dt(val: Any) -> datetime | None:
    if not val:
        return None
    if isinstance(val, datetime):
        return val
    try:
        return datetime.fromisoformat(str(val))
    except ValueError:
        return None


@router.get("/rfqs")
async def get_rfqs(ctx: WorkspaceCtxDep, db: DbDep) -> dict[str, Any]:
    items = await list_rfqs(db, ctx=ctx)
    return {"rfqs": items}


@router.post("/rfqs", status_code=201)
async def create_new_rfq(
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    ctype = (request.headers.get("content-type") or "").lower()
    customer_id: str | None = None
    currency: str | None = None
    due_date: datetime | None = None
    req_delivery: datetime | None = None
    destination: str | None = None
    buyer_notes: str | None = None
    raw_text: str | None = None
    uploads: list[tuple[str, bytes]] = []

    if "multipart/form-data" in ctype:
        form = await request.form()
        customer_id = str(form["customer_id"]) if form.get("customer_id") else None
        currency = str(form["currency"]) if form.get("currency") else None
        due_date = _parse_optional_dt(form.get("due_date"))
        req_delivery = _parse_optional_dt(form.get("required_delivery_date"))
        destination = str(form["destination"]) if form.get("destination") else None
        buyer_notes = str(form["buyer_notes"]) if form.get("buyer_notes") else None
        raw_text = str(form["raw_text"]) if form.get("raw_text") else None
        for key in ("files", "file"):
            for item in form.getlist(key):
                if hasattr(item, "read"):
                    data = await item.read()
                    uploads.append((getattr(item, "filename", None) or "upload.bin", data))
    else:
        try:
            body = await request.json()
        except ValueError:
            body = {}
        customer_id = body.get("customer_id") or None
        currency = body.get("currency") or None
        due_date = _parse_optional_dt(body.get("due_date"))
        req_delivery = _parse_optional_dt(body.get("required_delivery_date"))
        destination = body.get("destination") or None
        buyer_notes = body.get("buyer_notes") or None
        raw_text = body.get("raw_text") or None

    return await create_rfq(
        db,
        ctx=ctx,
        customer_id=customer_id,
        currency=currency,
        due_date=due_date,
        required_delivery_date=req_delivery,
        destination=destination,
        buyer_notes=buyer_notes,
        raw_text=raw_text,
        files=uploads,
        idempotency_key=idempotency_key,
        request_id=getattr(request.state, "request_id", None),
        settings=settings,
    )


@router.get("/rfqs/{rfq_id}")
async def get_rfq(rfq_id: str, ctx: WorkspaceCtxDep, db: DbDep) -> dict[str, Any]:
    return await get_rfq_detail(db, ctx=ctx, rfq_id=rfq_id)


@router.post("/rfqs/{rfq_id}/documents")
async def upload_rfq_document(
    rfq_id: str,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    form = await request.form()
    uploaded: UploadFile | None = None
    for key in ("file", "files"):
        for item in form.getlist(key):
            if hasattr(item, "read"):
                uploaded = item  # type: ignore[assignment]
                break
        if uploaded is not None:
            break
    if uploaded is None:
        raise QuoteAIError(400, "MISSING_FILE", "Attach a file under form field 'file' or 'files'.")
    data = await uploaded.read()
    return await add_rfq_document(
        db,
        ctx=ctx,
        rfq_id=rfq_id,
        filename=uploaded.filename or "rfq_upload.bin",
        data=data,
        idempotency_key=idempotency_key,
        request_id=getattr(request.state, "request_id", None),
        settings=settings,
    )


@router.post("/rfqs/{rfq_id}/rematch")
async def rematch_rfq_lines(
    rfq_id: str,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    return await rematch_rfq(
        db,
        ctx=ctx,
        rfq_id=rfq_id,
        request_id=getattr(request.state, "request_id", None),
    )


@router.patch("/rfqs/{rfq_id}/lines/{line_id}")
async def patch_rfq_line(
    rfq_id: str,
    line_id: str,
    payload: RfqLineCorrectionRequest,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    line = await update_rfq_line(
        db,
        ctx=ctx,
        rfq_id=rfq_id,
        line_id=line_id,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"line": line}


@router.post("/rfqs/{rfq_id}/lines/split-merge")
async def split_or_merge_lines(
    rfq_id: str,
    payload: SplitMergeBody,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    target_line_id = payload.line_id or (payload.line_ids[0] if payload.line_ids else None)
    resolved_parts = [p.model_dump() for p in payload.parts] if payload.parts else None
    if not resolved_parts and payload.split_texts:
        resolved_parts = [{"description": txt} for txt in payload.split_texts if txt.strip()]
    return await split_merge_rfq_lines(
        db,
        ctx=ctx,
        rfq_id=rfq_id,
        action=payload.action,
        line_id=target_line_id,
        parts=resolved_parts,
        line_ids=payload.line_ids,
        merged_description=payload.merged_description,
        merged_qty=payload.merged_qty,
        merged_unit=payload.merged_unit,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post("/rfqs/{rfq_id}/lines/{line_id}/confirm")
async def confirm_line(
    rfq_id: str,
    line_id: str,
    payload: RfqLineConfirmRequest,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    line = await confirm_rfq_line(
        db,
        ctx=ctx,
        rfq_id=rfq_id,
        line_id=line_id,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"line": line}


@router.post("/rfqs/{rfq_id}/lines/bulk-confirm")
async def bulk_confirm_lines(
    rfq_id: str,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
    payload: BulkConfirmBody | None = None,
) -> dict[str, Any]:
    return await bulk_confirm_rfq_lines(
        db,
        ctx=ctx,
        rfq_id=rfq_id,
        line_ids=payload.line_ids if payload else None,
        request_id=getattr(request.state, "request_id", None),
    )


@router.post("/rfqs/{rfq_id}/lines/{line_id}/exclude")
async def exclude_line(
    rfq_id: str,
    line_id: str,
    payload: RfqLineExcludeRequest,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    line = await exclude_rfq_line(
        db,
        ctx=ctx,
        rfq_id=rfq_id,
        line_id=line_id,
        payload=payload,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"line": line}


@router.post("/rfqs/{rfq_id}/clarifications/draft", status_code=201)
async def create_clarification_draft(
    rfq_id: str,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
    payload: ClarificationDraftBody | None = None,
) -> dict[str, Any]:
    clar = await draft_clarification(
        db,
        ctx=ctx,
        rfq_id=rfq_id,
        line_ids=payload.line_ids if payload else None,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"clarification": clar}


@router.post("/rfqs/{rfq_id}/clarifications/{clarification_id}/reply")
async def reply_to_clarification(
    rfq_id: str,
    clarification_id: str,
    payload: ClarificationReplyBody,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    return await record_clarification_reply(
        db,
        ctx=ctx,
        rfq_id=rfq_id,
        clarification_id=clarification_id,
        reply_text=payload.reply_text,
        reply_source=payload.reply_source,
        line_updates=payload.line_updates,
        request_id=getattr(request.state, "request_id", None),
    )


@router.get("/documents/{document_id}/download")
async def download_document(
    document_id: str,
    ctx: WorkspaceCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> Response:
    assert ctx.org_id is not None
    allowed_non_viewer = ctx.has_any_role(Role.OWNER, Role.SALES_REP, Role.APPROVER)
    viewer_granted = ctx.has_any_role(Role.VIEWER) and ctx.can_download_exports
    if not (allowed_non_viewer or viewer_granted):
        raise QuoteAIError(403, "FORBIDDEN", "You do not have permission to download RFQ files.")

    doc = await db.documents.find_one({"_id": document_id, "org_id": ctx.org_id})
    if not doc:
        raise QuoteAIError(404, "DOCUMENT_NOT_FOUND", "Document not found.")

    data = await PrivateStorage(settings).get_bytes(str(doc["storage_key"]))
    fname = str(doc.get("filename") or "document").replace('"', "_")
    return Response(
        content=data,
        media_type=str(doc.get("content_type") or "application/octet-stream"),
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, ctx: WorkspaceCtxDep, db: DbDep) -> dict[str, Any]:
    assert ctx.org_id is not None
    job = await db.jobs.find_one({"_id": job_id, "org_id": ctx.org_id})
    if not job:
        raise QuoteAIError(404, "JOB_NOT_FOUND", "Job not found.")
    return {"job": job}


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: str, ctx: JobControlCtxDep, db: DbDep) -> dict[str, Any]:
    assert ctx.org_id is not None
    job = await db.jobs.find_one({"_id": job_id, "org_id": ctx.org_id})
    if not job:
        raise QuoteAIError(404, "JOB_NOT_FOUND", "Job not found.")
    await db.jobs.update_one(
        {"_id": job_id, "org_id": ctx.org_id},
        {
            "$set": {"status": "queued", "error": None, "updated_at": datetime.now(UTC)},
            "$inc": {"retry_count": 1},
        },
    )
    updated = await db.jobs.find_one({"_id": job_id, "org_id": ctx.org_id})
    return {"job": updated}


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, ctx: JobControlCtxDep, db: DbDep) -> dict[str, Any]:
    assert ctx.org_id is not None
    job = await db.jobs.find_one({"_id": job_id, "org_id": ctx.org_id})
    if not job:
        raise QuoteAIError(404, "JOB_NOT_FOUND", "Job not found.")
    await db.jobs.update_one(
        {"_id": job_id, "org_id": ctx.org_id},
        {"$set": {"status": "cancelled", "updated_at": datetime.now(UTC)}},
    )
    updated = await db.jobs.find_one({"_id": job_id, "org_id": ctx.org_id})
    return {"job": updated}
