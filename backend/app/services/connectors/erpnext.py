"""Read-only ERPNext / Frappe REST adapter with pagination, retry/backoff, and contract mode."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
from pymongo.asynchronous.database import AsyncDatabase

from backend.app.core.audit import record_audit_event
from backend.app.core.config import Settings, get_settings
from backend.app.core.decimals import fmt_money_str, fmt_qty_str, to_decimal
from backend.app.core.errors import QuoteAIError
from backend.app.core.security import AuthContext
from backend.app.models.schemas import ProductFamily

_CONTRACT_FIXTURE_PATH = (
    Path(__file__).resolve().parents[4] / "fixtures" / "connectors" / "erpnext_contract.json"
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _mask_secret(val: str) -> str:
    clean = val.strip()
    if len(clean) <= 4:
        return "****"
    return f"****{clean[-4:]}"


def _map_family(item_group: str | None) -> str:
    grp = (item_group or "").lower()
    if "bearing" in grp:
        return ProductFamily.BEARING.value
    if "fitting" in grp or "valve" in grp or "pipe" in grp:
        return ProductFamily.FITTING.value
    if "fastener" in grp or "bolt" in grp or "screw" in grp or "nut" in grp:
        return ProductFamily.FASTENER.value
    return ProductFamily.HARDWARE.value


class ERPNextClient:
    """Strictly read-only async httpx adapter for ERPNext REST resources."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        api_secret: str,
        transport: httpx.AsyncBaseTransport | None = None,
        max_retries: int = 3,
        backoff_base_seconds: float = 0.25,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.api_secret = api_secret
        self.transport = transport
        self.max_retries = max_retries
        self.backoff_base_seconds = backoff_base_seconds

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"token {self.api_key}:{self.api_secret}",
            "Accept": "application/json",
        }

    async def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        async with httpx.AsyncClient(timeout=15.0, transport=self.transport) as client:
            for attempt in range(self.max_retries + 1):
                try:
                    resp = await client.get(url, headers=self._headers(), params=params)
                    if resp.status_code == 429 or resp.status_code >= 500:
                        if attempt >= self.max_retries:
                            raise QuoteAIError(
                                502,
                                "ERPNEXT_UPSTREAM_ERROR",
                                f"ERPNext returned HTTP {resp.status_code} after retries.",
                            )
                        retry_after = resp.headers.get("Retry-After")
                        delay = (
                            float(retry_after)
                            if retry_after and retry_after.replace(".", "", 1).isdigit()
                            else self.backoff_base_seconds * (2**attempt)
                        )
                        await asyncio.sleep(min(delay, 2.0))
                        continue
                    if resp.status_code in (401, 403):
                        raise QuoteAIError(
                            401,
                            "ERPNEXT_AUTH_FAILED",
                            "ERPNext rejected the configured API key/secret.",
                        )
                    resp.raise_for_status()
                    data = resp.json()
                    return dict(data) if isinstance(data, dict) else {"data": data}
                except httpx.HTTPError as exc:
                    last_exc = exc
                    if attempt >= self.max_retries:
                        break
                    await asyncio.sleep(self.backoff_base_seconds * (2**attempt))
        raise QuoteAIError(
            502,
            "ERPNEXT_CONNECTION_FAILED",
            f"Unable to reach ERPNext: {last_exc or 'network error'}",
        )

    async def fetch_doctype_all(
        self,
        doctype: str,
        *,
        fields: list[str],
        filters: list[Any] | None = None,
        page_size: int = 100,
    ) -> list[dict[str, Any]]:
        """Read-only paginated fetch across /api/resource/{doctype}."""
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            params: dict[str, Any] = {
                "fields": json.dumps(fields),
                "limit_start": offset,
                "limit_page_length": page_size,
            }
            if filters:
                params["filters"] = json.dumps(filters)
            payload = await self._get_json(f"/api/resource/{doctype}", params=params)
            batch = list(payload.get("data") or [])
            rows.extend(batch)
            if len(batch) < page_size:
                break
            offset += page_size
        return rows

    async def ping(self) -> dict[str, Any]:
        """Verify credentials by fetching 1 Item record."""
        res = await self._get_json(
            "/api/resource/Item",
            params={"fields": json.dumps(["name", "item_code"]), "limit_page_length": 1},
        )
        return {"ok": True, "sample_count": len(res.get("data") or [])}

    async def fetch_catalog_bundle(self, *, page_size: int = 100) -> dict[str, list[dict[str, Any]]]:
        """Fetch Item, Item Price, Bin, and UOM Conversion Factor read-only."""
        items = await self.fetch_doctype_all(
            "Item",
            fields=[
                "name",
                "item_code",
                "item_name",
                "description",
                "item_group",
                "brand",
                "stock_uom",
                "standard_rate",
                "valuation_rate",
                "disabled",
            ],
            page_size=page_size,
        )
        item_prices = await self.fetch_doctype_all(
            "Item Price",
            fields=[
                "name",
                "item_code",
                "price_list",
                "currency",
                "selling",
                "price_list_rate",
                "min_qty",
                "valid_from",
                "valid_upto",
            ],
            filters=[["selling", "=", 1]],
            page_size=page_size,
        )
        bins = await self.fetch_doctype_all(
            "Bin",
            fields=["name", "item_code", "warehouse", "actual_qty", "reserved_qty", "projected_qty"],
            page_size=page_size,
        )
        uoms = await self.fetch_doctype_all(
            "UOM Conversion Factor",
            fields=["name", "from_uom", "to_uom", "value"],
            page_size=page_size,
        )
        return {
            "items": items,
            "item_prices": item_prices,
            "bins": bins,
            "uom_conversions": uoms,
        }


def load_contract_fixture(path: Path | None = None) -> dict[str, Any]:
    target = path or _CONTRACT_FIXTURE_PATH
    return dict(json.loads(target.read_text(encoding="utf-8")))


def build_contract_mock_transport(
    fixture: dict[str, Any], *, simulate_429_once: bool = True
) -> httpx.MockTransport:
    """Create deterministic httpx MockTransport testing pagination and 429 retry backoff."""
    state = {"retried_once": False}

    def _handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("token "):
            return httpx.Response(401, json={"exc": "AuthenticationError"})

        if simulate_429_once and not state["retried_once"]:
            state["retried_once"] = True
            return httpx.Response(429, headers={"Retry-After": "0.01"}, json={"message": "Rate limit"})

        path = request.url.path
        limit_start = int(request.url.params.get("limit_start", "0"))
        page_size = int(request.url.params.get("limit_page_length", str(fixture.get("page_size", 2))))

        if path.endswith("/api/resource/Item"):
            all_items = [row for page in fixture.get("items_pages", []) for row in page.get("data", [])]
            return httpx.Response(200, json={"data": all_items[limit_start : limit_start + page_size]})
        if path.endswith("/api/resource/Item Price"):
            rows = fixture.get("item_prices", [])
            return httpx.Response(200, json={"data": rows[limit_start : limit_start + page_size]})
        if path.endswith("/api/resource/Bin"):
            rows = fixture.get("bins", [])
            return httpx.Response(200, json={"data": rows[limit_start : limit_start + page_size]})
        if path.endswith("/api/resource/UOM Conversion Factor"):
            rows = fixture.get("uom_conversions", [])
            return httpx.Response(200, json={"data": rows[limit_start : limit_start + page_size]})
        return httpx.Response(404, json={"message": "Not found"})

    return httpx.MockTransport(_handler)


async def run_contract_fixture_test() -> dict[str, Any]:
    """Run deterministic contract verification against fixtures/connectors/erpnext_contract.json."""
    fixture = load_contract_fixture()
    transport = build_contract_mock_transport(fixture, simulate_429_once=True)
    client = ERPNextClient(
        base_url=str(fixture["base_url"]),
        api_key="contract_key",
        api_secret="contract_secret",
        transport=transport,
        max_retries=2,
        backoff_base_seconds=0.01,
    )
    bundle = await client.fetch_catalog_bundle(page_size=int(fixture.get("page_size", 2)))
    return {
        "mode": "contract_fixture",
        "items_count": len(bundle["items"]),
        "item_prices_count": len(bundle["item_prices"]),
        "bins_count": len(bundle["bins"]),
        "uom_conversions_count": len(bundle["uom_conversions"]),
    }


def _resolve_credentials(
    integration_doc: dict[str, Any] | None,
    settings: Settings,
) -> tuple[str, str, str] | None:
    if integration_doc and integration_doc.get("_credentials"):
        creds = integration_doc["_credentials"]
        base_url = str(creds.get("base_url") or "").strip()
        api_key = str(creds.get("api_key") or "").strip()
        api_secret = str(creds.get("api_secret") or "").strip()
        if base_url and api_key and api_secret:
            return base_url, api_key, api_secret
    if settings.erpnext_base_url and settings.erpnext_api_key and settings.erpnext_api_secret:
        return (
            settings.erpnext_base_url.strip(),
            settings.erpnext_api_key.strip(),
            settings.erpnext_api_secret.strip(),
        )
    return None


async def get_integrations_status(
    db: AsyncDatabase[dict[str, Any]],
    *,
    org_id: str,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Return masked integration status (setup_required when ERPNext credentials absent)."""
    cfg = settings or get_settings()
    doc = await db.integrations.find_one({"org_id": org_id, "provider": "erpnext"})
    creds = _resolve_credentials(doc, cfg)

    if doc:
        erp_status = str(doc.get("status") or ("connected" if creds else "setup_required"))
        if not creds:
            erp_status = "setup_required"
        erp_entry = {
            "provider": "erpnext",
            "status": erp_status,
            "mode": "read_only",
            "config_masked": doc.get("config_masked")
            or (
                {"base_url": creds[0], "api_key_masked": _mask_secret(creds[1])}
                if creds
                else None
            ),
            "last_sync_at": doc.get("last_sync_at"),
            "last_error": doc.get("last_error"),
        }
    elif creds:
        erp_entry = {
            "provider": "erpnext",
            "status": "connected",
            "mode": "read_only",
            "config_masked": {"base_url": creds[0], "api_key_masked": _mask_secret(creds[1])},
            "last_sync_at": None,
            "last_error": None,
        }
    else:
        erp_entry = {
            "provider": "erpnext",
            "status": "setup_required",
            "mode": "read_only",
            "config_masked": None,
            "last_sync_at": None,
            "last_error": None,
        }

    odoo_entry = {
        "provider": "odoo",
        "status": "not_selected",
        "mode": "documented_only",
        "reason": "Odoo External API is gated behind paid Custom/Enterprise plans; ERPNext selected for zero-cost open REST integration.",
    }
    return [erp_entry, odoo_entry]


async def connect_erpnext(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    base_url: str,
    api_key: str,
    api_secret: str,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Save masked ERPNext read-only credentials for the workspace."""
    assert ctx.org_id is not None
    clean_url = base_url.strip().rstrip("/")
    if not clean_url.startswith(("http://", "https://")):
        raise QuoteAIError(400, "INVALID_URL", "ERPNext base_url must start with http:// or https://")
    if not api_key.strip() or not api_secret.strip():
        raise QuoteAIError(400, "INVALID_CREDENTIALS", "API key and API secret are required.")

    masked = {"base_url": clean_url, "api_key_masked": _mask_secret(api_key)}
    await db.integrations.update_one(
        {"org_id": ctx.org_id, "provider": "erpnext"},
        {
            "$set": {
                "org_id": ctx.org_id,
                "provider": "erpnext",
                "status": "connected",
                "config_masked": masked,
                "_credentials": {
                    "base_url": clean_url,
                    "api_key": api_key.strip(),
                    "api_secret": api_secret.strip(),
                },
                "last_error": None,
            },
            "$setOnInsert": {"_id": f"int_{uuid.uuid4().hex[:14]}"},
        },
        upsert=True,
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="integration.erpnext_connected",
        record_type="integration",
        record_id="erpnext",
        details={"base_url": clean_url},
        request_id=request_id,
    )
    return {"provider": "erpnext", "status": "connected", "config_masked": masked}


async def disconnect_erpnext(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Remove stored ERPNext credentials and revert to setup_required."""
    assert ctx.org_id is not None
    await db.integrations.delete_one({"org_id": ctx.org_id, "provider": "erpnext"})
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="integration.erpnext_disconnected",
        record_type="integration",
        record_id="erpnext",
        request_id=request_id,
    )
    return {"provider": "erpnext", "status": "setup_required"}


async def test_erpnext_connection(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    use_contract_fixture: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Test live ERPNext connectivity (or synthetic contract fixture when explicitly requested)."""
    assert ctx.org_id is not None
    if use_contract_fixture:
        return await run_contract_fixture_test()

    cfg = settings or get_settings()
    doc = await db.integrations.find_one({"org_id": ctx.org_id, "provider": "erpnext"})
    creds = _resolve_credentials(doc, cfg)
    if not creds:
        return {
            "ok": False,
            "status": "setup_required",
            "message": "ERPNext credentials are not configured. Provide base_url, api_key, and api_secret.",
        }

    client = ERPNextClient(base_url=creds[0], api_key=creds[1], api_secret=creds[2])
    try:
        res = await client.ping()
        await db.integrations.update_one(
            {"org_id": ctx.org_id, "provider": "erpnext"},
            {"$set": {"status": "connected", "last_error": None}},
        )
        return {"ok": True, "status": "connected", **res}
    except QuoteAIError as exc:
        await db.integrations.update_one(
            {"org_id": ctx.org_id, "provider": "erpnext"},
            {"$set": {"status": "error", "last_error": exc.message}},
        )
        raise


async def sync_erpnext(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    use_contract_fixture: bool = False,
    request_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Read-only sync of ERPNext Item, Item Price, Bin, and UOM conversions into QuoteAI."""
    assert ctx.org_id is not None
    cfg = settings or get_settings()
    if use_contract_fixture:
        fixture = load_contract_fixture()
        client = ERPNextClient(
            base_url=str(fixture["base_url"]),
            api_key="contract_key",
            api_secret="contract_secret",
            transport=build_contract_mock_transport(fixture, simulate_429_once=False),
            backoff_base_seconds=0.01,
        )
        bundle = await client.fetch_catalog_bundle(page_size=int(fixture.get("page_size", 2)))
    else:
        doc = await db.integrations.find_one({"org_id": ctx.org_id, "provider": "erpnext"})
        creds = _resolve_credentials(doc, cfg)
        if not creds:
            raise QuoteAIError(
                400,
                "ERPNEXT_SETUP_REQUIRED",
                "ERPNext credentials are not configured.",
            )
        client = ERPNextClient(base_url=creds[0], api_key=creds[1], api_secret=creds[2])
        bundle = await client.fetch_catalog_bundle()

    now = _utcnow()
    uom_map: dict[str, str] = {}
    for u in bundle["uom_conversions"]:
        from_u = str(u.get("from_uom") or "").strip().lower()
        val = u.get("value")
        if from_u and val is not None:
            uom_map[from_u] = fmt_qty_str(to_decimal(val, field_name="uom.value"))

    sku_to_pid: dict[str, str] = {}
    synced_products = 0
    for item in bundle["items"]:
        sku = str(item.get("item_code") or item.get("name") or "").strip()
        if not sku:
            continue
        existing = await db.products.find_one({"org_id": ctx.org_id, "sku": sku})
        pid = str(existing["_id"]) if existing else f"prd_{uuid.uuid4().hex[:14]}"
        sku_to_pid[sku] = pid
        std_rate = item.get("standard_rate")
        val_rate = item.get("valuation_rate")
        await db.products.update_one(
            {"org_id": ctx.org_id, "sku": sku},
            {
                "$set": {
                    "name": str(item.get("item_name") or sku),
                    "description": str(item.get("description") or item.get("item_name") or sku),
                    "brand": item.get("brand"),
                    "family": _map_family(item.get("item_group")),
                    "material": item.get("custom_material"),
                    "grade": item.get("custom_grade"),
                    "standard": item.get("custom_standard"),
                    "selling_unit": str(item.get("stock_uom") or "pcs").lower(),
                    "unit_conversions": uom_map,
                    "standard_price": fmt_money_str(to_decimal(std_rate)) if std_rate else None,
                    "cost": fmt_money_str(to_decimal(val_rate)) if val_rate else None,
                    "currency": "INR",
                    "active": not bool(item.get("disabled", 0)),
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "_id": pid,
                    "org_id": ctx.org_id,
                    "sku": sku,
                    "mpn": sku,
                    "dimensions": {},
                    "moq": "1",
                    "pack_multiple": "1",
                    "attributes": {"source": "erpnext"},
                    "catalog_version": 1,
                    "lock_version": 1,
                },
            },
            upsert=True,
        )
        synced_products += 1

    # Map Bins to stock_snapshots
    synced_stock = 0
    for b in bundle["bins"]:
        sku = str(b.get("item_code") or "").strip()
        bin_pid = sku_to_pid.get(sku)
        if not bin_pid:
            continue
        actual = to_decimal(b.get("actual_qty") or 0)
        reserved = to_decimal(b.get("reserved_qty") or 0)
        atp = max(Decimal(0), actual - reserved)
        await db.stock_snapshots.insert_one(
            {
                "_id": f"stk_{uuid.uuid4().hex[:14]}",
                "org_id": ctx.org_id,
                "product_id": bin_pid,
                "sku": sku,
                "location": str(b.get("warehouse") or "ERPNext Warehouse"),
                "on_hand": fmt_qty_str(actual),
                "reserved": fmt_qty_str(reserved),
                "available_to_promise": fmt_qty_str(atp),
                "lead_time_days": 3,
                "captured_at": now,
                "source": "erpnext",
            }
        )
        synced_stock += 1

    # Map Item Prices grouped by price_list
    books_by_name: dict[str, dict[str, Any]] = {}
    for ip in bundle["item_prices"]:
        sku = str(ip.get("item_code") or "").strip()
        price_pid = sku_to_pid.get(sku)
        if not price_pid:
            continue
        plist = str(ip.get("price_list") or "ERPNext Standard")
        entry = books_by_name.setdefault(
            plist,
            {
                "name": plist,
                "currency": str(ip.get("currency") or "INR").upper(),
                "effective_from": ip.get("valid_from"),
                "effective_to": ip.get("valid_upto"),
                "rules": [],
            },
        )
        entry["rules"].append(
            {
                "product_id": price_pid,
                "sku": sku,
                "min_qty": fmt_qty_str(to_decimal(ip.get("min_qty") or 1)),
                "unit_price": fmt_money_str(to_decimal(ip.get("price_list_rate") or 0)),
                "currency": str(ip.get("currency") or "INR").upper(),
            }
        )

    synced_books = 0
    for plist, bdata in books_by_name.items():
        raw_from = bdata.get("effective_from")
        raw_to = bdata.get("effective_to")
        eff_from: datetime | None = (
            datetime.fromisoformat(str(raw_from)).replace(tzinfo=UTC) if raw_from else None
        )
        eff_to: datetime | None = (
            datetime.fromisoformat(str(raw_to)).replace(tzinfo=UTC) if raw_to else None
        )
        await db.price_books.update_one(
            {"org_id": ctx.org_id, "name": f"ERPNext: {plist}"},
            {
                "$set": {
                    "kind": "price_book",
                    "customer_id": None,
                    "currency": bdata["currency"],
                    "effective_from": eff_from,
                    "effective_to": eff_to,
                    "active": True,
                    "reference_code": f"ERPNEXT-{plist[:12].upper()}",
                    "rules": bdata["rules"],
                },
                "$setOnInsert": {"_id": f"pbk_{uuid.uuid4().hex[:14]}"},
            },
            upsert=True,
        )
        synced_books += 1

    if not use_contract_fixture:
        await db.integrations.update_one(
            {"org_id": ctx.org_id, "provider": "erpnext"},
            {"$set": {"status": "connected", "last_sync_at": now, "last_error": None}},
        )

    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="integration.erpnext_synced",
        record_type="integration",
        record_id="erpnext",
        details={
            "products": synced_products,
            "stock_snapshots": synced_stock,
            "price_books": synced_books,
            "contract_mode": use_contract_fixture,
        },
        request_id=request_id,
    )
    return {
        "synced_products": synced_products,
        "synced_stock_snapshots": synced_stock,
        "synced_price_books": synced_books,
        "contract_mode": use_contract_fixture,
    }
