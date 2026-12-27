"""Property-based (Hypothesis) and adversarial security/boundary acceptance tests for QuoteAI."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st
from pypdf import PdfReader

from backend.app.core.config import get_settings
from backend.app.core.db import close_mongo_client, ensure_indexes, get_database
from backend.app.core.decimals import fmt_currency_display, fmt_money_str, money_round
from backend.app.main import create_app
from backend.app.services.pricing.calculator import (
    calculate_quote_pricing,
    compute_moq_pack_suggestion,
)

PROPSEC_DB_NAME = "quoteai_propsec_test"


@dataclass
class PropEnv:
    app: Any
    db: Any
    storage_dir: Path


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def prop_env(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[PropEnv]:
    prev_db = os.environ.get("MONGODB_DB_NAME")
    prev_uri = os.environ.get("MONGODB_URI")
    prev_storage = os.environ.get("LOCAL_STORAGE_DIR")
    prev_secret = os.environ.get("APP_SECRET_KEY")

    storage_dir = tmp_path_factory.mktemp("propsec_storage")
    os.environ["MONGODB_DB_NAME"] = PROPSEC_DB_NAME
    os.environ["MONGODB_URI"] = f"mongodb://127.0.0.1:27017/{PROPSEC_DB_NAME}?replicaSet=rs0"
    os.environ["LOCAL_STORAGE_DIR"] = str(storage_dir)
    os.environ["APP_SECRET_KEY"] = "propsec-acceptance-test-secret-key-min-32-chars"

    await close_mongo_client()
    get_settings.cache_clear()
    settings = get_settings()
    db = get_database(settings)
    await db.client.drop_database(PROPSEC_DB_NAME)
    await ensure_indexes(db)

    app = create_app()
    yield PropEnv(app=app, db=db, storage_dir=storage_dir)

    await db.client.drop_database(PROPSEC_DB_NAME)
    await close_mongo_client()
    for key, old in (
        ("MONGODB_DB_NAME", prev_db),
        ("MONGODB_URI", prev_uri),
        ("LOCAL_STORAGE_DIR", prev_storage),
        ("APP_SECRET_KEY", prev_secret),
    ):
        if old is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = old
    get_settings.cache_clear()


def _client(env: PropEnv) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=ASGITransport(app=env.app),
        base_url="http://testserver",
        timeout=60.0,
    )


async def _bootstrap_owner(env: PropEnv, tag: str) -> dict[str, Any]:
    uid = uuid4().hex[:8]
    email = f"sec-{tag}-{uid}@fictional-qa.example.com"
    async with _client(env) as client:
        reg = await client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "StrongPass#2026!", "full_name": f"Owner {tag}"},
        )
        assert reg.status_code == 201, reg.text
        await client.post("/api/v1/auth/verify-email", json={"token": reg.json()["dev_outbox"]["token"]})
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "StrongPass#2026!"},
        )
        hdr = {"Authorization": f"Bearer {login.json()['access_token']}"}
        ws = await client.post(
            "/api/v1/workspaces",
            headers=hdr,
            json={"name": f"Apex {tag} Corp", "quote_prefix": f"PS{tag[:3].upper()}"},
        )
        assert ws.status_code == 201, ws.text
        hdr = {"Authorization": f"Bearer {ws.json()['access_token']}"}
        cust = await client.post(
            "/api/v1/customers",
            headers=hdr,
            json={
                "customer_code": f"C-{tag}-{uid[:4]}",
                "name": f"Bajaj {tag} Industrial",
                "preferred_currency": "INR",
            },
        )
        assert cust.status_code == 201, cust.text
        return {
            "headers": hdr,
            "org_id": ws.json()["workspace"]["_id"],
            "customer_id": cust.json()["customer"]["_id"],
        }


# ---------------------------------------------------------------------------
# 1. Hypothesis Property-Based Tests
# ---------------------------------------------------------------------------


@hyp_settings(max_examples=60)
@given(
    qty=st.decimals(min_value=Decimal(1), max_value=Decimal(5000), places=2),
    price=st.decimals(min_value=Decimal("0.01"), max_value=Decimal(10000), places=2),
    discount_pct=st.decimals(min_value=Decimal(0), max_value=Decimal(50), places=2),
    cgst_rate=st.decimals(min_value=Decimal(0), max_value=Decimal(14), places=2),
    sgst_rate=st.decimals(min_value=Decimal(0), max_value=Decimal(14), places=2),
    charge_amt=st.decimals(min_value=Decimal(0), max_value=Decimal(2500), places=2),
)
def test_prop_decimal_quote_pricing_invariants(
    qty: Decimal,
    price: Decimal,
    discount_pct: Decimal,
    cgst_rate: Decimal,
    sgst_rate: Decimal,
    charge_amt: Decimal,
) -> None:
    """Every calculated quote line and total must obey exact Decimal accounting identities."""
    prod = {
        "_id": "prd_prop",
        "sku": "PROP-SKU-1",
        "selling_unit": "pcs",
        "moq": "1",
        "pack_multiple": "1",
        "cost": "0.00",
        "standard_price": f"{price:.2f}",
        "currency": "INR",
        "active": True,
    }
    res = calculate_quote_pricing(
        line_inputs=[
            {
                "line_no": 1,
                "product_id": "prd_prop",
                "sku": "PROP-SKU-1",
                "description": "Property Test Bolt",
                "requested_qty": str(qty),
                "quoted_qty": str(qty),
                "selling_unit": "pcs",
                "discount_pct": str(discount_pct),
            }
        ],
        products_by_id={"prd_prop": prod},
        products_by_sku={"PROP-SKU-1": prod},
        customer=None,
        price_books=[],
        stock_by_product_id={},
        quote_currency="INR",
        tax_components=[
            {"name": "CGST", "rate_pct": f"{cgst_rate:.2f}"},
            {"name": "SGST", "rate_pct": f"{sgst_rate:.2f}"},
        ],
        charges=[{"label": "Freight", "amount": f"{charge_amt:.2f}", "taxable": False}],
        as_of=datetime.now(UTC),
    )

    line = res["lines"][0]
    totals = res["totals"]

    expected_gross = money_round(qty * price)
    expected_disc = money_round(expected_gross * discount_pct / Decimal(100))
    expected_net = expected_gross - expected_disc
    expected_cgst = money_round(expected_net * cgst_rate / Decimal(100))
    expected_sgst = money_round(expected_net * sgst_rate / Decimal(100))
    expected_tax = expected_cgst + expected_sgst
    expected_grand = expected_net + expected_tax + charge_amt

    assert Decimal(line["gross_amount"]) == expected_gross
    assert Decimal(line["discount_amount"]) == expected_disc
    assert Decimal(line["net_amount"]) == expected_net
    assert Decimal(line["tax_amount"]) == expected_tax
    assert Decimal(totals["net_subtotal"]) == expected_net
    assert Decimal(totals["tax_total"]) == expected_tax
    assert Decimal(totals["grand_total"]) == expected_grand
    assert Decimal(totals["grand_total"]) >= Decimal(0)
    for k in ("gross_subtotal", "discount_total", "net_subtotal", "tax_total", "grand_total"):
        assert re.fullmatch(r"-?\d+\.\d{2}", totals[k]), f"Bad precision string: {totals[k]}"


@hyp_settings(max_examples=80)
@given(
    qty=st.integers(min_value=1, max_value=10000),
    moq=st.integers(min_value=1, max_value=500),
    pack=st.integers(min_value=1, max_value=100),
)
def test_prop_moq_and_pack_multiple_always_valid(qty: int, moq: int, pack: int) -> None:
    """Suggested quantity is always >= max(qty, moq) and an exact integer multiple of pack_multiple."""
    suggested = compute_moq_pack_suggestion(Decimal(qty), Decimal(moq), Decimal(pack))
    assert suggested >= Decimal(qty)
    assert suggested >= Decimal(moq)
    assert suggested % Decimal(pack) == Decimal(0)
    if suggested > Decimal(pack):
        assert suggested - Decimal(pack) < max(Decimal(qty), Decimal(moq))


@hyp_settings(max_examples=60)
@given(amount=st.decimals(min_value=Decimal("0.00"), max_value=Decimal("99999999.99"), places=2))
def test_prop_indian_currency_format_never_uses_scientific_notation(amount: Decimal) -> None:
    raw = fmt_money_str(amount)
    disp = fmt_currency_display(amount, "INR")
    assert "e" not in raw.lower()
    assert disp.startswith("₹")


# ---------------------------------------------------------------------------
# 2. Security, Upload Limits, Boundaries & Rollback Integration Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio(loop_scope="module")
async def test_security_oversized_upload_returns_413(prop_env: PropEnv) -> None:
    ctx = await _bootstrap_owner(prop_env, "413")
    oversized = b"A" * (4 * 1024 * 1024 + 1024)
    async with _client(prop_env) as client:
        res = await client.post(
            "/api/v1/rfqs",
            headers=ctx["headers"],
            data={"customer_id": ctx["customer_id"]},
            files={"files": ("huge.txt", oversized, "text/plain")},
        )
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "FILE_TOO_LARGE"


@pytest.mark.asyncio(loop_scope="module")
async def test_security_corrupt_and_js_pdf_handled_safely_no_trace(prop_env: PropEnv) -> None:
    ctx = await _bootstrap_owner(prop_env, "pdfsec")
    corrupt_pdf = b"%PDF-1.4\n1 0 obj << /Type /Catalog /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >> endobj\n%%EOF"
    async with _client(prop_env) as client:
        res = await client.post(
            "/api/v1/rfqs",
            headers=ctx["headers"],
            data={"customer_id": ctx["customer_id"]},
            files={"files": ("malicious.pdf", corrupt_pdf, "application/pdf")},
        )
    assert res.status_code == 400
    body = res.json()
    assert "error" in body
    assert "Traceback" not in res.text


@pytest.mark.asyncio(loop_scope="module")
async def test_edge_malformed_csv_and_ambiguous_dollar_symbol(prop_env: PropEnv) -> None:
    ctx = await _bootstrap_owner(prop_env, "csvsym")
    bad_csv = b'\xff\xfe\x00\x00broken'
    async with _client(prop_env) as client:
        prev = await client.post(
            "/api/v1/imports/preview",
            headers=ctx["headers"],
            files={"file": ("bad.csv", bad_csv, "text/csv")},
        )
        assert prev.status_code == 400

        prod_res = await client.post(
            "/api/v1/products",
            headers=ctx["headers"],
            json={
                "sku": "PS-DLR-1",
                "name": "Hex Bolt M8 x 30 mm DIN 933 SS 304",
                "description": "Hex Bolt M8 x 30 mm Stainless Steel 304 DIN 933",
                "family": "fastener",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "10.00",
                "standard_price": "20.00",
                "currency": "INR",
            },
        )
        assert prod_res.status_code == 201

        rfq_res = await client.post(
            "/api/v1/rfqs",
            headers=ctx["headers"],
            json={
                "customer_id": ctx["customer_id"],
                "raw_text": "1. Hex Bolt M8 x 30 mm SS 304 DIN 933 Target $0.50 - 15 pcs",
            },
        )
        assert rfq_res.status_code == 201
        ln = rfq_res.json()["lines"][0]
        assert ln["extracted"]["qty"] == "15"
        assert rfq_res.json()["rfq"]["currency"] == "INR"


@pytest.mark.asyncio(loop_scope="module")
async def test_edge_tier_qty_and_effective_date_boundaries(prop_env: PropEnv) -> None:
    ctx = await _bootstrap_owner(prop_env, "tier")
    async with _client(prop_env) as client:
        p = await client.post(
            "/api/v1/products",
            headers=ctx["headers"],
            json={
                "sku": "PS-TIER-01",
                "name": "Socket Cap Screw M10 x 40 mm DIN 912 Steel 12.9",
                "description": "Socket Cap Screw M10 x 40 mm DIN 912",
                "family": "fastener",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "10.00",
                "standard_price": "25.00",
                "currency": "INR",
            },
        )
        assert p.status_code == 201
        prod = p.json()["product"]
        now = datetime.now(UTC)

        # Tier book: min_qty=1 -> 22.00, min_qty=10 -> 18.00
        pb = await client.post(
            "/api/v1/price-books",
            headers=ctx["headers"],
            json={
                "name": "Tier Break Book",
                "kind": "customer_agreement",
                "customer_id": ctx["customer_id"],
                "currency": "INR",
                "effective_from": (now - timedelta(days=1)).isoformat(),
                "effective_to": (now + timedelta(days=10)).isoformat(),
                "active": True,
                "reference_code": "TIER-BND",
                "rules": [
                    {"product_id": prod["_id"], "sku": prod["sku"], "min_qty": "1", "unit_price": "22.00"},
                    {"product_id": prod["_id"], "sku": prod["sku"], "min_qty": "10", "unit_price": "18.00"},
                ],
            },
        )
        assert pb.status_code == 201

        rfq = await client.post(
            "/api/v1/rfqs",
            headers=ctx["headers"],
            json={"customer_id": ctx["customer_id"], "raw_text": "1. PS-TIER-01 - 9 pcs\n2. PS-TIER-01 - 10 pcs"},
        )
        assert rfq.status_code == 201
        rfq_id = rfq.json()["rfq"]["_id"]
        lines = rfq.json()["lines"]
        for ln in lines:
            c = await client.post(
                f"/api/v1/rfqs/{rfq_id}/lines/{ln['_id']}/confirm",
                headers=ctx["headers"],
                json={"product_id": prod["_id"]},
            )
            assert c.status_code == 200

        q = await client.post("/api/v1/quotes", headers=ctx["headers"], json={"rfq_id": rfq_id, "allow_partial": False})
        assert q.status_code == 201
        qlines = q.json()["quote"]["revisions"][0]["lines"]
        assert qlines[0]["unit_price"] == "22.00"
        assert qlines[1]["unit_price"] == "18.00"

        # Future price book (not yet effective) without standard_price must block as EXPIRED_PRICE
        p_fut = await client.post(
            "/api/v1/products",
            headers=ctx["headers"],
            json={
                "sku": "PS-FUTURE-01",
                "name": "Future Valve 1 inch Brass",
                "description": "Future Valve 1 inch Brass",
                "family": "fitting",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "10.00",
                "standard_price": None,
                "currency": "INR",
            },
        )
        assert p_fut.status_code == 201
        fut_id = p_fut.json()["product"]["_id"]
        await client.post(
            "/api/v1/price-books",
            headers=ctx["headers"],
            json={
                "name": "Next Month Price Book",
                "kind": "customer_agreement",
                "customer_id": ctx["customer_id"],
                "currency": "INR",
                "effective_from": (now + timedelta(days=5)).isoformat(),
                "effective_to": (now + timedelta(days=30)).isoformat(),
                "active": True,
                "reference_code": "FUT-2027",
                "rules": [{"product_id": fut_id, "sku": "PS-FUTURE-01", "min_qty": "1", "unit_price": "99.00"}],
            },
        )
        rfq_f = await client.post(
            "/api/v1/rfqs",
            headers=ctx["headers"],
            json={"customer_id": ctx["customer_id"], "raw_text": "1. PS-FUTURE-01 - 2 pcs"},
        )
        f_rfq_id = rfq_f.json()["rfq"]["_id"]
        await client.post(
            f"/api/v1/rfqs/{f_rfq_id}/lines/{rfq_f.json()['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": fut_id},
        )
        q_f = await client.post("/api/v1/quotes", headers=ctx["headers"], json={"rfq_id": f_rfq_id, "allow_partial": False})
        flags = q_f.json()["quote"]["revisions"][0]["policy_flags"]
        assert any(f["code"] == "EXPIRED_PRICE" and f["severity"] == "blocking" for f in flags)


@pytest.mark.asyncio(loop_scope="module")
async def test_edge_unsupported_unit_and_partial_rollback_conflict(prop_env: PropEnv) -> None:
    ctx = await _bootstrap_owner(prop_env, "rb")
    csv_a = (
        b"sku,mpn,brand,name,description,family,standard,material,grade,thread,finish,head_style,selling_unit,moq,pack_multiple,cost,standard_price,currency\n"
        b"RB-SKU-1,MPN-RB1,Vega,Item One,Hex Bolt M8 SS304,fastener,DIN 933,SS,304,M8,Plain,Hex,pcs,1,1,10.00,18.00,INR\n"
        b"RB-SKU-2,MPN-RB2,Vega,Item Two,Hex Bolt M10 SS304,fastener,DIN 933,SS,304,M10,Plain,Hex,pcs,1,1,12.00,22.00,INR\n"
    )
    csv_b = (
        b"sku,mpn,brand,name,description,family,standard,material,grade,thread,finish,head_style,selling_unit,moq,pack_multiple,cost,standard_price,currency\n"
        b"RB-SKU-2,MPN-RB2,Vega,Item Two Updated,Hex Bolt M10 SS304 Updated,fastener,DIN 933,SS,304,M10,Plain,Hex,pcs,1,1,12.00,29.00,INR\n"
    )
    async with _client(prop_env) as client:
        p1 = await client.post("/api/v1/imports/preview", headers=ctx["headers"], files={"file": ("a.csv", csv_a, "text/csv")})
        assert p1.status_code == 200
        batch_a = p1.json()["batch_id"]
        c1 = await client.post("/api/v1/imports/commit", headers=ctx["headers"], json={"batch_id": batch_a})
        assert c1.status_code == 200

        p2 = await client.post("/api/v1/imports/preview", headers=ctx["headers"], files={"file": ("b.csv", csv_b, "text/csv")})
        assert p2.status_code == 200
        batch_b = p2.json()["batch_id"]
        c2 = await client.post("/api/v1/imports/commit", headers=ctx["headers"], json={"batch_id": batch_b})
        assert c2.status_code == 200

        rb_a = await client.post(f"/api/v1/imports/batches/{batch_a}/rollback", headers=ctx["headers"])
        assert rb_a.status_code == 409

        # Verify unsupported unit ("pallet") confirmation is blocked
        prods = (await client.get("/api/v1/products", headers=ctx["headers"])).json()["products"]
        sku1 = next(x for x in prods if x["sku"] == "RB-SKU-1")
        rfq = await client.post(
            "/api/v1/rfqs",
            headers=ctx["headers"],
            json={"customer_id": ctx["customer_id"], "raw_text": "1. RB-SKU-1 - 2 pallets"},
        )
        rfq_id = rfq.json()["rfq"]["_id"]
        ln_id = rfq.json()["lines"][0]["_id"]
        bad_conf = await client.post(
            f"/api/v1/rfqs/{rfq_id}/lines/{ln_id}/confirm",
            headers=ctx["headers"],
            json={"product_id": sku1["_id"], "confirmed_qty": "2", "confirmed_unit": "pallet"},
        )
        assert bad_conf.status_code == 400
        assert bad_conf.json()["error"]["code"] == "UNIT_CONVERSION_MISSING"


@pytest.mark.asyncio(loop_scope="module")
async def test_invariant_issued_snapshot_immutable_after_catalog_and_customer_edits(prop_env: PropEnv) -> None:
    ctx = await _bootstrap_owner(prop_env, "immut")
    async with _client(prop_env) as client:
        prod_res = await client.post(
            "/api/v1/products",
            headers=ctx["headers"],
            json={
                "sku": "IMMUT-001",
                "name": "Stud Bolt M16 x 80 mm A193 B7",
                "description": "Stud Bolt M16 x 80 mm ASTM A193 Grade B7",
                "family": "fastener",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "40.00",
                "standard_price": "100.00",
                "currency": "INR",
            },
        )
        prod = prod_res.json()["product"]
        rfq = await client.post(
            "/api/v1/rfqs",
            headers=ctx["headers"],
            json={"customer_id": ctx["customer_id"], "raw_text": "1. IMMUT-001 - 10 pcs"},
        )
        rfq_id = rfq.json()["rfq"]["_id"]
        await client.post(
            f"/api/v1/rfqs/{rfq_id}/lines/{rfq.json()['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q = await client.post("/api/v1/quotes", headers=ctx["headers"], json={"rfq_id": rfq_id, "allow_partial": False})
        qid = q.json()["quote"]["_id"]
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/submit", headers=ctx["headers"])
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/approve", headers=ctx["headers"], json={})
        iss = await client.post(f"/api/v1/quotes/{qid}/revisions/1/issue", headers=ctx["headers"])
        assert iss.status_code == 200
        pdf_before = (await client.get(f"/api/v1/quotes/{qid}/revisions/1/download-pdf", headers=ctx["headers"])).content
        sha_before = hashlib.sha256(pdf_before).hexdigest()
        total_before = iss.json()["quote"]["revisions"][0]["totals"]["grand_total"]

        # Mutate product price & customer details AFTER v1 is issued
        await client.patch(
            f"/api/v1/products/{prod['_id']}",
            headers=ctx["headers"],
            json={"lock_version": prod["lock_version"], "standard_price": "250.00"},
        )
        await client.patch(
            f"/api/v1/customers/{ctx['customer_id']}",
            headers=ctx["headers"],
            json={"name": "Mutated Customer Name"},
        )

        q_after = (await client.get(f"/api/v1/quotes/{qid}", headers=ctx["headers"])).json()["quote"]
        rev_after = q_after["revisions"][0]
        assert rev_after["totals"]["grand_total"] == total_before
        assert rev_after["lines"][0]["unit_price"] == "100.00"
        pdf_after = (await client.get(f"/api/v1/quotes/{qid}/revisions/1/download-pdf", headers=ctx["headers"])).content
        assert hashlib.sha256(pdf_after).hexdigest() == sha_before
        assert "100.00" in "\n".join(p.extract_text() or "" for p in PdfReader(BytesIO(pdf_after)).pages)
