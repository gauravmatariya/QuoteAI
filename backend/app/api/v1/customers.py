"""Customer master records and approved customer SKU aliases routes."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from pymongo import ASCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from backend.app.api.v1.deps import AliasCtxDep, DbDep, SalesCtxDep, WorkspaceCtxDep
from backend.app.core.audit import record_audit_event
from backend.app.core.errors import QuoteAIError
from backend.app.models.schemas import CustomerCreate

router = APIRouter(tags=["customers"])


class CustomerPatchBody(BaseModel):
    lock_version: int | None = None
    name: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    bill_to: str | None = None
    ship_to: str | None = None
    preferred_currency: str | None = None
    price_book_id: str | None = None
    payment_terms: str | None = None
    delivery_terms: str | None = None


class AliasCreateBody(BaseModel):
    alias_text: str = Field(min_length=1, max_length=160)
    product_id: str | None = None
    sku: str | None = None
    approved: bool = True


@router.get("/customers")
async def list_customers(ctx: WorkspaceCtxDep, db: DbDep) -> dict[str, Any]:
    assert ctx.org_id is not None
    customers = (
        await db.customers.find({"org_id": ctx.org_id})
        .sort("name", ASCENDING)
        .to_list(length=500)
    )
    return {"customers": customers}


@router.post("/customers", status_code=201)
async def create_customer(
    payload: CustomerCreate,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    now = datetime.now(UTC)
    cid = f"cust_{uuid.uuid4().hex[:14]}"
    doc = {
        "_id": cid,
        "org_id": ctx.org_id,
        "customer_code": payload.customer_code.strip(),
        "name": payload.name.strip(),
        "contact_name": payload.contact_name,
        "contact_email": payload.contact_email,
        "contact_phone": payload.contact_phone,
        "bill_to": payload.bill_to,
        "ship_to": payload.ship_to or payload.bill_to,
        "preferred_currency": payload.preferred_currency.strip().upper(),
        "price_book_id": payload.price_book_id,
        "payment_terms": payload.payment_terms,
        "delivery_terms": payload.delivery_terms,
        "revision": 1,
        "lock_version": 1,
        "created_at": now,
    }
    try:
        await db.customers.insert_one(doc)
    except DuplicateKeyError as exc:
        raise QuoteAIError(
            409, "CUSTOMER_CODE_EXISTS", f"Customer code '{doc['customer_code']}' already exists."
        ) from exc

    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="customer.created",
        record_type="customer",
        record_id=cid,
        details={"customer_code": doc["customer_code"], "name": doc["name"]},
        request_id=getattr(request.state, "request_id", None),
    )
    return {"customer": doc}


@router.patch("/customers/{customer_id}")
async def update_customer(
    customer_id: str,
    payload: CustomerPatchBody,
    request: Request,
    ctx: SalesCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    patch = payload.model_dump(exclude_none=True, exclude={"lock_version"})
    if "preferred_currency" in patch:
        patch["preferred_currency"] = str(patch["preferred_currency"]).strip().upper()
    query: dict[str, Any] = {"_id": customer_id, "org_id": ctx.org_id}
    if payload.lock_version is not None:
        query["lock_version"] = payload.lock_version

    updated = await db.customers.find_one_and_update(
        query,
        {"$set": patch, "$inc": {"revision": 1, "lock_version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        existing = await db.customers.find_one({"_id": customer_id, "org_id": ctx.org_id})
        if existing:
            raise QuoteAIError(409, "STALE_VERSION_CONFLICT", "Customer was modified concurrently.")
        raise QuoteAIError(404, "CUSTOMER_NOT_FOUND", "Customer not found.")

    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="customer.updated",
        record_type="customer",
        record_id=customer_id,
        details={"updated_fields": sorted(patch.keys())},
        request_id=getattr(request.state, "request_id", None),
    )
    return {"customer": updated}


@router.get("/customers/{customer_id}/aliases")
async def list_customer_aliases(
    customer_id: str,
    ctx: WorkspaceCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    aliases = await db.customer_aliases.find(
        {"org_id": ctx.org_id, "customer_id": customer_id}
    ).to_list(length=500)
    return {"aliases": aliases}


@router.post("/customers/{customer_id}/aliases", status_code=201)
async def create_customer_alias(
    customer_id: str,
    payload: AliasCreateBody,
    request: Request,
    ctx: AliasCtxDep,
    db: DbDep,
) -> dict[str, Any]:
    assert ctx.org_id is not None
    cust = await db.customers.find_one({"_id": customer_id, "org_id": ctx.org_id})
    if not cust:
        raise QuoteAIError(404, "CUSTOMER_NOT_FOUND", "Customer not found.")

    p_query: dict[str, Any] = {"org_id": ctx.org_id}
    if payload.product_id:
        p_query["_id"] = payload.product_id
    elif payload.sku:
        p_query["sku"] = payload.sku
    else:
        raise QuoteAIError(400, "VALIDATION_ERROR", "Provide product_id or sku for alias.")

    product = await db.products.find_one(p_query)
    if not product:
        raise QuoteAIError(404, "PRODUCT_NOT_FOUND", "Target product not found.")

    alias_norm = re.sub(r"[^a-z0-9]+", "", payload.alias_text.lower())
    if not alias_norm:
        raise QuoteAIError(
            400, "VALIDATION_ERROR", "alias_text must contain alphanumeric characters."
        )

    alias_id = f"ali_{uuid.uuid4().hex[:14]}"
    doc = {
        "_id": alias_id,
        "org_id": ctx.org_id,
        "customer_id": customer_id,
        "alias_text": payload.alias_text.strip(),
        "alias_normalized": alias_norm,
        "product_id": str(product["_id"]),
        "sku": str(product["sku"]),
        "approved": payload.approved,
        "approved_by": ctx.user_id if payload.approved else None,
        "created_at": datetime.now(UTC),
    }
    try:
        await db.customer_aliases.insert_one(doc)
    except DuplicateKeyError as exc:
        raise QuoteAIError(409, "ALIAS_EXISTS", "This customer alias already exists.") from exc

    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="customer_alias.created",
        record_type="customer_alias",
        record_id=alias_id,
        details={"customer_id": customer_id, "sku": product["sku"], "alias": doc["alias_text"]},
        request_id=getattr(request.state, "request_id", None),
    )
    return {"alias": doc}
