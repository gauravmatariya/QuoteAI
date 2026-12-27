"""RFQ workflow, clarification management, and quote revision state machine."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, OperationFailure

from backend.app.core.audit import record_audit_event
from backend.app.core.config import Settings, get_settings
from backend.app.core.db import mongo_transaction, next_sequence
from backend.app.core.decimals import fmt_money_str, fmt_qty_str, to_decimal
from backend.app.core.errors import QuoteAIError
from backend.app.core.security import AuthContext
from backend.app.core.storage import PrivateStorage, detect_and_validate_upload, sha256_bytes
from backend.app.models.schemas import (
    ApprovalPolicy,
    ExtractedLineDraft,
    ExtractedLineFields,
    ExtractionMethod,
    MatchState,
    QuoteCreateRequest,
    QuoteRevisionUpdateRequest,
    QuoteStatus,
    RfqLineConfirmRequest,
    RfqLineCorrectionRequest,
    RfqLineExcludeRequest,
    Role,
    SourceKind,
    SourceLocation,
)
from backend.app.services.exports.xlsx_export import generate_quote_xlsx
from backend.app.services.pdf.generator import generate_quote_pdf
from backend.app.services.pricing.calculator import (
    BLOCKING_FLAG_CODES,
    convert_quantity_to_selling_unit,
    price_quote_from_db,
    resolve_unit_price,
    scrub_cost_fields,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _as_aware_utc(dt: datetime | str | None) -> datetime | None:
    if dt is None:
        return None
    if isinstance(dt, str):
        parsed = datetime.fromisoformat(dt)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "upload.txt").strip())
    return cleaned[:120] or "upload.txt"


def _get_extractor() -> tuple[Any, Any]:
    from backend.app.services.extraction.extractor import extract_document, parse_line_text

    return extract_document, parse_line_text


def _get_matcher() -> tuple[Any, Any, str, str]:
    from backend.app.services.matching.engine import (
        MODEL_VERSION,
        PARSER_VERSION,
        match_rfq_lines,
        match_single_line,
    )

    return match_single_line, match_rfq_lines, MODEL_VERSION, PARSER_VERSION


async def check_idempotency(
    db: AsyncDatabase[dict[str, Any]],
    *,
    org_id: str,
    scope: str,
    key: str | None,
) -> dict[str, Any] | None:
    """Look up previously completed idempotent response."""
    if not key:
        return None
    return await db.idempotency_keys.find_one({"org_id": org_id, "scope": scope, "key": key})


async def save_idempotency(
    db: AsyncDatabase[dict[str, Any]],
    *,
    org_id: str,
    scope: str,
    key: str | None,
    status_code: int,
    body: dict[str, Any],
) -> None:
    """Persist idempotency response key safely."""
    if not key:
        return
    try:
        await db.idempotency_keys.insert_one(
            {
                "_id": f"idem_{uuid.uuid4().hex[:14]}",
                "org_id": org_id,
                "scope": scope,
                "key": key,
                "response_status": status_code,
                "response_body": body,
                "created_at": _utcnow(),
            }
        )
    except DuplicateKeyError:
        pass


async def _load_matching_context(
    db: AsyncDatabase[dict[str, Any]],
    *,
    org_id: str,
    customer_id: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    products = await db.products.find({"org_id": org_id, "active": True}).to_list(length=5000)
    aliases = (
        await db.customer_aliases.find(
            {"org_id": org_id, "customer_id": customer_id, "approved": True}
        ).to_list(length=1000)
        if customer_id
        else []
    )
    latest_batch = await db.catalog_batches.find_one(
        {"org_id": org_id, "status": "committed"},
        sort=[("version_num", DESCENDING)],
    )
    catalog_version = int((latest_batch or {}).get("version_num", 1))
    return products, aliases, catalog_version


def _build_line_doc(
    *,
    org_id: str,
    rfq_id: str,
    line_no: int,
    draft: ExtractedLineDraft,
    match_res: dict[str, Any],
    source_doc_id: str | None,
    parser_version: str,
    model_version: str,
    catalog_version: int,
) -> dict[str, Any]:
    return {
        "_id": f"rln_{uuid.uuid4().hex[:14]}",
        "org_id": org_id,
        "rfq_id": rfq_id,
        "line_no": line_no,
        "raw_text": draft.raw_text,
        "source_doc_id": source_doc_id,
        "source_location": draft.source_location.model_dump(),
        "extraction_method": draft.extraction_method.value,
        "ocr_confidence": draft.ocr_confidence,
        "requires_ocr_confirmation": bool(draft.requires_ocr_confirmation),
        "extracted": draft.extracted.model_dump(),
        "normalized_specs": match_res.get("feature_meta", {}),
        "match_state": str(match_res.get("match_state", MatchState.NO_MATCH.value)),
        "candidates": list(match_res.get("candidates", [])),
        "missing_fields": list(match_res.get("missing_fields", [])),
        "conflicts": list(match_res.get("conflicts", [])),
        "confirmed_product_id": None,
        "confirmed_sku": None,
        "confirmed_qty": None,
        "confirmed_unit": None,
        "converted_pieces": None,
        "exclusion_reason": None,
        "stale_reason": None,
        "correction_history": [],
        "parser_version": parser_version,
        "model_version": model_version,
        "catalog_version": catalog_version,
        "lock_version": 1,
    }


async def _refresh_rfq_counts(
    db: AsyncDatabase[dict[str, Any]],
    *,
    org_id: str,
    rfq_id: str,
) -> dict[str, Any]:
    lines = await db.rfq_lines.find({"org_id": org_id, "rfq_id": rfq_id}).to_list(length=2000)
    raw_count = len(lines)
    active_lines = [ln for ln in lines if ln.get("match_state") != MatchState.EXCLUDED.value]
    unresolved = [
        ln
        for ln in lines
        if ln.get("match_state") not in (MatchState.CONFIRMED.value, MatchState.EXCLUDED.value)
    ]
    clarif_pending = any(
        ln.get("match_state") == MatchState.CLARIFICATION_PENDING.value for ln in lines
    )

    rfq = await db.rfqs.find_one({"_id": rfq_id, "org_id": org_id})
    next_status = (rfq or {}).get("status", "intake")
    if next_status != "quoted":
        if clarif_pending:
            next_status = "awaiting_clarification"
        elif raw_count > 0 and not unresolved:
            next_status = "ready_for_quote"
        elif raw_count > 0:
            next_status = "reviewing"

    updated = await db.rfqs.find_one_and_update(
        {"_id": rfq_id, "org_id": org_id},
        {
            "$set": {
                "line_count_raw": raw_count,
                "line_count_active": len(active_lines),
                "status": next_status,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    return updated or (rfq or {})


async def create_rfq(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    customer_id: str | None = None,
    currency: str | None = None,
    due_date: datetime | None = None,
    required_delivery_date: datetime | None = None,
    destination: str | None = None,
    buyer_notes: str | None = None,
    raw_text: str | None = None,
    files: list[tuple[str, bytes]] | None = None,
    idempotency_key: str | None = None,
    request_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Create a new RFQ from pasted text and/or uploaded documents with extraction & matching."""
    assert ctx.org_id is not None
    existing_idem = await check_idempotency(
        db, org_id=ctx.org_id, scope="rfq.create", key=idempotency_key
    )
    if existing_idem:
        return dict(existing_idem["response_body"])

    org = await db.organizations.find_one({"_id": ctx.org_id})
    if customer_id:
        customer = await db.customers.find_one({"_id": customer_id, "org_id": ctx.org_id})
        if not customer:
            raise QuoteAIError(404, "CUSTOMER_NOT_FOUND", "Selected customer was not found.")
        default_ccy = customer.get("preferred_currency") or (org or {}).get("default_currency", "INR")
    else:
        default_ccy = (org or {}).get("default_currency", "INR")

    now = _utcnow()
    rfq_seq = await next_sequence(db, f"{ctx.org_id}:rfq")
    rfq_id = f"rfq_{uuid.uuid4().hex[:14]}"
    rfq_number = f"RFQ-{now.year}-{rfq_seq:04d}"

    rfq_doc: dict[str, Any] = {
        "_id": rfq_id,
        "org_id": ctx.org_id,
        "rfq_number": rfq_number,
        "customer_id": customer_id,
        "status": "intake",
        "received_at": now,
        "due_date": due_date,
        "required_delivery_date": required_delivery_date,
        "destination": destination,
        "currency": (currency or default_ccy).strip().upper(),
        "buyer_notes": buyer_notes,
        "document_ids": [],
        "content_checksums": [],
        "line_count_raw": 0,
        "line_count_active": 0,
        "lock_version": 1,
        "created_at": now,
    }
    await db.rfqs.insert_one(rfq_doc)

    inputs: list[tuple[str, bytes, SourceKind, str]] = []
    if raw_text and raw_text.strip():
        raw_bytes = raw_text.strip().encode("utf-8")
        inputs.append(("pasted_rfq.txt", raw_bytes, SourceKind.TEXT, "text/plain"))

    cfg = settings or get_settings()
    for fname, fbytes in files or []:
        kind, mime = detect_and_validate_upload(
            filename=fname, data=fbytes, max_bytes=cfg.max_upload_bytes
        )
        inputs.append((fname, fbytes, kind, mime))

    if inputs:
        await _ingest_rfq_inputs(
            db,
            ctx=ctx,
            rfq_doc=rfq_doc,
            inputs=inputs,
            request_id=request_id,
            settings=cfg,
        )

    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="rfq.created",
        record_type="rfq",
        record_id=rfq_id,
        details={"rfq_number": rfq_number, "customer_id": customer_id},
        request_id=request_id,
    )

    detail = await get_rfq_detail(db, ctx=ctx, rfq_id=rfq_id)
    await save_idempotency(
        db,
        org_id=ctx.org_id,
        scope="rfq.create",
        key=idempotency_key,
        status_code=201,
        body=detail,
    )
    return detail


async def add_rfq_document(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_id: str,
    filename: str,
    data: bytes,
    idempotency_key: str | None = None,
    request_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Attach and extract/match an uploaded RFQ file into an existing RFQ."""
    assert ctx.org_id is not None
    existing_idem = await check_idempotency(
        db, org_id=ctx.org_id, scope=f"rfq.doc:{rfq_id}", key=idempotency_key
    )
    if existing_idem:
        return dict(existing_idem["response_body"])

    rfq_doc = await db.rfqs.find_one({"_id": rfq_id, "org_id": ctx.org_id})
    if not rfq_doc:
        raise QuoteAIError(404, "RFQ_NOT_FOUND", "RFQ not found.")

    cfg = settings or get_settings()
    kind, mime = detect_and_validate_upload(
        filename=filename, data=data, max_bytes=cfg.max_upload_bytes
    )

    checksum = sha256_bytes(data)
    if checksum in (rfq_doc.get("content_checksums") or []):
        raise QuoteAIError(
            409,
            "DUPLICATE_DOCUMENT",
            "This exact file has already been uploaded to this RFQ.",
        )

    await _ingest_rfq_inputs(
        db,
        ctx=ctx,
        rfq_doc=rfq_doc,
        inputs=[(filename, data, kind, mime)],
        request_id=request_id,
        settings=cfg,
    )
    detail = await get_rfq_detail(db, ctx=ctx, rfq_id=rfq_id)
    await save_idempotency(
        db,
        org_id=ctx.org_id,
        scope=f"rfq.doc:{rfq_id}",
        key=idempotency_key,
        status_code=200,
        body=detail,
    )
    return detail


async def _ingest_rfq_inputs(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_doc: dict[str, Any],
    inputs: list[tuple[str, bytes, SourceKind, str]],
    request_id: str | None,
    settings: Settings,
) -> None:
    assert ctx.org_id is not None
    rfq_id = str(rfq_doc["_id"])
    extract_document, _ = _get_extractor()
    _, match_rfq_lines, model_ver, parser_ver = _get_matcher()

    products, aliases, catalog_version = await _load_matching_context(
        db, org_id=ctx.org_id, customer_id=rfq_doc.get("customer_id")
    )
    storage = PrivateStorage(settings)

    existing_count = await db.rfq_lines.count_documents({"org_id": ctx.org_id, "rfq_id": rfq_id})
    next_line_no = existing_count + 1
    new_doc_ids: list[str] = []
    new_checksums: list[str] = []
    new_line_docs: list[dict[str, Any]] = []

    for fname, raw_bytes, kind, mime in inputs:
        doc_id = f"doc_{uuid.uuid4().hex[:14]}"
        checksum = sha256_bytes(raw_bytes)
        safe_name = _safe_filename(fname)
        storage_key = f"{ctx.org_id}/rfqs/{rfq_id}/{doc_id}_{safe_name}"
        stored_key = await storage.put_bytes(storage_key, raw_bytes, mime)

        drafts, meta = extract_document(
            content=raw_bytes,
            filename=fname,
            source_kind=kind,
            content_type=mime,
        )

        doc_record = {
            "_id": doc_id,
            "org_id": ctx.org_id,
            "rfq_id": rfq_id,
            "filename": fname,
            "content_type": mime,
            "size_bytes": len(raw_bytes),
            "sha256": checksum,
            "storage_key": stored_key,
            "source_kind": kind.value,
            "version": 1,
            "page_count": int((meta or {}).get("page_count", 1)),
            "extraction_status": "completed",
            "created_at": _utcnow(),
        }
        await db.documents.insert_one(doc_record)
        new_doc_ids.append(doc_id)
        new_checksums.append(checksum)

        if drafts:
            matches = match_rfq_lines(drafts, products, aliases)
            for draft, match_res in zip(drafts, matches, strict=True):
                new_line_docs.append(
                    _build_line_doc(
                        org_id=ctx.org_id,
                        rfq_id=rfq_id,
                        line_no=next_line_no,
                        draft=draft,
                        match_res=match_res,
                        source_doc_id=doc_id,
                        parser_version=parser_ver,
                        model_version=model_ver,
                        catalog_version=catalog_version,
                    )
                )
                next_line_no += 1

    if new_line_docs:
        await db.rfq_lines.insert_many(new_line_docs)
    if new_doc_ids:
        await db.rfqs.update_one(
            {"_id": rfq_id, "org_id": ctx.org_id},
            {
                "$push": {
                    "document_ids": {"$each": new_doc_ids},
                    "content_checksums": {"$each": new_checksums},
                }
            },
        )
    await _refresh_rfq_counts(db, org_id=ctx.org_id, rfq_id=rfq_id)


async def list_rfqs(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    limit: int = 50,
    skip: int = 0,
) -> list[dict[str, Any]]:
    """List tenant RFQs with customer names and line progress summaries."""
    assert ctx.org_id is not None
    rfqs = (
        await db.rfqs.find({"org_id": ctx.org_id})
        .sort("created_at", DESCENDING)
        .skip(skip)
        .limit(limit)
        .to_list(length=limit)
    )
    cust_ids = list({str(r["customer_id"]) for r in rfqs if r.get("customer_id")})
    cust_map: dict[str, str] = {}
    if cust_ids:
        custs = await db.customers.find(
            {"org_id": ctx.org_id, "_id": {"$in": cust_ids}}
        ).to_list(length=len(cust_ids))
        cust_map = {str(c["_id"]): str(c["name"]) for c in custs}

    rfq_ids = [str(r["_id"]) for r in rfqs]
    lines_all = (
        await db.rfq_lines.find({"org_id": ctx.org_id, "rfq_id": {"$in": rfq_ids}}).to_list(
            length=10000
        )
        if rfq_ids
        else []
    )
    lines_by_rfq: dict[str, list[dict[str, Any]]] = {}
    for ln in lines_all:
        lines_by_rfq.setdefault(str(ln["rfq_id"]), []).append(ln)

    out = []
    for r in rfqs:
        rid = str(r["_id"])
        rlines = lines_by_rfq.get(rid, [])
        reviewed = sum(
            1
            for ln in rlines
            if ln.get("match_state") in (MatchState.CONFIRMED.value, MatchState.EXCLUDED.value)
        )
        out.append(
            {
                **r,
                "customer_name": cust_map.get(str(r.get("customer_id") or "")),
                "reviewed_count": reviewed,
                "unresolved_count": len(rlines) - reviewed,
            }
        )
    return out


async def get_rfq_detail(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_id: str,
) -> dict[str, Any]:
    """Return full RFQ, documents, lines with estimated prices, and clarifications."""
    assert ctx.org_id is not None
    rfq = await db.rfqs.find_one({"_id": rfq_id, "org_id": ctx.org_id})
    if not rfq:
        raise QuoteAIError(404, "RFQ_NOT_FOUND", "RFQ not found.")

    customer = (
        await db.customers.find_one({"_id": rfq["customer_id"], "org_id": ctx.org_id})
        if rfq.get("customer_id")
        else None
    )
    docs = await db.documents.find({"org_id": ctx.org_id, "rfq_id": rfq_id}).to_list(length=100)
    lines = (
        await db.rfq_lines.find({"org_id": ctx.org_id, "rfq_id": rfq_id})
        .sort("line_no", ASCENDING)
        .to_list(length=2000)
    )
    clarifications = (
        await db.clarifications.find({"org_id": ctx.org_id, "rfq_id": rfq_id})
        .sort("created_at", DESCENDING)
        .to_list(length=100)
    )

    products = await db.products.find({"org_id": ctx.org_id}).to_list(length=5000)
    prod_map = {str(p["_id"]): p for p in products}
    price_books = await db.price_books.find({"org_id": ctx.org_id, "active": True}).to_list(
        length=200
    )
    ccy = str(rfq.get("currency") or "INR")

    confirmed_subtotal = Decimal("0.00")
    reviewed_count = 0
    enriched_lines: list[dict[str, Any]] = []
    for ln in lines:
        state = ln.get("match_state")
        if state in (MatchState.CONFIRMED.value, MatchState.EXCLUDED.value):
            reviewed_count += 1

        target_pid = ln.get("confirmed_product_id") or (
            ln["candidates"][0]["product_id"]
            if ln.get("candidates") and not ln["candidates"][0].get("blocked")
            else None
        )
        est_up: str | None = None
        est_tot: str | None = None
        if target_pid and target_pid in prod_map and state != MatchState.EXCLUDED.value:
            prod = prod_map[target_pid]
            qty_raw = ln.get("converted_pieces") or ln.get("confirmed_qty") or (
                (ln.get("extracted") or {}).get("qty")
            )
            if qty_raw:
                try:
                    qty_dec = to_decimal(qty_raw, field_name="qty")
                    if not ln.get("converted_pieces"):
                        req_u = ln.get("confirmed_unit") or (ln.get("extracted") or {}).get("unit")
                        conv, _ = convert_quantity_to_selling_unit(qty_dec, req_u, prod)
                        if conv is not None:
                            qty_dec = conv
                    resolved = resolve_unit_price(
                        product=prod,
                        customer=customer,
                        price_books=price_books,
                        quoted_qty=qty_dec,
                        quote_currency=ccy,
                    )
                    if resolved["unit_price"] is not None:
                        est_up = fmt_money_str(resolved["unit_price"])
                        line_tot_dec = resolved["unit_price"] * qty_dec
                        est_tot = fmt_money_str(line_tot_dec)
                        if state == MatchState.CONFIRMED.value:
                            confirmed_subtotal += to_decimal(est_tot)
                except ValueError:
                    pass

        enriched_lines.append(
            {
                **ln,
                "estimated_unit_price": est_up,
                "estimated_line_total": est_tot,
                "currency": ccy,
            }
        )

    return {
        "rfq": {
            **rfq,
            "customer_name": (customer or {}).get("name"),
            "reviewed_count": reviewed_count,
            "unresolved_count": len(lines) - reviewed_count,
            "confirmed_subtotal": fmt_money_str(confirmed_subtotal),
        },
        "documents": docs,
        "lines": enriched_lines,
        "clarifications": clarifications,
    }


async def rematch_rfq(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_id: str,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Re-run matching on non-confirmed/non-excluded lines using latest catalog & aliases."""
    assert ctx.org_id is not None
    rfq = await db.rfqs.find_one({"_id": rfq_id, "org_id": ctx.org_id})
    if not rfq:
        raise QuoteAIError(404, "RFQ_NOT_FOUND", "RFQ not found.")

    match_single_line, _, model_ver, parser_ver = _get_matcher()
    products, aliases, catalog_version = await _load_matching_context(
        db, org_id=ctx.org_id, customer_id=rfq.get("customer_id")
    )
    lines = await db.rfq_lines.find({"org_id": ctx.org_id, "rfq_id": rfq_id}).to_list(length=2000)

    for ln in lines:
        if ln.get("match_state") in (
            MatchState.CONFIRMED.value,
            MatchState.EXCLUDED.value,
            MatchState.CLARIFICATION_PENDING.value,
        ):
            continue
        extracted = ExtractedLineFields(**(ln.get("extracted") or {"description": ln["raw_text"]}))
        res = match_single_line(
            line=extracted,
            raw_text=str(ln["raw_text"]),
            products=products,
            customer_aliases=aliases,
            ocr_requires_confirmation=bool(ln.get("requires_ocr_confirmation", False)),
        )
        await db.rfq_lines.update_one(
            {"_id": ln["_id"], "org_id": ctx.org_id},
            {
                "$set": {
                    "match_state": res["match_state"],
                    "candidates": res["candidates"],
                    "missing_fields": res["missing_fields"],
                    "conflicts": res["conflicts"],
                    "normalized_specs": res.get("feature_meta", {}),
                    "parser_version": parser_ver,
                    "model_version": model_ver,
                    "catalog_version": catalog_version,
                },
                "$inc": {"lock_version": 1},
            },
        )

    await _refresh_rfq_counts(db, org_id=ctx.org_id, rfq_id=rfq_id)
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="rfq.rematched",
        record_type="rfq",
        record_id=rfq_id,
        details={"catalog_version": catalog_version},
        request_id=request_id,
    )
    return await get_rfq_detail(db, ctx=ctx, rfq_id=rfq_id)


async def update_rfq_line(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_id: str,
    line_id: str,
    payload: RfqLineCorrectionRequest,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Apply audited spec/OCR correction to an RFQ line and re-match."""
    assert ctx.org_id is not None
    rfq = await db.rfqs.find_one({"_id": rfq_id, "org_id": ctx.org_id})
    if not rfq:
        raise QuoteAIError(404, "RFQ_NOT_FOUND", "RFQ not found.")
    line = await db.rfq_lines.find_one({"_id": line_id, "rfq_id": rfq_id, "org_id": ctx.org_id})
    if not line:
        raise QuoteAIError(404, "RFQ_LINE_NOT_FOUND", "RFQ line not found.")

    if payload.lock_version is not None and payload.lock_version != int(line.get("lock_version", 1)):
        raise QuoteAIError(
            409,
            "STALE_VERSION_CONFLICT",
            "RFQ line was modified concurrently. Reload and retry.",
            {"expected": int(line.get("lock_version", 1)), "got": payload.lock_version},
        )

    before_extracted = dict(line.get("extracted") or {})
    updated_extracted = dict(before_extracted)
    patch = payload.model_dump(
        exclude_none=True, exclude={"ocr_confirmed", "reason", "lock_version"}
    )
    updated_extracted.update(patch)

    _, parse_line_text = _get_extractor()
    if "description" in patch or "dimensions_raw" in patch:
        reparsed = parse_line_text(
            f"{updated_extracted.get('description', '')} {updated_extracted.get('dimensions_raw', '')}".strip()
        ).model_dump()
        for k in ("diameter_mm", "length_mm", "pitch_mm", "thread_system", "thread_size"):
            if reparsed.get(k) is not None:
                updated_extracted[k] = reparsed[k]

    req_ocr = (
        False if payload.ocr_confirmed else bool(line.get("requires_ocr_confirmation", False))
    )
    match_single_line, _, model_ver, parser_ver = _get_matcher()
    products, aliases, catalog_version = await _load_matching_context(
        db, org_id=ctx.org_id, customer_id=rfq.get("customer_id")
    )
    extracted_model = ExtractedLineFields(**updated_extracted)
    match_res = match_single_line(
        line=extracted_model,
        raw_text=str(line["raw_text"]),
        products=products,
        customer_aliases=aliases,
        ocr_requires_confirmation=req_ocr,
    )

    correction_entry = {
        "actor_id": ctx.user_id,
        "actor_email": ctx.email,
        "timestamp": _utcnow().isoformat(),
        "reason": payload.reason,
        "before": before_extracted,
        "after": updated_extracted,
    }

    query: dict[str, Any] = {"_id": line_id, "org_id": ctx.org_id}
    if payload.lock_version is not None:
        query["lock_version"] = payload.lock_version

    updated_line = await db.rfq_lines.find_one_and_update(
        query,
        {
            "$set": {
                "extracted": updated_extracted,
                "requires_ocr_confirmation": req_ocr,
                "match_state": match_res["match_state"],
                "candidates": match_res["candidates"],
                "missing_fields": match_res["missing_fields"],
                "conflicts": match_res["conflicts"],
                "normalized_specs": match_res.get("feature_meta", {}),
                "confirmed_product_id": None,
                "confirmed_sku": None,
                "parser_version": parser_ver,
                "model_version": model_ver,
                "catalog_version": catalog_version,
            },
            "$push": {"correction_history": correction_entry},
            "$inc": {"lock_version": 1},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated_line:
        raise QuoteAIError(409, "STALE_VERSION_CONFLICT", "RFQ line changed concurrently.")

    await _refresh_rfq_counts(db, org_id=ctx.org_id, rfq_id=rfq_id)
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="rfq_line.corrected",
        record_type="rfq_line",
        record_id=line_id,
        details={"reason": payload.reason, "fields": list(patch.keys())},
        request_id=request_id,
    )
    return updated_line


async def split_merge_rfq_lines(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_id: str,
    action: str,
    line_id: str | None = None,
    parts: list[dict[str, Any]] | None = None,
    line_ids: list[str] | None = None,
    merged_description: str | None = None,
    merged_qty: str | None = None,
    merged_unit: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Split one multi-item RFQ line into parts or merge multiple lines into one."""
    assert ctx.org_id is not None
    rfq = await db.rfqs.find_one({"_id": rfq_id, "org_id": ctx.org_id})
    if not rfq:
        raise QuoteAIError(404, "RFQ_NOT_FOUND", "RFQ not found.")

    _, parse_line_text = _get_extractor()
    match_single_line, _, model_ver, parser_ver = _get_matcher()
    products, aliases, catalog_version = await _load_matching_context(
        db, org_id=ctx.org_id, customer_id=rfq.get("customer_id")
    )

    if action == "split":
        if not line_id or not parts or len(parts) < 2:
            raise QuoteAIError(400, "VALIDATION_ERROR", "Split requires line_id and at least 2 parts.")
        orig = await db.rfq_lines.find_one({"_id": line_id, "rfq_id": rfq_id, "org_id": ctx.org_id})
        if not orig:
            raise QuoteAIError(404, "RFQ_LINE_NOT_FOUND", "Line not found.")
        await db.rfq_lines.delete_one({"_id": line_id, "org_id": ctx.org_id})
        new_docs: list[dict[str, Any]] = []
        for idx, p in enumerate(parts):
            desc = str(p.get("description") or "").strip()
            if not desc:
                raise QuoteAIError(400, "VALIDATION_ERROR", "Each split part needs a description.")
            parsed = parse_line_text(desc)
            if p.get("qty") is not None:
                parsed.qty = str(p["qty"])
            if p.get("unit") is not None:
                parsed.unit = str(p["unit"])
            match_res = match_single_line(
                line=parsed,
                raw_text=desc,
                products=products,
                customer_aliases=aliases,
                ocr_requires_confirmation=bool(orig.get("requires_ocr_confirmation", False)),
            )
            draft = ExtractedLineDraft(
                line_no=int(orig["line_no"]) + idx,
                raw_text=desc,
                source_location=SourceLocation(**(orig.get("source_location") or {})),
                extraction_method=ExtractionMethod(orig.get("extraction_method", "manual")),
                ocr_confidence=orig.get("ocr_confidence"),
                requires_ocr_confirmation=bool(orig.get("requires_ocr_confirmation", False)),
                extracted=parsed,
            )
            new_docs.append(
                _build_line_doc(
                    org_id=ctx.org_id,
                    rfq_id=rfq_id,
                    line_no=int(orig["line_no"]) + idx,
                    draft=draft,
                    match_res=match_res,
                    source_doc_id=orig.get("source_doc_id"),
                    parser_version=parser_ver,
                    model_version=model_ver,
                    catalog_version=catalog_version,
                )
            )
        await db.rfq_lines.insert_many(new_docs)

    elif action == "merge":
        if not line_ids or len(line_ids) < 2:
            raise QuoteAIError(400, "VALIDATION_ERROR", "Merge requires at least 2 line_ids.")
        target_lines = (
            await db.rfq_lines.find(
                {"_id": {"$in": line_ids}, "rfq_id": rfq_id, "org_id": ctx.org_id}
            )
            .sort("line_no", ASCENDING)
            .to_list(length=50)
        )
        if len(target_lines) < 2:
            raise QuoteAIError(404, "RFQ_LINE_NOT_FOUND", "Not enough lines found to merge.")
        first = target_lines[0]
        combined_raw = " | ".join(str(ln["raw_text"]) for ln in target_lines)
        desc = (merged_description or combined_raw).strip()
        parsed = parse_line_text(desc)
        if merged_qty is not None:
            parsed.qty = merged_qty
        else:
            qty_sum = sum(
                (
                    to_decimal((ln.get("extracted") or {}).get("qty") or "0")
                    for ln in target_lines
                ),
                Decimal(0),
            )
            if qty_sum > Decimal(0):
                parsed.qty = fmt_qty_str(qty_sum)
        if merged_unit is not None:
            parsed.unit = merged_unit
        elif (first.get("extracted") or {}).get("unit"):
            parsed.unit = str(first["extracted"]["unit"])

        req_ocr = any(bool(ln.get("requires_ocr_confirmation")) for ln in target_lines)
        match_res = match_single_line(
            line=parsed,
            raw_text=combined_raw,
            products=products,
            customer_aliases=aliases,
            ocr_requires_confirmation=req_ocr,
        )
        await db.rfq_lines.delete_many(
            {"_id": {"$in": [ln["_id"] for ln in target_lines]}, "org_id": ctx.org_id}
        )
        draft = ExtractedLineDraft(
            line_no=int(first["line_no"]),
            raw_text=combined_raw,
            source_location=SourceLocation(**(first.get("source_location") or {})),
            extraction_method=ExtractionMethod(first.get("extraction_method", "manual")),
            ocr_confidence=first.get("ocr_confidence"),
            requires_ocr_confirmation=req_ocr,
            extracted=parsed,
        )
        merged_doc = _build_line_doc(
            org_id=ctx.org_id,
            rfq_id=rfq_id,
            line_no=int(first["line_no"]),
            draft=draft,
            match_res=match_res,
            source_doc_id=first.get("source_doc_id"),
            parser_version=parser_ver,
            model_version=model_ver,
            catalog_version=catalog_version,
        )
        await db.rfq_lines.insert_one(merged_doc)
    else:
        raise QuoteAIError(400, "VALIDATION_ERROR", "action must be 'split' or 'merge'.")

    # Renumber line_no cleanly 1..N
    all_lines = (
        await db.rfq_lines.find({"org_id": ctx.org_id, "rfq_id": rfq_id})
        .sort("line_no", ASCENDING)
        .to_list(length=2000)
    )
    for idx, ln in enumerate(all_lines, start=1):
        if int(ln.get("line_no", 0)) != idx:
            await db.rfq_lines.update_one(
                {"_id": ln["_id"], "org_id": ctx.org_id}, {"$set": {"line_no": idx}}
            )

    await _refresh_rfq_counts(db, org_id=ctx.org_id, rfq_id=rfq_id)
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action=f"rfq_lines.{action}",
        record_type="rfq",
        record_id=rfq_id,
        details={"action": action},
        request_id=request_id,
    )
    return await get_rfq_detail(db, ctx=ctx, rfq_id=rfq_id)


async def confirm_rfq_line(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_id: str,
    line_id: str,
    payload: RfqLineConfirmRequest,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Confirm a matched product + quantity/unit for a single RFQ line."""
    assert ctx.org_id is not None
    rfq = await db.rfqs.find_one({"_id": rfq_id, "org_id": ctx.org_id})
    if not rfq:
        raise QuoteAIError(404, "RFQ_NOT_FOUND", "RFQ not found.")
    line = await db.rfq_lines.find_one({"_id": line_id, "rfq_id": rfq_id, "org_id": ctx.org_id})
    if not line:
        raise QuoteAIError(404, "RFQ_LINE_NOT_FOUND", "RFQ line not found.")

    if payload.lock_version is not None and payload.lock_version != int(line.get("lock_version", 1)):
        raise QuoteAIError(
            409,
            "STALE_VERSION_CONFLICT",
            "RFQ line was modified concurrently.",
            {"expected": int(line.get("lock_version", 1)), "got": payload.lock_version},
        )

    if line.get("requires_ocr_confirmation") and payload.confirmed_qty is None:
        raise QuoteAIError(
            400,
            "OCR_CONFIRMATION_REQUIRED",
            "Low-confidence OCR line requires explicit quantity confirmation before confirming.",
        )

    matched_cand = next(
        (c for c in (line.get("candidates") or []) if c.get("product_id") == payload.product_id),
        None,
    )
    if matched_cand and matched_cand.get("blocked"):
        raise QuoteAIError(
            400,
            "BLOCKED_CANDIDATE",
            f"Candidate SKU {matched_cand.get('sku')} is blocked due to conflicting specifications.",
            {"block_reasons": matched_cand.get("block_reasons", [])},
        )

    product = await db.products.find_one(
        {"_id": payload.product_id, "org_id": ctx.org_id, "active": True}
    )
    if not product:
        raise QuoteAIError(404, "PRODUCT_NOT_FOUND", "Selected product not found or inactive.")

    extracted = line.get("extracted") or {}
    raw_qty = payload.confirmed_qty or extracted.get("qty")
    if raw_qty is None:
        raise QuoteAIError(400, "MISSING_QUANTITY", "Quantity is required to confirm this line.")
    qty_dec = to_decimal(raw_qty, field_name="confirmed_qty")
    if qty_dec <= Decimal(0):
        raise QuoteAIError(400, "INVALID_QUANTITY", "Confirmed quantity must be greater than zero.")

    unit = str(payload.confirmed_unit or extracted.get("unit") or product.get("selling_unit") or "pcs")
    converted, conv_err = convert_quantity_to_selling_unit(qty_dec, unit, product)
    if converted is None:
        raise QuoteAIError(400, "UNIT_CONVERSION_MISSING", conv_err or "Incompatible unit.")

    query: dict[str, Any] = {"_id": line_id, "org_id": ctx.org_id}
    if payload.lock_version is not None:
        query["lock_version"] = payload.lock_version

    updated = await db.rfq_lines.find_one_and_update(
        query,
        {
            "$set": {
                "match_state": MatchState.CONFIRMED.value,
                "requires_ocr_confirmation": False,
                "confirmed_product_id": str(product["_id"]),
                "confirmed_sku": str(product["sku"]),
                "confirmed_qty": fmt_qty_str(qty_dec),
                "confirmed_unit": unit,
                "converted_pieces": fmt_qty_str(converted),
                "exclusion_reason": None,
            },
            "$inc": {"lock_version": 1},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise QuoteAIError(409, "STALE_VERSION_CONFLICT", "RFQ line changed concurrently.")

    if payload.propose_customer_alias and rfq.get("customer_id"):
        alias_text = str(extracted.get("part_code") or line["raw_text"])[:120].strip()
        alias_norm = re.sub(r"[^a-z0-9]+", "", alias_text.lower())
        if alias_norm:
            await db.customer_aliases.update_one(
                {
                    "org_id": ctx.org_id,
                    "customer_id": rfq["customer_id"],
                    "alias_normalized": alias_norm,
                },
                {
                    "$set": {
                        "alias_text": alias_text,
                        "product_id": str(product["_id"]),
                        "sku": str(product["sku"]),
                        "approved": True,
                        "approved_by": ctx.user_id,
                    },
                    "$setOnInsert": {
                        "_id": f"ali_{uuid.uuid4().hex[:14]}",
                        "created_at": _utcnow(),
                    },
                },
                upsert=True,
            )

    await _refresh_rfq_counts(db, org_id=ctx.org_id, rfq_id=rfq_id)
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="rfq_line.confirmed",
        record_type="rfq_line",
        record_id=line_id,
        details={"sku": product["sku"], "qty": fmt_qty_str(qty_dec), "unit": unit},
        request_id=request_id,
    )
    return updated


async def bulk_confirm_rfq_lines(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_id: str,
    line_ids: list[str] | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Confirm ONLY exact-match lines with no conflicts, missing fields, or OCR gates."""
    assert ctx.org_id is not None
    rfq = await db.rfqs.find_one({"_id": rfq_id, "org_id": ctx.org_id})
    if not rfq:
        raise QuoteAIError(404, "RFQ_NOT_FOUND", "RFQ not found.")

    query: dict[str, Any] = {"org_id": ctx.org_id, "rfq_id": rfq_id}
    if line_ids:
        query["_id"] = {"$in": line_ids}
    lines = await db.rfq_lines.find(query).to_list(length=2000)
    products = await db.products.find({"org_id": ctx.org_id, "active": True}).to_list(length=5000)
    prod_map = {str(p["_id"]): p for p in products}

    confirmed_ids: list[str] = []
    skipped_ids: list[str] = []
    for ln in lines:
        if (
            ln.get("match_state") != MatchState.EXACT_CANDIDATE.value
            or ln.get("requires_ocr_confirmation")
            or ln.get("missing_fields")
            or not ln.get("candidates")
        ):
            skipped_ids.append(str(ln["_id"]))
            continue
        top = ln["candidates"][0]
        if top.get("blocked"):
            skipped_ids.append(str(ln["_id"]))
            continue
        prod = prod_map.get(str(top["product_id"]))
        if not prod:
            skipped_ids.append(str(ln["_id"]))
            continue
        extracted = ln.get("extracted") or {}
        if extracted.get("qty") is None:
            skipped_ids.append(str(ln["_id"]))
            continue
        try:
            qty_dec = to_decimal(extracted["qty"], field_name="qty")
            if qty_dec <= Decimal(0):
                skipped_ids.append(str(ln["_id"]))
                continue
        except ValueError:
            skipped_ids.append(str(ln["_id"]))
            continue

        unit = str(extracted.get("unit") or prod.get("selling_unit") or "pcs")
        converted, _ = convert_quantity_to_selling_unit(qty_dec, unit, prod)
        if converted is None:
            skipped_ids.append(str(ln["_id"]))
            continue

        await db.rfq_lines.update_one(
            {"_id": ln["_id"], "org_id": ctx.org_id},
            {
                "$set": {
                    "match_state": MatchState.CONFIRMED.value,
                    "confirmed_product_id": str(prod["_id"]),
                    "confirmed_sku": str(prod["sku"]),
                    "confirmed_qty": fmt_qty_str(qty_dec),
                    "confirmed_unit": unit,
                    "converted_pieces": fmt_qty_str(converted),
                },
                "$inc": {"lock_version": 1},
            },
        )
        confirmed_ids.append(str(ln["_id"]))

    await _refresh_rfq_counts(db, org_id=ctx.org_id, rfq_id=rfq_id)
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="rfq_lines.bulk_confirmed",
        record_type="rfq",
        record_id=rfq_id,
        details={"confirmed_count": len(confirmed_ids), "skipped_count": len(skipped_ids)},
        request_id=request_id,
    )
    return {
        "confirmed_count": len(confirmed_ids),
        "skipped_count": len(skipped_ids),
        "confirmed_line_ids": confirmed_ids,
    }


async def exclude_rfq_line(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_id: str,
    line_id: str,
    payload: RfqLineExcludeRequest,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Explicitly exclude an RFQ line with an audited reason."""
    assert ctx.org_id is not None
    query: dict[str, Any] = {"_id": line_id, "rfq_id": rfq_id, "org_id": ctx.org_id}
    if payload.lock_version is not None:
        query["lock_version"] = payload.lock_version

    updated = await db.rfq_lines.find_one_and_update(
        query,
        {
            "$set": {
                "match_state": MatchState.EXCLUDED.value,
                "exclusion_reason": payload.reason.strip(),
                "confirmed_product_id": None,
                "confirmed_sku": None,
            },
            "$inc": {"lock_version": 1},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        existing = await db.rfq_lines.find_one({"_id": line_id, "rfq_id": rfq_id, "org_id": ctx.org_id})
        if existing:
            raise QuoteAIError(409, "STALE_VERSION_CONFLICT", "RFQ line modified concurrently.")
        raise QuoteAIError(404, "RFQ_LINE_NOT_FOUND", "RFQ line not found.")

    await _refresh_rfq_counts(db, org_id=ctx.org_id, rfq_id=rfq_id)
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="rfq_line.excluded",
        record_type="rfq_line",
        record_id=line_id,
        details={"reason": payload.reason.strip()},
        request_id=request_id,
    )
    return updated


async def draft_clarification(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_id: str,
    line_ids: list[str] | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Generate structured buyer clarification draft citing exact RFQ line numbers."""
    assert ctx.org_id is not None
    rfq = await db.rfqs.find_one({"_id": rfq_id, "org_id": ctx.org_id})
    if not rfq:
        raise QuoteAIError(404, "RFQ_NOT_FOUND", "RFQ not found.")

    query: dict[str, Any] = {"org_id": ctx.org_id, "rfq_id": rfq_id}
    if line_ids:
        query["_id"] = {"$in": line_ids}
    else:
        query["match_state"] = {
            "$in": [
                MatchState.CONFLICT.value,
                MatchState.NO_MATCH.value,
                MatchState.NEEDS_CONFIRMATION.value,
                MatchState.CLARIFICATION_PENDING.value,
            ]
        }

    target_lines = await db.rfq_lines.find(query).sort("line_no", ASCENDING).to_list(length=500)
    if not target_lines:
        raise QuoteAIError(
            400,
            "NO_AMBIGUOUS_LINES",
            "No unresolved or ambiguous RFQ lines require clarification.",
        )

    customer = (
        await db.customers.find_one({"_id": rfq["customer_id"], "org_id": ctx.org_id})
        if rfq.get("customer_id")
        else None
    )
    contact_name = (customer or {}).get("contact_name") or (customer or {}).get("name") or "Buyer"

    questions: list[dict[str, Any]] = []
    body_lines = [
        f"Dear {contact_name},",
        "",
        f"Thank you for your RFQ {rfq['rfq_number']}. To finalize an accurate quotation, please confirm the specifications below:",
        "",
    ]

    affected_ids: list[str] = []
    for ln in target_lines:
        affected_ids.append(str(ln["_id"]))
        lno = int(ln["line_no"])
        raw_txt = str(ln["raw_text"])
        missing = list(ln.get("missing_fields") or [])
        conflicts = list(ln.get("conflicts") or [])
        cands = list(ln.get("candidates") or [])

        parts: list[str] = []
        if conflicts:
            parts.append(f"Clarify conflicting specification ({'; '.join(conflicts)})")
        if missing:
            parts.append(f"Provide missing details ({', '.join(missing)})")
        if not parts and cands:
            opts = ", ".join(f"{c['sku']} ({c['name']})" for c in cands[:3])
            parts.append(f"Confirm preferred item among: {opts}")
        if not parts:
            parts.append("Confirm exact part number, material grade, standard, and quantity")

        question_text = f"Line {lno} (\"{raw_txt}\"): " + " — ".join(parts) + "."
        questions.append(
            {
                "line_id": str(ln["_id"]),
                "line_no": lno,
                "raw_text": raw_txt,
                "question": question_text,
            }
        )
        body_lines.append(f"- {question_text}")

    body_lines.extend(["", "Once confirmed, we will issue the formal quotation immediately.", "Best regards,"])
    org = await db.organizations.find_one({"_id": ctx.org_id})
    body_lines.append(str((org or {}).get("name") or "Sales Team"))

    clar_id = f"clr_{uuid.uuid4().hex[:14]}"
    clar_doc = {
        "_id": clar_id,
        "org_id": ctx.org_id,
        "rfq_id": rfq_id,
        "line_ids": affected_ids,
        "draft_subject": f"Clarification Required: {rfq['rfq_number']}",
        "draft_body": "\n".join(body_lines),
        "questions": questions,
        "status": "draft",
        "reply_text": None,
        "reply_source": None,
        "reply_actor": None,
        "replied_at": None,
        "created_at": _utcnow(),
    }
    await db.clarifications.insert_one(clar_doc)
    await db.rfq_lines.update_many(
        {"_id": {"$in": affected_ids}, "org_id": ctx.org_id},
        {"$set": {"match_state": MatchState.CLARIFICATION_PENDING.value}, "$inc": {"lock_version": 1}},
    )
    await _refresh_rfq_counts(db, org_id=ctx.org_id, rfq_id=rfq_id)
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="clarification.drafted",
        record_type="clarification",
        record_id=clar_id,
        details={"rfq_id": rfq_id, "line_count": len(affected_ids)},
        request_id=request_id,
    )
    return clar_doc


def buyer_reply_for_line(reply: str, number: int) -> str:
    """Only apply a numbered response to the corresponding enquiry line."""
    parts = re.split(r"\b(?:for\s+)?line\s*(\d+)\b[:\-\s]*", reply, flags=re.IGNORECASE)
    if len(parts) == 1:
        return reply.strip()
    return " ".join(parts[i + 1].strip() for i in range(1, len(parts), 2) if int(parts[i]) == number)


def replace_grade_options(description: str, reply: str, grade: str) -> str:
    pattern = r"\b(?:ss|aisi)\s*-?\s*(?:304L?|316L?)\s*(?:or|/|vs\.?)\s*(?:(?:ss|aisi)\s*-?\s*)?(?:304L?|316L?)\b"
    if grade not in {"304", "316", "304L", "316L"} or re.search(pattern, reply, re.IGNORECASE):
        return description
    return re.sub(pattern, f"SS {grade}", description, flags=re.IGNORECASE)


async def record_clarification_reply(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    rfq_id: str,
    clarification_id: str,
    reply_text: str,
    reply_source: str = "email",
    line_updates: dict[str, dict[str, Any]] | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Record buyer reply and re-match affected lines out of clarification_pending."""
    assert ctx.org_id is not None
    rfq = await db.rfqs.find_one({"_id": rfq_id, "org_id": ctx.org_id})
    if not rfq:
        raise QuoteAIError(404, "RFQ_NOT_FOUND", "RFQ not found.")
    clar = await db.clarifications.find_one(
        {"_id": clarification_id, "rfq_id": rfq_id, "org_id": ctx.org_id}
    )
    if not clar:
        raise QuoteAIError(404, "CLARIFICATION_NOT_FOUND", "Clarification record not found.")

    now = _utcnow()
    updated_clar = await db.clarifications.find_one_and_update(
        {"_id": clarification_id, "org_id": ctx.org_id},
        {
            "$set": {
                "status": "recorded",
                "reply_text": reply_text.strip(),
                "reply_source": reply_source,
                "reply_actor": ctx.email,
                "replied_at": now,
            }
        },
        return_document=ReturnDocument.AFTER,
    )

    _, parse_line_text = _get_extractor()
    match_single_line, _, model_ver, parser_ver = _get_matcher()
    products, aliases, catalog_version = await _load_matching_context(
        db, org_id=ctx.org_id, customer_id=rfq.get("customer_id")
    )

    affected_lines = await db.rfq_lines.find(
        {"_id": {"$in": clar.get("line_ids", [])}, "org_id": ctx.org_id}
    ).to_list(length=500)

    for ln in affected_lines:
        lid = str(ln["_id"])
        lno = int(ln["line_no"])
        extracted_dict = dict(ln.get("extracted") or {})
        update_for_line = (line_updates or {}).get(lid) or (line_updates or {}).get(str(lno))
        combined_text = str(ln["raw_text"])

        if update_for_line:
            extracted_dict.update({k: v for k, v in update_for_line.items() if v is not None})
            combined_text = f"{combined_text} {' '.join(str(v) for v in update_for_line.values() if v)}"
        else:
            snippet = buyer_reply_for_line(reply_text, lno)
            if not snippet:
                continue
            # Parse just the buyer's correction. Parsing the old request first would
            # silently retain the original grade and mistake pack size for quantity.
            correction = parse_line_text(snippet).model_dump()
            for k in ("grade", "material", "standard", "head_style", "finish", "diameter_mm", "length_mm"):
                if correction.get(k) is not None:
                    extracted_dict[k] = correction[k]
            if correction.get("qty") is not None and correction.get("unit") and not re.search(
                r"\b(?:pcs?|pieces?)\s*(?:/|per)\s*(?:box|pack)\b", snippet, re.IGNORECASE
            ):
                extracted_dict["qty"] = correction["qty"]
                extracted_dict["unit"] = correction["unit"]
            combined_text = f"{ln['raw_text']} {snippet}"
            if correction.get("grade"):
                combined_text = replace_grade_options(combined_text, snippet, correction["grade"])
                extracted_dict["description"] = replace_grade_options(
                    str(extracted_dict.get("description") or ln["raw_text"]), snippet, correction["grade"]
                )
            extracted_dict["notes"] = (
                f"{extracted_dict.get('notes') or ''} [Reply: {snippet[:160]}]".strip()
            )

        extracted_model = ExtractedLineFields(**extracted_dict)
        match_res = match_single_line(
            line=extracted_model,
            raw_text=combined_text,
            products=products,
            customer_aliases=aliases,
            ocr_requires_confirmation=bool(ln.get("requires_ocr_confirmation", False)),
        )
        await db.rfq_lines.update_one(
            {"_id": lid, "org_id": ctx.org_id},
            {
                "$set": {
                    "extracted": extracted_dict,
                    "match_state": match_res["match_state"],
                    "candidates": match_res["candidates"],
                    "missing_fields": match_res["missing_fields"],
                    "conflicts": match_res["conflicts"],
                    "normalized_specs": match_res.get("feature_meta", {}),
                    "parser_version": parser_ver,
                    "model_version": model_ver,
                    "catalog_version": catalog_version,
                },
                "$inc": {"lock_version": 1},
            },
        )

    await _refresh_rfq_counts(db, org_id=ctx.org_id, rfq_id=rfq_id)
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="clarification.replied",
        record_type="clarification",
        record_id=clarification_id,
        details={"rfq_id": rfq_id, "reply_source": reply_source},
        request_id=request_id,
    )
    return {"clarification": updated_clar, "rfq": await get_rfq_detail(db, ctx=ctx, rfq_id=rfq_id)}


async def create_quote(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    req: QuoteCreateRequest,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Create Quote + v1 draft revision from RFQ lines (enforcing partial-quote guard)."""
    assert ctx.org_id is not None
    rfq = await db.rfqs.find_one({"_id": req.rfq_id, "org_id": ctx.org_id})
    if not rfq:
        raise QuoteAIError(404, "RFQ_NOT_FOUND", "RFQ not found.")

    org = await db.organizations.find_one({"_id": ctx.org_id})
    if not org:
        raise QuoteAIError(404, "WORKSPACE_NOT_FOUND", "Workspace not found.")

    rfq_lines = (
        await db.rfq_lines.find({"org_id": ctx.org_id, "rfq_id": req.rfq_id})
        .sort("line_no", ASCENDING)
        .to_list(length=2000)
    )
    confirmed_lines = [ln for ln in rfq_lines if ln.get("match_state") == MatchState.CONFIRMED.value]
    excluded_explicit = [ln for ln in rfq_lines if ln.get("match_state") == MatchState.EXCLUDED.value]
    unresolved_lines = [
        ln
        for ln in rfq_lines
        if ln.get("match_state") not in (MatchState.CONFIRMED.value, MatchState.EXCLUDED.value)
    ]

    if unresolved_lines and not req.allow_partial:
        raise QuoteAIError(
            400,
            "UNRESOLVED_LINES",
            "Resolve, confirm, or exclude all RFQ lines before creating a full quotation, or select partial quote with an explicit reason.",
            {"unresolved_line_nos": [int(ln["line_no"]) for ln in unresolved_lines]},
        )

    is_partial = bool(req.allow_partial and (unresolved_lines or excluded_explicit))
    if req.allow_partial and unresolved_lines and not (req.partial_reason and len(req.partial_reason.strip()) >= 5):
        raise QuoteAIError(
            400,
            "PARTIAL_REASON_REQUIRED",
            "An explicit partial_reason (min 5 characters) is required when issuing a partial quote with unresolved lines.",
        )

    if not confirmed_lines:
        raise QuoteAIError(400, "NO_CONFIRMED_LINES", "At least one confirmed RFQ line is required.")

    customer = (
        await db.customers.find_one({"_id": rfq["customer_id"], "org_id": ctx.org_id})
        if rfq.get("customer_id")
        else None
    )
    currency = (req.currency or rfq.get("currency") or org.get("default_currency") or "INR").upper()
    tax_components = [tc.model_dump() for tc in req.tax_components] or list(
        org.get("tax_config") or [{"name": "CGST", "rate_pct": "9.00"}, {"name": "SGST", "rate_pct": "9.00"}]
    )

    line_inputs: list[dict[str, Any]] = []
    for idx, ln in enumerate(confirmed_lines, start=1):
        line_inputs.append(
            {
                "line_no": idx,
                "rfq_line_id": str(ln["_id"]),
                "product_id": ln.get("confirmed_product_id"),
                "sku": ln.get("confirmed_sku"),
                "description": (ln.get("extracted") or {}).get("description") or ln["raw_text"],
                "requested_qty": ln.get("confirmed_qty") or (ln.get("extracted") or {}).get("qty"),
                "requested_unit": ln.get("confirmed_unit") or (ln.get("extracted") or {}).get("unit"),
                "discount_pct": req.discount_pct_default,
            }
        )

    priced = await price_quote_from_db(
        db,
        org_id=ctx.org_id,
        customer_id=rfq.get("customer_id"),
        line_inputs=line_inputs,
        quote_currency=currency,
        tax_components=tax_components,
        charges=[c.model_dump() for c in req.charges],
        is_partial=is_partial,
    )

    excluded_snapshot: list[dict[str, Any]] = []
    for ln in excluded_explicit:
        excluded_snapshot.append(
            {
                "line_no": int(ln["line_no"]),
                "description": (ln.get("extracted") or {}).get("description") or ln["raw_text"],
                "reason": ln.get("exclusion_reason") or "Excluded from quote",
            }
        )
    for ln in unresolved_lines:
        excluded_snapshot.append(
            {
                "line_no": int(ln["line_no"]),
                "description": (ln.get("extracted") or {}).get("description") or ln["raw_text"],
                "reason": req.partial_reason.strip() if req.partial_reason else "Pending clarification",
            }
        )

    now = _utcnow()
    quote_id = f"qte_{uuid.uuid4().hex[:14]}"
    rev_id = f"qrv_{uuid.uuid4().hex[:14]}"
    valid_until = now + timedelta(days=int(org.get("validity_days", 30)))
    terms = req.customer_terms if req.customer_terms is not None else list(org.get("standard_terms") or [])

    quote_doc = {
        "_id": quote_id,
        "org_id": ctx.org_id,
        "rfq_id": req.rfq_id,
        "customer_id": rfq.get("customer_id") or "",
        "quote_number": None,
        "current_version": 1,
        "status": QuoteStatus.DRAFT.value,
        "is_sample": bool(org.get("is_sample", False)),
        "lock_version": 1,
        "created_at": now,
        "updated_at": now,
    }
    rev_doc = {
        "_id": rev_id,
        "org_id": ctx.org_id,
        "quote_id": quote_id,
        "version": 1,
        "status": QuoteStatus.DRAFT.value,
        "currency": currency,
        "valid_until": valid_until,
        "is_partial": is_partial,
        "partial_reason": req.partial_reason.strip() if req.partial_reason else None,
        "excluded_lines": excluded_snapshot,
        "tax_components": tax_components,
        "lines": priced["lines"],
        "charges": priced["charges"],
        "totals": priced["totals"],
        "policy_flags": priced["policy_flags"],
        "approval_records": [],
        "customer_terms": terms,
        "internal_notes": None,
        "submitted_by": None,
        "submitted_at": None,
        "issued_at": None,
        "issued_by": None,
        "pdf_blob_key": None,
        "pdf_sha256": None,
        "xlsx_blob_key": None,
        "lock_version": 1,
        "created_at": now,
    }

    await db.quotes.insert_one(quote_doc)
    await db.quote_revisions.insert_one(rev_doc)
    await db.rfqs.update_one(
        {"_id": req.rfq_id, "org_id": ctx.org_id},
        {"$set": {"status": "quoted"}},
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="quote.created",
        record_type="quote",
        record_id=quote_id,
        version=1,
        details={"rfq_id": req.rfq_id, "is_partial": is_partial, "customer_id": (customer or {}).get("_id")},
        request_id=request_id,
    )
    return await get_quote_detail(db, ctx=ctx, quote_id=quote_id)


async def list_quotes(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    limit: int = 50,
    skip: int = 0,
) -> list[dict[str, Any]]:
    """List tenant quotations with customer names and latest revision summary."""
    assert ctx.org_id is not None
    quotes = (
        await db.quotes.find({"org_id": ctx.org_id})
        .sort("updated_at", DESCENDING)
        .skip(skip)
        .limit(limit)
        .to_list(length=limit)
    )
    qids = [str(q["_id"]) for q in quotes]
    revs = (
        await db.quote_revisions.find({"org_id": ctx.org_id, "quote_id": {"$in": qids}})
        .sort("version", ASCENDING)
        .to_list(length=500)
        if qids
        else []
    )
    revs_by_q: dict[str, list[dict[str, Any]]] = {}
    for rv in revs:
        revs_by_q.setdefault(str(rv["quote_id"]), []).append(rv)

    cust_ids = list({str(q["customer_id"]) for q in quotes if q.get("customer_id")})
    cust_map: dict[str, str] = {}
    if cust_ids:
        custs = await db.customers.find({"org_id": ctx.org_id, "_id": {"$in": cust_ids}}).to_list(
            length=len(cust_ids)
        )
        cust_map = {str(c["_id"]): str(c["name"]) for c in custs}

    out = []
    for q in quotes:
        qid = str(q["_id"])
        rec = {
            **q,
            "customer_name": cust_map.get(str(q.get("customer_id") or "")),
            "revisions": revs_by_q.get(qid, []),
        }
        out.append(scrub_cost_fields(rec, can_view_costs=ctx.can_view_costs()))
    return out


async def get_quote_detail(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    quote_id: str,
) -> dict[str, Any]:
    """Fetch quote and all revisions, omitting internal cost & margin for sales_rep/viewer."""
    assert ctx.org_id is not None
    quote = await db.quotes.find_one({"_id": quote_id, "org_id": ctx.org_id})
    if not quote:
        raise QuoteAIError(404, "QUOTE_NOT_FOUND", "Quote not found.")
    revs = (
        await db.quote_revisions.find({"org_id": ctx.org_id, "quote_id": quote_id})
        .sort("version", ASCENDING)
        .to_list(length=100)
    )
    customer = (
        await db.customers.find_one({"_id": quote["customer_id"], "org_id": ctx.org_id})
        if quote.get("customer_id")
        else None
    )
    payload = {
        **quote,
        "customer_name": (customer or {}).get("name"),
        "revisions": revs,
    }
    return dict(scrub_cost_fields(payload, can_view_costs=ctx.can_view_costs()))


async def _load_quote_and_rev(
    db: AsyncDatabase[dict[str, Any]],
    *,
    org_id: str,
    quote_id: str,
    version: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    quote = await db.quotes.find_one({"_id": quote_id, "org_id": org_id})
    if not quote:
        raise QuoteAIError(404, "QUOTE_NOT_FOUND", "Quote not found.")
    rev = await db.quote_revisions.find_one(
        {"quote_id": quote_id, "org_id": org_id, "version": version}
    )
    if not rev:
        raise QuoteAIError(404, "REVISION_NOT_FOUND", f"Quote revision v{version} not found.")
    return quote, rev


async def update_quote_revision(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    quote_id: str,
    version: int,
    req: QuoteRevisionUpdateRequest,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Update draft revision with optimistic locking or fork v+1 if post-approval/issue."""
    assert ctx.org_id is not None
    quote, rev = await _load_quote_and_rev(
        db, org_id=ctx.org_id, quote_id=quote_id, version=version
    )
    if req.lock_version != int(rev.get("lock_version", 1)):
        raise QuoteAIError(
            409,
            "STALE_VERSION_CONFLICT",
            "Quote revision has been modified concurrently. Reload before editing.",
            {"expected": int(rev.get("lock_version", 1)), "got": req.lock_version},
        )

    is_partial = req.allow_partial if req.allow_partial is not None else bool(rev.get("is_partial"))
    partial_reason = (
        req.partial_reason if req.partial_reason is not None else rev.get("partial_reason")
    )
    tax_components = (
        [tc.model_dump() for tc in req.tax_components]
        if req.tax_components is not None
        else list(rev.get("tax_components") or [])
    )
    charges_input = (
        [c.model_dump() for c in req.charges]
        if req.charges is not None
        else list(rev.get("charges") or [])
    )
    terms = (
        req.customer_terms
        if req.customer_terms is not None
        else list(rev.get("customer_terms") or [])
    )
    valid_until = req.valid_until if req.valid_until is not None else rev.get("valid_until")
    internal_notes = (
        req.internal_notes if req.internal_notes is not None else rev.get("internal_notes")
    )

    if req.lines is not None:
        existing_lines = list(rev.get("lines") or [])
        by_rfq_line_id = {str(x["rfq_line_id"]): x for x in existing_lines if x.get("rfq_line_id")}
        by_product_id = {str(x["product_id"]): x for x in existing_lines if x.get("product_id")}
        by_sku = {str(x["sku"]): x for x in existing_lines if x.get("sku")}
        line_inputs = []
        for idx, ln in enumerate(req.lines, start=1):
            base = (
                (by_rfq_line_id.get(ln.rfq_line_id) if ln.rfq_line_id else None)
                or (by_product_id.get(ln.product_id) if ln.product_id else None)
                or (by_sku.get(ln.sku) if ln.sku else None)
                or (existing_lines[idx - 1] if idx - 1 < len(existing_lines) else {})
            )
            eff_price = ln.unit_price
            if eff_price is None and base.get("price_source") == "manual_override":
                eff_price = base.get("unit_price")
            line_inputs.append(
                {
                    "line_no": idx,
                    "rfq_line_id": ln.rfq_line_id if ln.rfq_line_id is not None else base.get("rfq_line_id"),
                    "product_id": ln.product_id if ln.product_id is not None else base.get("product_id"),
                    "sku": ln.sku if ln.sku is not None else base.get("sku", ""),
                    "description": ln.description if ln.description is not None else base.get("description", ""),
                    "requested_qty": ln.requested_qty if ln.requested_qty is not None else base.get("requested_qty", "1"),
                    "quoted_qty": ln.quoted_qty if ln.quoted_qty is not None else base.get("quoted_qty", base.get("requested_qty", "1")),
                    "selling_unit": ln.selling_unit if ln.selling_unit is not None else base.get("selling_unit", "pcs"),
                    "unit_price": eff_price,
                    "discount_pct": ln.discount_pct if ln.discount_pct is not None else base.get("discount_pct", "0.00"),
                    "lead_time_note": ln.lead_time_note if ln.lead_time_note is not None else base.get("lead_time_note"),
                    "qty_change_confirmed": (
                        ln.qty_change_confirmed
                        if ln.qty_change_confirmed is not None
                        else bool(base.get("qty_change_confirmed", False))
                    ),
                }
            )
    else:
        line_inputs = [
            {
                "line_no": ln["line_no"],
                "rfq_line_id": ln.get("rfq_line_id"),
                "product_id": ln.get("product_id"),
                "sku": ln["sku"],
                "description": ln["description"],
                "requested_qty": ln["requested_qty"],
                "quoted_qty": ln["quoted_qty"],
                "selling_unit": ln["selling_unit"],
                "unit_price": ln["unit_price"] if ln.get("price_source") == "manual_override" else None,
                "discount_pct": ln.get("discount_pct", "0.00"),
                "lead_time_note": ln.get("lead_time_note"),
                "qty_change_confirmed": ln.get("qty_change_confirmed", False),
            }
            for ln in rev.get("lines", [])
        ]

    priced = await price_quote_from_db(
        db,
        org_id=ctx.org_id,
        customer_id=quote.get("customer_id"),
        line_inputs=line_inputs,
        quote_currency=str(rev["currency"]),
        tax_components=tax_components,
        charges=charges_input,
        is_partial=is_partial,
    )

    now = _utcnow()
    cur_status = str(rev["status"])
    # Material change after approval or issue MUST create revision v+1 keeping v intact
    if cur_status in (
        QuoteStatus.APPROVED.value,
        QuoteStatus.ISSUED.value,
        QuoteStatus.ACCEPTED.value,
        QuoteStatus.DECLINED.value,
        QuoteStatus.EXPIRED.value,
    ):
        all_revs = await db.quote_revisions.find(
            {"quote_id": quote_id, "org_id": ctx.org_id}
        ).to_list(length=200)
        new_version = max(int(r["version"]) for r in all_revs) + 1
        fork_flags = list(priced["policy_flags"])
        if not any(f.get("code") == "POST_APPROVAL_REVISION" for f in fork_flags):
            fork_flags.append(
                {
                    "code": "POST_APPROVAL_REVISION",
                    "severity": "approval_required",
                    "message": (
                        f"Revision v{new_version} was forked after v{version} ({cur_status}) "
                        "and requires review and approval before issuing."
                    ),
                }
            )
        new_rev = {
            "_id": f"qrv_{uuid.uuid4().hex[:14]}",
            "org_id": ctx.org_id,
            "quote_id": quote_id,
            "version": new_version,
            "status": QuoteStatus.DRAFT.value,
            "currency": rev["currency"],
            "valid_until": valid_until,
            "is_partial": is_partial,
            "partial_reason": partial_reason,
            "excluded_lines": list(rev.get("excluded_lines") or []),
            "tax_components": tax_components,
            "lines": priced["lines"],
            "charges": priced["charges"],
            "totals": priced["totals"],
            "policy_flags": fork_flags,
            "approval_records": [],
            "customer_terms": terms,
            "internal_notes": internal_notes,
            "submitted_by": None,
            "submitted_at": None,
            "issued_at": None,
            "issued_by": None,
            "pdf_blob_key": None,
            "pdf_sha256": None,
            "xlsx_blob_key": None,
            "lock_version": 1,
            "created_at": now,
        }
        await db.quote_revisions.insert_one(new_rev)
        await db.quotes.update_one(
            {"_id": quote_id, "org_id": ctx.org_id},
            {
                "$set": {
                    "current_version": new_version,
                    "status": QuoteStatus.DRAFT.value,
                    "updated_at": now,
                },
                "$inc": {"lock_version": 1},
            },
        )
        await record_audit_event(
            db,
            org_id=ctx.org_id,
            actor_id=ctx.user_id,
            actor_email=ctx.email,
            action="quote_revision.forked",
            record_type="quote",
            record_id=quote_id,
            version=new_version,
            details={"from_version": version, "reason": "Material edit after approval/issue"},
            request_id=request_id,
        )
        return await get_quote_detail(db, ctx=ctx, quote_id=quote_id)

    updated = await db.quote_revisions.find_one_and_update(
        {"_id": rev["_id"], "org_id": ctx.org_id, "lock_version": req.lock_version},
        {
            "$set": {
                "status": QuoteStatus.DRAFT.value,
                "valid_until": valid_until,
                "is_partial": is_partial,
                "partial_reason": partial_reason,
                "tax_components": tax_components,
                "lines": priced["lines"],
                "charges": priced["charges"],
                "totals": priced["totals"],
                "policy_flags": priced["policy_flags"],
                "customer_terms": terms,
                "internal_notes": internal_notes,
            },
            "$inc": {"lock_version": 1},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise QuoteAIError(409, "STALE_VERSION_CONFLICT", "Quote revision modified concurrently.")

    await db.quotes.update_one(
        {"_id": quote_id, "org_id": ctx.org_id},
        {"$set": {"status": QuoteStatus.DRAFT.value, "updated_at": now}, "$inc": {"lock_version": 1}},
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="quote_revision.updated",
        record_type="quote",
        record_id=quote_id,
        version=version,
        details={"grand_total": priced["totals"]["grand_total"]},
        request_id=request_id,
    )
    return await get_quote_detail(db, ctx=ctx, quote_id=quote_id)


def _assert_no_blocking_flags(rev: dict[str, Any]) -> None:
    blocks = [
        f
        for f in (rev.get("policy_flags") or [])
        if f.get("severity") == "blocking" or f.get("code") in BLOCKING_FLAG_CODES
    ]
    if blocks:
        raise QuoteAIError(
            400,
            "QUOTE_BLOCKED",
            blocks[0].get("message") or "Quotation has blocking pricing or MOQ issues.",
            {"blocking_flags": blocks},
        )


def _requires_approval(rev: dict[str, Any]) -> bool:
    if rev.get("is_partial"):
        return True
    return any(f.get("severity") == "approval_required" for f in (rev.get("policy_flags") or []))


async def submit_quote_revision(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    quote_id: str,
    version: int,
    lock_version: int | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Submit draft or changes_requested revision for approval review."""
    assert ctx.org_id is not None
    _, rev = await _load_quote_and_rev(db, org_id=ctx.org_id, quote_id=quote_id, version=version)
    expected_lv = int(rev.get("lock_version", 1))
    if lock_version is not None and lock_version != expected_lv:
        raise QuoteAIError(
            409,
            "STALE_VERSION_CONFLICT",
            "Quote revision was modified concurrently. Reload before submitting.",
            {"expected": expected_lv, "got": lock_version},
        )
    if rev["status"] not in (QuoteStatus.DRAFT.value, QuoteStatus.CHANGES_REQUESTED.value):
        raise QuoteAIError(
            409,
            "INVALID_STATE_TRANSITION",
            f"Cannot submit revision in status '{rev['status']}'.",
        )
    _assert_no_blocking_flags(rev)

    next_status = (
        QuoteStatus.REVIEW_REQUIRED.value
        if _requires_approval(rev)
        else QuoteStatus.SUBMITTED.value
    )
    now = _utcnow()
    updated = await db.quote_revisions.find_one_and_update(
        {"_id": rev["_id"], "lock_version": expected_lv, "status": rev["status"]},
        {
            "$set": {
                "status": next_status,
                "submitted_by": ctx.user_id,
                "submitted_at": now,
            },
            "$inc": {"lock_version": 1},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise QuoteAIError(409, "STALE_VERSION_CONFLICT", "Quote revision changed concurrently.")
    await db.quotes.update_one(
        {"_id": quote_id, "org_id": ctx.org_id},
        {"$set": {"status": next_status, "updated_at": now}},
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="quote_revision.submitted",
        record_type="quote",
        record_id=quote_id,
        version=version,
        details={"status": next_status},
        request_id=request_id,
    )
    return await get_quote_detail(db, ctx=ctx, quote_id=quote_id)


async def approve_quote_revision(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    quote_id: str,
    version: int,
    comment: str | None = None,
    lock_version: int | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Approve quote revision enforcing solo vs two-person approver policy."""
    assert ctx.org_id is not None
    org = await db.organizations.find_one({"_id": ctx.org_id})
    policy = ApprovalPolicy(**((org or {}).get("approval_policy") or {}))
    _, rev = await _load_quote_and_rev(db, org_id=ctx.org_id, quote_id=quote_id, version=version)
    expected_lv = int(rev.get("lock_version", 1))
    if lock_version is not None and lock_version != expected_lv:
        raise QuoteAIError(
            409,
            "STALE_VERSION_CONFLICT",
            "Quote revision was modified concurrently. Reload before approving.",
            {"expected": expected_lv, "got": lock_version},
        )

    if rev["status"] not in (
        QuoteStatus.DRAFT.value,
        QuoteStatus.REVIEW_REQUIRED.value,
        QuoteStatus.SUBMITTED.value,
    ):
        raise QuoteAIError(
            409,
            "INVALID_STATE_TRANSITION",
            f"Cannot approve revision in status '{rev['status']}'.",
        )
    _assert_no_blocking_flags(rev)

    is_self = rev.get("submitted_by") == ctx.user_id
    if is_self and (policy.require_distinct_approver or not policy.solo_self_approve_allowed):
        raise QuoteAIError(
            403,
            "DISTINCT_APPROVER_REQUIRED",
            "Workspace policy requires an approver other than the submitter.",
        )

    now = _utcnow()
    record = {
        "action": "approved",
        "actor_id": ctx.user_id,
        "actor_email": ctx.email,
        "comment": comment,
        "timestamp": now.isoformat(),
        "self_approved": is_self,
    }
    updated = await db.quote_revisions.find_one_and_update(
        {"_id": rev["_id"], "lock_version": expected_lv, "status": rev["status"]},
        {
            "$set": {"status": QuoteStatus.APPROVED.value},
            "$push": {"approval_records": record},
            "$inc": {"lock_version": 1},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise QuoteAIError(409, "STALE_VERSION_CONFLICT", "Quote revision changed concurrently.")
    await db.quotes.update_one(
        {"_id": quote_id, "org_id": ctx.org_id},
        {"$set": {"status": QuoteStatus.APPROVED.value, "updated_at": now}},
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="quote_revision.approved",
        record_type="quote",
        record_id=quote_id,
        version=version,
        details={"self_approved": is_self, "comment": comment},
        request_id=request_id,
    )
    return await get_quote_detail(db, ctx=ctx, quote_id=quote_id)


async def request_changes_quote_revision(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    quote_id: str,
    version: int,
    comment: str,
    lock_version: int | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Return submitted/review_required quote revision back to changes_requested."""
    assert ctx.org_id is not None
    if not comment.strip():
        raise QuoteAIError(400, "COMMENT_REQUIRED", "Provide feedback explaining requested changes.")
    _, rev = await _load_quote_and_rev(db, org_id=ctx.org_id, quote_id=quote_id, version=version)
    expected_lv = int(rev.get("lock_version", 1))
    if lock_version is not None and lock_version != expected_lv:
        raise QuoteAIError(
            409,
            "STALE_VERSION_CONFLICT",
            "Quote revision was modified concurrently.",
            {"expected": expected_lv, "got": lock_version},
        )
    if rev["status"] not in (QuoteStatus.REVIEW_REQUIRED.value, QuoteStatus.SUBMITTED.value):
        raise QuoteAIError(
            409,
            "INVALID_STATE_TRANSITION",
            f"Cannot request changes in status '{rev['status']}'.",
        )

    now = _utcnow()
    record = {
        "action": "changes_requested",
        "actor_id": ctx.user_id,
        "actor_email": ctx.email,
        "comment": comment.strip(),
        "timestamp": now.isoformat(),
        "self_approved": False,
    }
    updated = await db.quote_revisions.find_one_and_update(
        {"_id": rev["_id"], "lock_version": expected_lv, "status": rev["status"]},
        {
            "$set": {"status": QuoteStatus.CHANGES_REQUESTED.value},
            "$push": {"approval_records": record},
            "$inc": {"lock_version": 1},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise QuoteAIError(409, "STALE_VERSION_CONFLICT", "Quote revision changed concurrently.")
    await db.quotes.update_one(
        {"_id": quote_id, "org_id": ctx.org_id},
        {"$set": {"status": QuoteStatus.CHANGES_REQUESTED.value, "updated_at": now}},
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="quote_revision.changes_requested",
        record_type="quote",
        record_id=quote_id,
        version=version,
        details={"comment": comment.strip()},
        request_id=request_id,
    )
    return await get_quote_detail(db, ctx=ctx, quote_id=quote_id)


async def issue_quote_revision(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    quote_id: str,
    version: int,
    lock_version: int | None = None,
    idempotency_key: str | None = None,
    request_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Atomically issue quote revision, generate quote_number & immutable PDF/XLSX."""
    assert ctx.org_id is not None
    existing_idem = await check_idempotency(
        db, org_id=ctx.org_id, scope=f"quote.issue:{quote_id}:{version}", key=idempotency_key
    )
    if existing_idem:
        return dict(scrub_cost_fields(existing_idem["response_body"], can_view_costs=ctx.can_view_costs()))

    quote, rev = await _load_quote_and_rev(db, org_id=ctx.org_id, quote_id=quote_id, version=version)
    expected_lv = int(rev.get("lock_version", 1))
    if lock_version is not None and lock_version != expected_lv:
        raise QuoteAIError(
            409,
            "STALE_VERSION_CONFLICT",
            "Quote revision was modified concurrently. Reload before issuing.",
            {"expected": expected_lv, "got": lock_version},
        )

    cur_status = str(rev["status"])
    if cur_status == QuoteStatus.ISSUED.value:
        return await get_quote_detail(db, ctx=ctx, quote_id=quote_id)

    if int(quote.get("current_version", version)) != version:
        raise QuoteAIError(
            409,
            "REVISION_SUPERSEDED",
            f"Revision v{version} has been superseded by v{quote['current_version']} after a material change; obtain approval on the latest revision before issuing.",
        )

    now = _utcnow()
    valid_until = _as_aware_utc(rev.get("valid_until"))
    if valid_until and valid_until < now:
        await db.quote_revisions.update_one(
            {"_id": rev["_id"]}, {"$set": {"status": QuoteStatus.EXPIRED.value}}
        )
        await db.quotes.update_one(
            {"_id": quote_id, "org_id": ctx.org_id},
            {"$set": {"status": QuoteStatus.EXPIRED.value, "updated_at": now}},
        )
        raise QuoteAIError(
            400,
            "QUOTE_EXPIRED",
            "Quotation validity has expired. Renew validity and obtain approval before issuing.",
        )

    _assert_no_blocking_flags(rev)

    # Re-evaluate live catalog prices, expiry, and policy thresholds before issuing
    recheck_inputs = [
        {
            "line_no": ln["line_no"],
            "rfq_line_id": ln.get("rfq_line_id"),
            "product_id": ln.get("product_id"),
            "sku": ln["sku"],
            "description": ln["description"],
            "requested_qty": ln["requested_qty"],
            "quoted_qty": ln["quoted_qty"],
            "selling_unit": ln["selling_unit"],
            "unit_price": ln["unit_price"] if ln.get("price_source") == "manual_override" else None,
            "discount_pct": ln.get("discount_pct", "0.00"),
            "lead_time_note": ln.get("lead_time_note"),
            "qty_change_confirmed": ln.get("qty_change_confirmed", False),
        }
        for ln in rev.get("lines", [])
    ]
    recheck = await price_quote_from_db(
        db,
        org_id=ctx.org_id,
        customer_id=quote.get("customer_id"),
        line_inputs=recheck_inputs,
        quote_currency=str(rev["currency"]),
        tax_components=list(rev.get("tax_components") or []),
        charges=list(rev.get("charges") or []),
        is_partial=bool(rev.get("is_partial")),
    )
    _assert_no_blocking_flags(recheck)

    prev_total = (rev.get("totals") or {}).get("grand_total")
    new_total = (recheck.get("totals") or {}).get("grand_total")
    prev_approval_codes = {
        f.get("code") for f in (rev.get("policy_flags") or []) if f.get("severity") == "approval_required"
    }
    new_approval_codes = {
        f.get("code") for f in (recheck.get("policy_flags") or []) if f.get("severity") == "approval_required"
    }
    if cur_status == QuoteStatus.APPROVED.value and (
        (prev_total is not None and new_total != prev_total)
        or bool(new_approval_codes - prev_approval_codes)
    ):
        raise QuoteAIError(
            409,
            "MATERIAL_CHANGE_REQUIRES_APPROVAL",
            "Catalog pricing or approval policy changed materially since approval; create a new revision and re-approve before issuing.",
        )

    needs_approval = _requires_approval(rev) or _requires_approval(recheck)

    if Role.OWNER not in ctx.roles and Role.APPROVER not in ctx.roles:
        # sales_rep can only issue after explicit approval
        if cur_status != QuoteStatus.APPROVED.value:
            raise QuoteAIError(
                403,
                "APPROVAL_REQUIRED",
                "Sales reps may only issue a quotation after it has been approved.",
            )
    else:
        if cur_status not in (
            QuoteStatus.APPROVED.value,
            QuoteStatus.REVIEW_REQUIRED.value,
            QuoteStatus.DRAFT.value,
            QuoteStatus.SUBMITTED.value,
        ):
            raise QuoteAIError(
                409,
                "INVALID_STATE_TRANSITION",
                f"Cannot issue revision in status '{cur_status}'.",
            )
        if cur_status == QuoteStatus.REVIEW_REQUIRED.value or (
            needs_approval and cur_status != QuoteStatus.APPROVED.value
        ):
            raise QuoteAIError(
                400,
                "APPROVAL_REQUIRED",
                "Policy flags or partial quotation require explicit approval before issuing.",
            )

    org = await db.organizations.find_one({"_id": ctx.org_id})
    if not org:
        raise QuoteAIError(404, "WORKSPACE_NOT_FOUND", "Workspace not found.")
    customer = (
        await db.customers.find_one({"_id": quote["customer_id"], "org_id": ctx.org_id})
        if quote.get("customer_id")
        else None
    )

    cfg = settings or get_settings()
    storage = PrivateStorage(cfg)
    logo_bytes: bytes | None = None
    if org.get("logo_blob_key"):
        try:
            logo_bytes = await storage.get_bytes(str(org["logo_blob_key"]))
        except (QuoteAIError, OSError):
            logo_bytes = None

    now = _utcnow()
    try:
        async with mongo_transaction(cfg) as session:
            claimed = await db.quote_revisions.find_one_and_update(
                {
                    "_id": rev["_id"],
                    "org_id": ctx.org_id,
                    "status": cur_status,
                    "lock_version": expected_lv,
                },
                {
                    "$set": {
                        "status": QuoteStatus.ISSUED.value,
                        "issued_at": now,
                        "issued_by": ctx.email,
                    },
                    "$inc": {"lock_version": 1},
                },
                return_document=ReturnDocument.AFTER,
                session=session,
            )
            if not claimed:
                raise QuoteAIError(
                    409,
                    "STALE_VERSION_CONFLICT",
                    "Quote revision was modified or issued concurrently. Reload latest state.",
                )

            quote_number = quote.get("quote_number")
            if not quote_number:
                prefix = str(org.get("quote_prefix") or "QAI")
                seq = await next_sequence(db, f"{ctx.org_id}:quote:{prefix}", session=session)
                quote_number = f"{prefix}-{seq:04d}"

            # Mark any previously active/approved/issued prior revisions superseded
            await db.quote_revisions.update_many(
                {
                    "quote_id": quote_id,
                    "org_id": ctx.org_id,
                    "version": {"$lt": version},
                    "status": {
                        "$in": [
                            QuoteStatus.ISSUED.value,
                            QuoteStatus.APPROVED.value,
                            QuoteStatus.REVIEW_REQUIRED.value,
                            QuoteStatus.SUBMITTED.value,
                            QuoteStatus.DRAFT.value,
                        ]
                    },
                },
                {"$set": {"status": QuoteStatus.SUPERSEDED.value}},
                session=session,
            )

            frozen_quote = {**quote, "quote_number": quote_number, "status": QuoteStatus.ISSUED.value}
            frozen_rev = {
                **claimed,
                "status": QuoteStatus.ISSUED.value,
                "issued_at": now,
                "issued_by": ctx.email,
            }

            pdf_bytes = generate_quote_pdf(
                workspace=org,
                customer=customer,
                quote=frozen_quote,
                revision=frozen_rev,
                logo_bytes=logo_bytes,
            )
            xlsx_bytes = generate_quote_xlsx(
                workspace=org,
                customer=customer,
                quote=frozen_quote,
                revision=frozen_rev,
            )
            pdf_sha = sha256_bytes(pdf_bytes)
            pdf_key = await storage.put_bytes(
                f"{ctx.org_id}/quotes/{quote_id}/v{version}.pdf", pdf_bytes, "application/pdf"
            )
            xlsx_key = await storage.put_bytes(
                f"{ctx.org_id}/quotes/{quote_id}/v{version}.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

            await db.quote_revisions.update_one(
                {"_id": rev["_id"]},
                {
                    "$set": {
                        "pdf_blob_key": pdf_key,
                        "pdf_sha256": pdf_sha,
                        "xlsx_blob_key": xlsx_key,
                    }
                },
                session=session,
            )
            await db.quotes.update_one(
                {"_id": quote_id, "org_id": ctx.org_id},
                {
                    "$set": {
                        "quote_number": quote_number,
                        "current_version": version,
                        "status": QuoteStatus.ISSUED.value,
                        "updated_at": now,
                    },
                    "$inc": {"lock_version": 1},
                },
                session=session,
            )
            await record_audit_event(
                db,
                org_id=ctx.org_id,
                actor_id=ctx.user_id,
                actor_email=ctx.email,
                action="quote.issued",
                record_type="quote",
                record_id=quote_id,
                version=version,
                details={"quote_number": quote_number, "pdf_sha256": pdf_sha},
                request_id=request_id,
                session=session,
            )
    except OperationFailure as exc:
        if exc.code == 112 or exc.has_error_label("TransientTransactionError"):
            raise QuoteAIError(
                409,
                "STALE_VERSION_CONFLICT",
                "Quote revision was modified or issued concurrently. Reload latest state.",
            ) from exc
        raise

    result = await get_quote_detail(db, ctx=ctx, quote_id=quote_id)
    await save_idempotency(
        db,
        org_id=ctx.org_id,
        scope=f"quote.issue:{quote_id}:{version}",
        key=idempotency_key,
        status_code=200,
        body=result,
    )
    return result


async def _set_quote_outcome(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    quote_id: str,
    version: int,
    target_status: QuoteStatus,
    note: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    _, rev = await _load_quote_and_rev(db, org_id=ctx.org_id, quote_id=quote_id, version=version)
    if rev["status"] != QuoteStatus.ISSUED.value:
        raise QuoteAIError(
            409,
            "INVALID_STATE_TRANSITION",
            f"Only issued quotations can be marked {target_status.value}.",
        )
    now = _utcnow()
    valid_until = _as_aware_utc(rev.get("valid_until"))
    if target_status == QuoteStatus.ACCEPTED and valid_until and valid_until < now:
        await db.quote_revisions.update_one(
            {"_id": rev["_id"]}, {"$set": {"status": QuoteStatus.EXPIRED.value}}
        )
        await db.quotes.update_one(
            {"_id": quote_id, "org_id": ctx.org_id},
            {"$set": {"status": QuoteStatus.EXPIRED.value, "updated_at": now}},
        )
        raise QuoteAIError(400, "QUOTE_EXPIRED", "Quotation validity has expired.")

    await db.quote_revisions.update_one(
        {"_id": rev["_id"]},
        {
            "$set": {"status": target_status.value},
            "$push": {
                "approval_records": {
                    "action": target_status.value,
                    "actor_id": ctx.user_id,
                    "actor_email": ctx.email,
                    "comment": note,
                    "timestamp": now.isoformat(),
                    "self_approved": False,
                }
            },
            "$inc": {"lock_version": 1},
        },
    )
    await db.quotes.update_one(
        {"_id": quote_id, "org_id": ctx.org_id},
        {"$set": {"status": target_status.value, "updated_at": now}},
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action=f"quote.{target_status.value}",
        record_type="quote",
        record_id=quote_id,
        version=version,
        details={"note": note},
        request_id=request_id,
    )
    return await get_quote_detail(db, ctx=ctx, quote_id=quote_id)


async def accept_quote_revision(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    quote_id: str,
    version: int,
    note: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    return await _set_quote_outcome(
        db,
        ctx=ctx,
        quote_id=quote_id,
        version=version,
        target_status=QuoteStatus.ACCEPTED,
        note=note,
        request_id=request_id,
    )


async def decline_quote_revision(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    quote_id: str,
    version: int,
    note: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    return await _set_quote_outcome(
        db,
        ctx=ctx,
        quote_id=quote_id,
        version=version,
        target_status=QuoteStatus.DECLINED,
        note=note,
        request_id=request_id,
    )


async def create_quote_revision(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    quote_id: str,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Create a fresh draft revision v+1 cloned from the latest revision with renewed validity."""
    assert ctx.org_id is not None
    quote = await db.quotes.find_one({"_id": quote_id, "org_id": ctx.org_id})
    if not quote:
        raise QuoteAIError(404, "QUOTE_NOT_FOUND", "Quote not found.")
    all_revs = (
        await db.quote_revisions.find({"quote_id": quote_id, "org_id": ctx.org_id})
        .sort("version", DESCENDING)
        .to_list(length=200)
    )
    if not all_revs:
        raise QuoteAIError(404, "REVISION_NOT_FOUND", "No base revision found.")
    latest = all_revs[0]
    new_version = int(latest["version"]) + 1
    org = await db.organizations.find_one({"_id": ctx.org_id})
    validity_days = int((org or {}).get("validity_days", 30))
    now = _utcnow()
    reprice_inputs = [
        {
            "line_no": ln["line_no"],
            "rfq_line_id": ln.get("rfq_line_id"),
            "product_id": ln.get("product_id"),
            "sku": ln["sku"],
            "description": ln["description"],
            "requested_qty": ln["requested_qty"],
            "quoted_qty": ln["quoted_qty"],
            "selling_unit": ln["selling_unit"],
            "unit_price": ln["unit_price"] if ln.get("price_source") == "manual_override" else None,
            "discount_pct": ln.get("discount_pct", "0.00"),
            "lead_time_note": ln.get("lead_time_note"),
            "qty_change_confirmed": ln.get("qty_change_confirmed", False),
        }
        for ln in (latest.get("lines") or [])
    ]
    repriced = await price_quote_from_db(
        db,
        org_id=ctx.org_id,
        customer_id=quote.get("customer_id"),
        line_inputs=reprice_inputs,
        quote_currency=str(latest["currency"]),
        tax_components=list(latest.get("tax_components") or []),
        charges=list(latest.get("charges") or []),
        is_partial=bool(latest.get("is_partial")),
    )
    new_rev = {
        "_id": f"qrv_{uuid.uuid4().hex[:14]}",
        "org_id": ctx.org_id,
        "quote_id": quote_id,
        "version": new_version,
        "status": QuoteStatus.DRAFT.value,
        "currency": latest["currency"],
        "valid_until": now + timedelta(days=validity_days),
        "is_partial": bool(latest.get("is_partial")),
        "partial_reason": latest.get("partial_reason"),
        "excluded_lines": list(latest.get("excluded_lines") or []),
        "tax_components": list(latest.get("tax_components") or []),
        "lines": repriced["lines"],
        "charges": repriced["charges"],
        "totals": repriced["totals"],
        "policy_flags": repriced["policy_flags"],
        "approval_records": [],
        "customer_terms": list(latest.get("customer_terms") or []),
        "internal_notes": latest.get("internal_notes"),
        "submitted_by": None,
        "submitted_at": None,
        "issued_at": None,
        "issued_by": None,
        "pdf_blob_key": None,
        "pdf_sha256": None,
        "xlsx_blob_key": None,
        "lock_version": 1,
        "created_at": now,
    }
    await db.quote_revisions.insert_one(new_rev)
    await db.quotes.update_one(
        {"_id": quote_id, "org_id": ctx.org_id},
        {
            "$set": {
                "current_version": new_version,
                "status": QuoteStatus.DRAFT.value,
                "updated_at": now,
            },
            "$inc": {"lock_version": 1},
        },
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="quote_revision.created",
        record_type="quote",
        record_id=quote_id,
        version=new_version,
        details={"from_version": int(latest["version"])},
        request_id=request_id,
    )
    return await get_quote_detail(db, ctx=ctx, quote_id=quote_id)
