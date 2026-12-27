"""Catalog products, CSV/XLSX imports, units, stock snapshots, and price books routes."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from backend.app.api.v1.deps import CatalogCtxDep, DbDep, SettingsDep, WorkspaceCtxDep
from backend.app.core.audit import record_audit_event
from backend.app.core.db import mongo_transaction
from backend.app.core.decimals import fmt_money_str, fmt_qty_str, to_decimal
from backend.app.core.errors import QuoteAIError
from backend.app.models.schemas import CatalogProductCreate, DecimalStr
from backend.app.services.pricing.calculator import scrub_cost_fields

router = APIRouter(tags=["catalog"])


class ProductPatchBody(BaseModel):
    lock_version: int | None = None
    mpn: str | None = None
    brand: str | None = None
    name: str | None = None
    description: str | None = None
    standard: str | None = None
    material: str | None = None
    grade: str | None = None
    dimensions: dict[str, Any] | None = None
    thread: str | None = None
    finish: str | None = None
    head_style: str | None = None
    selling_unit: str | None = None
    unit_conversions: dict[str, DecimalStr] | None = None
    moq: DecimalStr | None = None
    pack_multiple: DecimalStr | None = None
    cost: DecimalStr | None = None
    standard_price: DecimalStr | None = None
    currency: str | None = None
    active: bool | None = None
    attributes: dict[str, Any] | None = None


class ImportCommitBody(BaseModel):
    batch_id: str


class StockSnapshotBody(BaseModel):
    product_id: str | None = None
    sku: str | None = None
    location: str = "Main Warehouse"
    on_hand: DecimalStr
    reserved: DecimalStr = "0"
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    source: str = "manual"
    captured_at: datetime | None = None


class PriceRuleBody(BaseModel):
    product_id: str | None = None
    sku: str
    min_qty: DecimalStr = "1"
    unit_price: DecimalStr
    currency: str | None = None


class PriceBookCreateBody(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    kind: str = Field(pattern="^(customer_agreement|price_book|standard)$")
    customer_id: str | None = None
    currency: str = "INR"
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    active: bool = True
    reference_code: str | None = None
    rules: list[PriceRuleBody] = Field(default_factory=list)


def _get_importer() -> Any:
    from backend.app.services.catalog import importer

    return importer


@router.get("/products")
async def list_products(
    ctx: WorkspaceCtxDep,
    db: DbDep,
    q: Annotated[str | None, Query()] = None,
    family: Annotated[str | None, Query()] = None,
    active: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    skip: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    query: dict[str, Any] = {"org_id": ctx.org_id}
    if family:
        query["family"] = family
    if active is not None:
        query["active"] = active
    if q and q.strip():
        escaped = q.strip()
        query["$or"] = [
            {"sku": {"$regex": escaped, "$options": "i"}},
            {"mpn": {"$regex": escaped, "$options": "i"}},
            {"name": {"$regex": escaped, "$options": "i"}},
            {"description": {"$regex": escaped, "$options": "i"}},
        ]

    products = (
        await db.products.find(query)
        .sort("sku", ASCENDING)
        .skip(skip)
        .limit(limit)
        .to_list(length=limit)
    )
    pids = [str(p["_id"]) for p in products]
    snaps = (
        await db.stock_snapshots.find({"org_id": ctx.org_id, "product_id": {"$in": pids}})
        .sort("captured_at", DESCENDING)
        .to_list(length=2000)
        if pids
        else []
    )
    latest_snap: dict[str, dict[str, Any]] = {}
    for s in snaps:
        pid = str(s["product_id"])
        if pid not in latest_snap:
            latest_snap[pid] = s

    enriched = []
    for p in products:
        snap = latest_snap.get(str(p["_id"]))
        item = {
            **p,
            "available_to_promise": snap.get("available_to_promise") if snap else None,
            "stock_location": snap.get("location") if snap else None,
            "stock_captured_at": snap.get("captured_at") if snap else None,
        }
        enriched.append(scrub_cost_fields(item, can_view_costs=ctx.can_view_costs()))
    return {"products": enriched}


@router.post("/products", status_code=201)
async def create_product(
    payload: CatalogProductCreate,
    request: Request,
    ctx: CatalogCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    sku_exact = payload.sku.strip()
    if not sku_exact:
        raise QuoteAIError(400, "INVALID_SKU", "SKU cannot be blank.")

    now = datetime.now(UTC)
    pid = f"prd_{uuid.uuid4().hex[:14]}"
    doc = {
        "_id": pid,
        "org_id": ctx.org_id,
        "sku": sku_exact,
        "mpn": payload.mpn,
        "brand": payload.brand,
        "name": payload.name.strip(),
        "description": payload.description,
        "family": payload.family.value,
        "standard": payload.standard,
        "material": payload.material,
        "grade": payload.grade,
        "dimensions": payload.dimensions,
        "thread": payload.thread,
        "finish": payload.finish,
        "head_style": payload.head_style,
        "selling_unit": payload.selling_unit.strip(),
        "unit_conversions": payload.unit_conversions,
        "moq": fmt_qty_str(to_decimal(payload.moq, field_name="moq")),
        "pack_multiple": fmt_qty_str(to_decimal(payload.pack_multiple, field_name="pack_multiple")),
        "cost": (
            fmt_money_str(to_decimal(payload.cost, field_name="cost"))
            if payload.cost is not None
            else None
        ),
        "standard_price": (
            fmt_money_str(to_decimal(payload.standard_price, field_name="standard_price"))
            if payload.standard_price is not None
            else None
        ),
        "currency": payload.currency.strip().upper(),
        "active": payload.active,
        "attributes": payload.attributes,
        "catalog_version": 1,
        "lock_version": 1,
        "updated_at": now,
    }
    try:
        await db.products.insert_one(doc)
    except DuplicateKeyError as exc:
        raise QuoteAIError(409, "SKU_EXISTS", f"SKU '{sku_exact}' already exists.") from exc

    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="product.created",
        record_type="product",
        record_id=pid,
        details={"sku": sku_exact},
        request_id=getattr(request.state, "request_id", None),
    )
    return {"product": doc}


@router.patch("/products/{product_id}")
async def update_product(
    product_id: str,
    payload: ProductPatchBody,
    request: Request,
    ctx: CatalogCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    patch = payload.model_dump(exclude_none=True, exclude={"lock_version"})
    if "cost" in patch:
        patch["cost"] = fmt_money_str(to_decimal(patch["cost"], field_name="cost"))
    if "standard_price" in patch:
        patch["standard_price"] = fmt_money_str(
            to_decimal(patch["standard_price"], field_name="standard_price")
        )
    if "moq" in patch:
        patch["moq"] = fmt_qty_str(to_decimal(patch["moq"], field_name="moq"))
    if "pack_multiple" in patch:
        patch["pack_multiple"] = fmt_qty_str(
            to_decimal(patch["pack_multiple"], field_name="pack_multiple")
        )
    if "currency" in patch:
        patch["currency"] = str(patch["currency"]).strip().upper()
    patch["updated_at"] = datetime.now(UTC)

    query: dict[str, Any] = {"_id": product_id, "org_id": ctx.org_id}
    if payload.lock_version is not None:
        query["lock_version"] = payload.lock_version

    updated = await db.products.find_one_and_update(
        query,
        {"$set": patch, "$inc": {"lock_version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        existing = await db.products.find_one({"_id": product_id, "org_id": ctx.org_id})
        if existing:
            raise QuoteAIError(409, "STALE_VERSION_CONFLICT", "Product modified concurrently.")
        raise QuoteAIError(404, "PRODUCT_NOT_FOUND", "Product not found.")

    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="product.updated",
        record_type="product",
        record_id=product_id,
        details={"updated_fields": sorted(patch.keys())},
        request_id=getattr(request.state, "request_id", None),
    )
    return {"product": updated}


@router.get("/products/template")
async def download_template(
    _ctx: CatalogCtxDep,
    format: Annotated[str, Query(pattern="^(csv|xlsx)$")] = "csv",
) -> Response:
    importer = _get_importer()
    if format == "xlsx":
        data = importer.generate_catalog_template_xlsx()
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": 'attachment; filename="quoteai_catalog_template.xlsx"',
                "X-Content-Type-Options": "nosniff",
            },
        )
    data = importer.generate_catalog_template_csv()
    return Response(
        content=data,
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="quoteai_catalog_template.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/imports/preview")
async def preview_import(
    file: Annotated[UploadFile, File(...)],
    ctx: CatalogCtxDep,
    db: DbDep,
    settings: SettingsDep,
    sheet_name: Annotated[str | None, Form()] = None,
    column_mapping: Annotated[str | None, Form()] = None,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    data = await file.read()
    if len(data) > settings.max_upload_bytes:
        raise QuoteAIError(413, "FILE_TOO_LARGE", "Import file exceeds max upload size.")
    mapping_dict: dict[str, str] | None = None
    if column_mapping:
        try:
            mapping_dict = dict(json.loads(column_mapping))
        except (ValueError, TypeError) as exc:
            raise QuoteAIError(400, "INVALID_COLUMN_MAPPING", "Invalid JSON column_mapping.") from exc
    importer = _get_importer()
    res = await importer.preview_catalog_import(
        db,
        ctx.org_id,
        file.filename or "catalog.csv",
        data,
        sheet_name=sheet_name,
        column_mapping=mapping_dict,
    )
    return dict(res)


@router.post("/imports/commit")
async def commit_import(
    payload: ImportCommitBody,
    ctx: CatalogCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    importer = _get_importer()
    async with mongo_transaction(settings) as session:
        res = await importer.commit_catalog_import(
            db, ctx.org_id, payload.batch_id, ctx.user_id, ctx.email, session=session
        )
        return dict(res)


@router.get("/imports/batches")
async def list_import_batches(ctx: CatalogCtxDep, db: DbDep) -> dict[str, Any]:
    assert ctx.org_id is not None
    batches = (
        await db.catalog_batches.find({"org_id": ctx.org_id})
        .sort("version_num", DESCENDING)
        .limit(50)
        .to_list(length=50)
    )
    return {"batches": batches}


@router.post("/imports/batches/{batch_id}/rollback")
async def rollback_import(
    batch_id: str,
    ctx: CatalogCtxDep,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    importer = _get_importer()
    async with mongo_transaction(settings) as session:
        res = await importer.rollback_catalog_batch(
            db, ctx.org_id, batch_id, ctx.user_id, ctx.email, session=session
        )
        return dict(res)


@router.get("/units")
async def list_units(ctx: WorkspaceCtxDep, db: DbDep) -> dict[str, Any]:
    assert ctx.org_id is not None
    products = await db.products.find(
        {"org_id": ctx.org_id},
        {"sku": 1, "name": 1, "selling_unit": 1, "unit_conversions": 1, "moq": 1, "pack_multiple": 1},
    ).to_list(length=500)
    return {
        "standard_units": ["pcs", "box", "pack", "carton", "set", "kg", "mtr"],
        "product_conversions": products,
    }


@router.get("/stock")
async def list_stock(ctx: WorkspaceCtxDep, db: DbDep) -> dict[str, Any]:
    assert ctx.org_id is not None
    snaps = (
        await db.stock_snapshots.find({"org_id": ctx.org_id})
        .sort("captured_at", DESCENDING)
        .limit(500)
        .to_list(length=500)
    )
    return {"snapshots": snaps}


@router.post("/stock/snapshot", status_code=201)
async def create_stock_snapshot(
    payload: StockSnapshotBody,
    request: Request,
    ctx: CatalogCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    query: dict[str, Any] = {"org_id": ctx.org_id}
    if payload.product_id:
        query["_id"] = payload.product_id
    elif payload.sku:
        query["sku"] = payload.sku
    else:
        raise QuoteAIError(400, "VALIDATION_ERROR", "Either product_id or sku is required.")

    prod = await db.products.find_one(query)
    if not prod:
        raise QuoteAIError(404, "PRODUCT_NOT_FOUND", "Product not found.")

    on_hand = to_decimal(payload.on_hand, field_name="on_hand")
    reserved = to_decimal(payload.reserved, field_name="reserved")
    atp = max(to_decimal("0"), on_hand - reserved)
    snap_id = f"stk_{uuid.uuid4().hex[:14]}"
    doc = {
        "_id": snap_id,
        "org_id": ctx.org_id,
        "product_id": str(prod["_id"]),
        "sku": str(prod["sku"]),
        "location": payload.location,
        "on_hand": fmt_qty_str(on_hand),
        "reserved": fmt_qty_str(reserved),
        "available_to_promise": fmt_qty_str(atp),
        "lead_time_days": payload.lead_time_days,
        "captured_at": payload.captured_at or datetime.now(UTC),
        "source": payload.source,
    }
    await db.stock_snapshots.insert_one(doc)
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="stock.snapshot_recorded",
        record_type="stock_snapshot",
        record_id=snap_id,
        details={"sku": prod["sku"], "available_to_promise": doc["available_to_promise"]},
        request_id=getattr(request.state, "request_id", None),
    )
    return {"snapshot": doc}


@router.get("/price-books")
async def list_price_books(ctx: WorkspaceCtxDep, db: DbDep) -> dict[str, Any]:
    assert ctx.org_id is not None
    books = await db.price_books.find({"org_id": ctx.org_id}).to_list(length=200)
    return {"price_books": books}


@router.post("/price-books", status_code=201)
async def create_price_book(
    payload: PriceBookCreateBody,
    request: Request,
    ctx: CatalogCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    if payload.kind == "customer_agreement" and not payload.customer_id:
        raise QuoteAIError(
            400, "VALIDATION_ERROR", "customer_id is required for customer_agreement price books."
        )

    prods = await db.products.find({"org_id": ctx.org_id}).to_list(length=5000)
    sku_to_pid = {str(p["sku"]): str(p["_id"]) for p in prods}

    rules_out = []
    for r in payload.rules:
        pid = r.product_id or sku_to_pid.get(r.sku)
        rules_out.append(
            {
                "product_id": pid,
                "sku": r.sku,
                "min_qty": fmt_qty_str(to_decimal(r.min_qty, field_name="min_qty")),
                "unit_price": fmt_money_str(to_decimal(r.unit_price, field_name="unit_price")),
                "currency": (r.currency or payload.currency).strip().upper(),
            }
        )

    pb_id = f"pbk_{uuid.uuid4().hex[:14]}"
    doc = {
        "_id": pb_id,
        "org_id": ctx.org_id,
        "name": payload.name.strip(),
        "kind": payload.kind,
        "customer_id": payload.customer_id,
        "currency": payload.currency.strip().upper(),
        "effective_from": payload.effective_from,
        "effective_to": payload.effective_to,
        "active": payload.active,
        "reference_code": payload.reference_code or pb_id.upper(),
        "rules": rules_out,
    }
    await db.price_books.insert_one(doc)
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="price_book.created",
        record_type="price_book",
        record_id=pb_id,
        details={"name": doc["name"], "kind": doc["kind"], "rule_count": len(rules_out)},
        request_id=getattr(request.state, "request_id", None),
    )
    return {"price_book": doc}
