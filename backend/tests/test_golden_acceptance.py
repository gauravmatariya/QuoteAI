"""Independent Golden Acceptance Test Suite covering all 30 scenarios (01-30).

Executes exclusively against real MongoDB (`quoteai_golden_test`), real FastAPI
ASGI HTTP endpoints (`httpx.AsyncClient` with `ASGITransport`), real extraction,
matching, pricing, RBAC, ReportLab PDF (`pypdf` inspection), and Openpyxl XLSX.
Zero mocks for database or business logic.
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import openpyxl
import pytest
import pytest_asyncio
from httpx import ASGITransport
from pypdf import PdfReader

from backend.app.core.config import get_settings
from backend.app.core.db import close_mongo_client, ensure_indexes, get_database
from backend.app.main import create_app

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOLDEN_DB_NAME = "quoteai_golden_test"
GOLDEN_FIXTURE_PATH = Path("fixtures/golden/golden_scenarios.json")


@dataclass
class GoldenEnv:
    app: Any
    db: Any
    scenarios: dict[str, Any]
    storage_dir: Path


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def golden_env(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[GoldenEnv]:
    prev_db = os.environ.get("MONGODB_DB_NAME")
    prev_uri = os.environ.get("MONGODB_URI")
    prev_storage = os.environ.get("LOCAL_STORAGE_DIR")
    prev_secret = os.environ.get("APP_SECRET_KEY")

    storage_dir = tmp_path_factory.mktemp("golden_storage")
    os.environ["MONGODB_DB_NAME"] = GOLDEN_DB_NAME
    os.environ["MONGODB_URI"] = f"mongodb://127.0.0.1:27017/{GOLDEN_DB_NAME}?replicaSet=rs0"
    os.environ["LOCAL_STORAGE_DIR"] = str(storage_dir)
    os.environ["APP_SECRET_KEY"] = "golden-acceptance-test-secret-key-minimum-32-chars"

    await close_mongo_client()
    get_settings.cache_clear()
    settings = get_settings()
    db = get_database(settings)
    await db.client.drop_database(GOLDEN_DB_NAME)
    await ensure_indexes(db)

    app = create_app()
    scenarios = json.loads(GOLDEN_FIXTURE_PATH.read_text(encoding="utf-8"))["scenarios"]
    env = GoldenEnv(app=app, db=db, scenarios=scenarios, storage_dir=storage_dir)

    yield env

    await db.client.drop_database(GOLDEN_DB_NAME)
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


def _client(env: GoldenEnv) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=ASGITransport(app=env.app),
        base_url="http://testserver",
        timeout=60.0,
    )


def _extract_quote_and_latest_rev(res_json: dict[str, Any], version: int | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    quote = res_json["quote"]
    revs = quote["revisions"]
    if version is not None:
        rev = next(r for r in revs if r["version"] == version)
    else:
        rev = max(revs, key=lambda r: r["version"])
    return quote, rev


async def _register_verify_login(
    client: httpx.AsyncClient,
    *,
    email: str,
    full_name: str,
    password: str = "StrongPass#2026!",
) -> dict[str, Any]:
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": full_name},
    )
    assert reg.status_code == 201, reg.text
    verify_token = reg.json()["dev_outbox"]["token"]

    ver = await client.post("/api/v1/auth/verify-email", json={"token": verify_token})
    assert ver.status_code == 200, ver.text

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200, login.text
    data = login.json()
    return {
        "user": data["user"],
        "access_token": data["access_token"],
        "refresh_token": data["refresh_token"],
        "headers": {"Authorization": f"Bearer {data['access_token']}"},
        "email": email,
        "password": password,
    }


async def _setup_workspace_fixture(
    env: GoldenEnv,
    tag: str,
    *,
    default_currency: str = "INR",
    tax_components: list[dict[str, str]] | None = None,
    approval_policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    uid = uuid4().hex[:8]
    email = f"owner-{tag}-{uid}@fictional-qa.example.com"
    async with _client(env) as client:
        auth = await _register_verify_login(client, email=email, full_name=f"Owner {tag}")
        ws_res = await client.post(
            "/api/v1/workspaces",
            headers=auth["headers"],
            json={
                "name": f"Kestrel {tag} Supply Pvt Ltd",
                "quote_prefix": f"G{tag.upper()[:4]}",
                "default_currency": default_currency,
                "timezone": "Asia/Kolkata",
                "validity_days": 30,
            },
        )
        assert ws_res.status_code == 201, ws_res.text
        ws_body = ws_res.json()
        token = ws_body["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        if tax_components is not None or approval_policy is not None:
            patch_body: dict[str, Any] = {}
            if tax_components is not None:
                patch_body["tax_components"] = tax_components
            if approval_policy is not None:
                patch_body["approval_policy"] = approval_policy
            upd = await client.patch("/api/v1/workspaces/current", headers=headers, json=patch_body)
            assert upd.status_code == 200, upd.text

        cust_res = await client.post(
            "/api/v1/customers",
            headers=headers,
            json={
                "customer_code": f"CUST-{tag.upper()}-{uid[:4]}",
                "name": f"Aarav {tag} Engineering Works",
                "contact_name": "Neha Kulkarni",
                "contact_email": f"buyer-{tag}-{uid}@fictional-qa.example.com",
                "preferred_currency": default_currency,
                "payment_terms": "Net 30 days",
                "delivery_terms": "Ex-Works Pune",
            },
        )
        assert cust_res.status_code == 201, cust_res.text

        return {
            "org_id": ws_body["workspace"]["_id"],
            "token": token,
            "headers": headers,
            "user_id": auth["user"].get("_id") or auth["user"]["id"],
            "customer_id": cust_res.json()["customer"]["_id"],
            "workspace": ws_body["workspace"],
        }


async def _add_products(
    env: GoldenEnv,
    headers: dict[str, str],
    products: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    created: dict[str, dict[str, Any]] = {}
    async with _client(env) as client:
        for p in products:
            res = await client.post("/api/v1/products", headers=headers, json=p)
            assert res.status_code == 201, res.text
            doc = res.json()["product"]
            created[doc["sku"]] = doc
    return created


async def _create_rfq(
    env: GoldenEnv,
    headers: dict[str, str],
    *,
    customer_id: str | None = None,
    raw_text: str | None = None,
    currency: str | None = None,
    file_tuple: tuple[str, bytes, str] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    async with _client(env) as client:
        merged_headers = {**headers, **(extra_headers or {})}
        if file_tuple is not None:
            data: dict[str, str] = {}
            if customer_id:
                data["customer_id"] = customer_id
            if raw_text:
                data["raw_text"] = raw_text
            if currency:
                data["currency"] = currency
            res = await client.post(
                "/api/v1/rfqs",
                headers=merged_headers,
                data=data,
                files={"files": file_tuple},
            )
        else:
            payload: dict[str, Any] = {}
            if customer_id:
                payload["customer_id"] = customer_id
            if raw_text is not None:
                payload["raw_text"] = raw_text
            if currency:
                payload["currency"] = currency
            res = await client.post("/api/v1/rfqs", headers=merged_headers, json=payload)
        return res.status_code, res.json()


async def _invite_and_accept_member(
    env: GoldenEnv,
    owner_headers: dict[str, str],
    *,
    email: str,
    full_name: str,
    roles: list[str],
    can_download_exports: bool = True,
) -> dict[str, Any]:
    async with _client(env) as client:
        user_auth = await _register_verify_login(client, email=email, full_name=full_name)
        inv = await client.post(
            "/api/v1/members/invite",
            headers=owner_headers,
            json={"email": email, "roles": roles, "can_download_exports": can_download_exports},
        )
        assert inv.status_code == 201, inv.text
        invite_token = inv.json()["dev_outbox"]["token"]

        acc = await client.post(
            "/api/v1/members/accept-invite",
            headers=user_auth["headers"],
            json={"token": invite_token},
        )
        assert acc.status_code == 200, acc.text
        acc_data = acc.json()
        new_token = acc_data["access_token"]
        mem_list = await client.get("/api/v1/members", headers=owner_headers)
        assert mem_list.status_code == 200
        member_row = next(m for m in mem_list.json()["members"] if m["email"].lower() == email.lower())
        return {
            "user_id": user_auth["user"].get("_id") or user_auth["user"]["id"],
            "email": email,
            "password": user_auth["password"],
            "member_id": member_row["_id"],
            "token": new_token,
            "headers": {"Authorization": f"Bearer {new_token}"},
        }


def _assert_no_forbidden_substrings(text: str, forbidden: list[str]) -> None:
    lowered = text.lower()
    for term in forbidden:
        assert term.lower() not in lowered, f"Forbidden secret/internal term leaked: {term!r}"


# ---------------------------------------------------------------------------
# Golden 01 - Golden 08: Spec Extraction, Matching, Constraints & Identifiers
# ---------------------------------------------------------------------------


async def test_golden_01_underspecified_ss_bolts_held_for_clarification(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["01"]
    ctx = await _setup_workspace_fixture(golden_env, "01")
    await _add_products(golden_env, ctx["headers"], sc["catalog"])

    code, rfq = await _create_rfq(
        golden_env, ctx["headers"], customer_id=ctx["customer_id"], raw_text=sc["rfq_text"]
    )
    assert code == 201
    line = rfq["lines"][0]
    assert line["match_state"] == sc["expected"]["match_state"]
    assert line["confirmed_product_id"] is None
    assert line.get("converted_pieces") is None

    cands = line["candidates"]
    assert len(cands) >= 2
    assert any("grade" in (c.get("missing_fields") or []) for c in cands)

    async with _client(golden_env) as client:
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        assert q_res.status_code == 400
        assert q_res.json()["error"]["code"] == "UNRESOLVED_LINES"


async def test_golden_02_confirmed_316_spec_and_box_conversion_evidence(golden_env: GoldenEnv) -> None:
    sc01 = golden_env.scenarios["01"]
    sc02 = golden_env.scenarios["02"]
    ctx = await _setup_workspace_fixture(golden_env, "02")
    prods = await _add_products(golden_env, ctx["headers"], sc01["catalog"])

    code, rfq = await _create_rfq(
        golden_env, ctx["headers"], customer_id=ctx["customer_id"], raw_text=sc02["rfq_text"]
    )
    assert code == 201
    line = rfq["lines"][0]
    assert line["match_state"] == sc02["expected"]["match_state"]
    assert line["confirmed_product_id"] is None

    top = line["candidates"][0]
    assert top["product_id"] == prods[sc02["expected"]["matched_sku"]]["_id"]
    assert top["blocked"] is False
    assert str(top["converted_pieces"]) == sc02["expected"]["converted_pieces"]
    assert sc02["expected"]["conversion_evidence_substring"] in (top.get("unit_conversion_note") or "").lower()

    async with _client(golden_env) as client:
        conf = await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{line['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": top["product_id"]},
        )
        assert conf.status_code == 200, conf.text
        conf_line = conf.json()["line"]
        assert conf_line["confirmed_product_id"] == prods[sc02["expected"]["matched_sku"]]["_id"]
        assert Decimal(conf_line["converted_pieces"]) == Decimal(sc02["expected"]["converted_pieces"])


async def test_golden_03_grade_316_vs_304_blocked_regardless_of_score(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["03"]
    ctx = await _setup_workspace_fixture(golden_env, "03")
    prods = await _add_products(golden_env, ctx["headers"], sc["catalog"])

    code, rfq = await _create_rfq(
        golden_env, ctx["headers"], customer_id=ctx["customer_id"], raw_text=sc["rfq_text"]
    )
    assert code == 201
    line = rfq["lines"][0]
    assert line["confirmed_product_id"] is None
    assert line["match_state"] in ("needs_confirmation", "conflict", "no_match")

    cand = line["candidates"][0]
    assert cand["blocked"] is True
    assert sc["expected"]["block_reason"] in cand["reason_codes"]
    assert len(cand["block_reasons"]) >= 1

    async with _client(golden_env) as client:
        c_res = await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{line['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prods["G03-M10X35-304"]["_id"]},
        )
        assert c_res.status_code == 400
        assert c_res.json()["error"]["code"] == "BLOCKED_CANDIDATE"


async def test_golden_04_exact_mpn_with_conflicting_length_blocked(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["04"]
    ctx = await _setup_workspace_fixture(golden_env, "04")
    await _add_products(golden_env, ctx["headers"], sc["catalog"])

    code, rfq = await _create_rfq(
        golden_env, ctx["headers"], customer_id=ctx["customer_id"], raw_text=sc["rfq_text"]
    )
    assert code == 201
    line = rfq["lines"][0]
    assert line["confirmed_product_id"] is None
    cand = line["candidates"][0]
    assert cand["blocked"] is True
    assert sc["expected"]["block_reason"] in cand["reason_codes"]
    assert len(cand["block_reasons"]) >= 1
    comps = {c["attribute"]: c for c in cand["attribute_comparisons"]}
    assert comps[sc["expected"]["conflict_attribute"]]["status"] == sc["expected"]["conflict_status"]


async def test_golden_05_40mm_vs_4cm_traceable_metric_conversion(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["05"]
    ctx = await _setup_workspace_fixture(golden_env, "05")
    prods = await _add_products(golden_env, ctx["headers"], sc["catalog"])

    code, rfq = await _create_rfq(
        golden_env, ctx["headers"], customer_id=ctx["customer_id"], raw_text=sc["rfq_text"]
    )
    assert code == 201
    line = rfq["lines"][0]
    top = line["candidates"][0]
    assert top["product_id"] == prods[sc["expected"]["matched_sku"]]["_id"]
    assert top["blocked"] is False
    assert sc["expected"]["reason_code"] in top["reason_codes"]

    comps = {c["attribute"]: c for c in top["attribute_comparisons"]}
    assert comps["length_mm"]["status"] == sc["expected"]["attribute_status"]
    assert "cm" in (comps["length_mm"].get("note") or "").lower()


async def test_golden_06_incompatible_threads_bsp_vs_npt_blocked(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["06"]
    ctx = await _setup_workspace_fixture(golden_env, "06")
    await _add_products(golden_env, ctx["headers"], sc["catalog"])

    code, rfq = await _create_rfq(
        golden_env, ctx["headers"], customer_id=ctx["customer_id"], raw_text=sc["rfq_text"]
    )
    assert code == 201
    line = rfq["lines"][0]
    assert line["confirmed_product_id"] is None
    non_blocked = [c for c in line["candidates"] if not c["blocked"]]
    assert len(non_blocked) == sc["expected"]["non_blocked_candidates"]
    assert any(sc["expected"]["block_reason"] in c["reason_codes"] for c in line["candidates"])
    assert any(len(c["block_reasons"]) >= 1 for c in line["candidates"])


async def test_golden_07_two_compatible_tied_candidates_need_confirmation(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["07"]
    ctx = await _setup_workspace_fixture(golden_env, "07")
    prods = await _add_products(golden_env, ctx["headers"], sc["catalog"])

    code, rfq = await _create_rfq(
        golden_env, ctx["headers"], customer_id=ctx["customer_id"], raw_text=sc["rfq_text"]
    )
    assert code == 201
    line = rfq["lines"][0]
    assert line["match_state"] == sc["expected"]["match_state"]
    assert line["confirmed_product_id"] is None

    non_blocked = [c for c in line["candidates"] if not c["blocked"]]
    assert len(non_blocked) >= sc["expected"]["min_non_blocked_candidates"]
    visible_skus = {c["sku"] for c in non_blocked}
    for expected_sku in sc["expected"]["skus_visible"]:
        assert expected_sku in visible_skus

    async with _client(golden_env) as client:
        c_res = await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{line['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prods["G07-BRAND-A"]["_id"]},
        )
        assert c_res.status_code == 200
        updated_line = c_res.json()["line"]
        assert updated_line["match_state"] == "confirmed"
        assert updated_line["confirmed_product_id"] == prods["G07-BRAND-A"]["_id"]


async def test_golden_08_leading_zero_sku_00128_vs_128_distinct(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["08"]
    ctx = await _setup_workspace_fixture(golden_env, "08")
    prods = await _add_products(golden_env, ctx["headers"], sc["catalog"])
    assert "00128" in prods and "128" in prods

    code, rfq = await _create_rfq(
        golden_env, ctx["headers"], customer_id=ctx["customer_id"], raw_text=sc["rfq_text"]
    )
    assert code == 201
    line = rfq["lines"][0]
    assert line["extracted"]["part_code"] == sc["expected"]["extracted_part_code"]
    assert line["candidates"][0]["sku"] == sc["expected"]["matched_sku"]
    assert line["candidates"][0]["product_id"] == prods["00128"]["_id"]
    assert line["candidates"][0]["sku"] != sc["expected"]["not_matched_sku"]


# ---------------------------------------------------------------------------
# Golden 09 - Golden 17: MOQ/Pack, ATP Stock, Pricing, Tax, Margin, Currency
# ---------------------------------------------------------------------------


async def test_golden_09_moq_and_pack_multiple_blocks_until_qty_confirmed(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["09"]
    ctx = await _setup_workspace_fixture(golden_env, "09")
    prods = await _add_products(golden_env, ctx["headers"], [sc["product"]])
    prod = prods[sc["product"]["sku"]]

    _, rfq = await _create_rfq(
        golden_env,
        ctx["headers"],
        customer_id=ctx["customer_id"],
        raw_text=f"1. {prod['name']} - {sc['requested_qty']} pcs",
    )
    line = rfq["lines"][0]

    async with _client(golden_env) as client:
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{line['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        assert q_res.status_code == 201, q_res.text
        quote, rev = _extract_quote_and_latest_rev(q_res.json())
        qline = rev["lines"][0]

        assert Decimal(qline["requested_qty"]) == Decimal(sc["expected"]["preserved_requested_qty"])
        assert Decimal(qline["moq_suggested_qty"]) == Decimal(sc["expected"]["suggested_qty"])
        assert any(f["code"] == sc["expected"]["block_code"] for f in rev["policy_flags"])

        sub_blocked = await client.post(
            f"/api/v1/quotes/{quote['_id']}/revisions/1/submit",
            headers=ctx["headers"],
        )
        assert sub_blocked.status_code == 400
        assert sub_blocked.json()["error"]["code"] == "QUOTE_BLOCKED"

        patch_res = await client.patch(
            f"/api/v1/quotes/{quote['_id']}/revisions/1",
            headers=ctx["headers"],
            json={
                "lock_version": rev["lock_version"],
                "lines": [
                    {
                        "rfq_line_id": qline["rfq_line_id"],
                        "quoted_qty": sc["expected"]["suggested_qty"],
                        "qty_change_confirmed": True,
                    }
                ],
            },
        )
        assert patch_res.status_code == 200, patch_res.text
        _, patched_rev = _extract_quote_and_latest_rev(patch_res.json())
        patched_line = patched_rev["lines"][0]
        assert Decimal(patched_line["requested_qty"]) == Decimal(105)
        assert Decimal(patched_line["quoted_qty"]) == Decimal(120)
        assert patched_line["qty_change_confirmed"] is True
        assert not [f for f in patched_rev["policy_flags"] if f["severity"] == "blocking"]

        sub_ok = await client.post(
            f"/api/v1/quotes/{quote['_id']}/revisions/1/submit",
            headers=ctx["headers"],
        )
        assert sub_ok.status_code == 200, sub_ok.text


async def test_golden_10_stock_atp_60_vs_requested_100_shows_40_shortage(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["10"]
    ctx = await _setup_workspace_fixture(golden_env, "10")
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G10-BOLT-ATP",
                "name": "Hex Bolt M12 x 50 mm DIN 933 SS 304",
                "description": "Metric Hex Bolt M12 x 50 mm DIN 933 SS 304",
                "family": "fastener",
                "standard": "DIN 933",
                "material": "SS",
                "grade": "304",
                "dimensions": {"diameter_mm": "12", "length_mm": "50"},
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "18.00",
                "standard_price": "28.00",
                "currency": "INR",
            }
        ],
    )
    prod = prods["G10-BOLT-ATP"]

    async with _client(golden_env) as client:
        stk = await client.post(
            "/api/v1/stock/snapshot",
            headers=ctx["headers"],
            json={
                "product_id": prod["_id"],
                "location": "Pune Main",
                "on_hand": sc["stock_on_hand"],
                "reserved": sc["stock_reserved"],
                "lead_time_days": 5,
            },
        )
        assert stk.status_code == 201, stk.text
        assert Decimal(stk.json()["snapshot"]["available_to_promise"]) == Decimal(sc["expected"]["atp_qty"])

        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text=f"1. Hex Bolt M12 x 50 mm DIN 933 SS 304 - {sc['requested_qty']} pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        assert q_res.status_code == 201
        _, rev = _extract_quote_and_latest_rev(q_res.json())
        qline = rev["lines"][0]
        assert Decimal(qline["stock_available"]) == Decimal(sc["expected"]["atp_qty"])
        assert Decimal(qline["stock_shortage"]) == Decimal(sc["expected"]["shortage_qty"])
        assert Decimal(qline["stock_shortage"]) > Decimal(0)


async def test_golden_11_customer_price_agreement_beats_standard_with_ref(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["11"]
    ctx = await _setup_workspace_fixture(golden_env, "11")
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G11-VALVE-01",
                "name": "Ball Valve 1 inch SS 316 Full Bore",
                "description": "Industrial Ball Valve 1 inch Stainless Steel 316 Full Bore",
                "family": "fitting",
                "material": "SS",
                "grade": "316",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "30.00",
                "standard_price": sc["standard_price"],
                "currency": "INR",
            }
        ],
    )
    prod = prods["G11-VALVE-01"]
    now = datetime.now(UTC)

    async with _client(golden_env) as client:
        pb = await client.post(
            "/api/v1/price-books",
            headers=ctx["headers"],
            json={
                "name": "Aarav Annual Rate Contract",
                "kind": "customer_agreement",
                "customer_id": ctx["customer_id"],
                "currency": "INR",
                "effective_from": (now - timedelta(days=5)).isoformat(),
                "effective_to": (now + timedelta(days=30)).isoformat(),
                "active": True,
                "reference_code": sc["reference_code"],
                "rules": [{"product_id": prod["_id"], "sku": prod["sku"], "min_qty": "1", "unit_price": sc["agreement_price"]}],
            },
        )
        assert pb.status_code == 201, pb.text

        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text="1. G11-VALVE-01 Ball Valve 1 inch SS 316 - 20 pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        assert q_res.status_code == 201
        _, rev = _extract_quote_and_latest_rev(q_res.json())
        qline = rev["lines"][0]
        assert qline["unit_price"] == sc["expected"]["unit_price"]
        assert qline["price_source"] == sc["expected"]["price_source"]
        assert qline["price_reference"] == sc["expected"]["price_book_ref"]


async def test_golden_12_expired_price_book_without_standard_price_blocks(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["12"]
    ctx = await _setup_workspace_fixture(golden_env, "12")
    prods = await _add_products(golden_env, ctx["headers"], [sc["product"]])
    prod = prods[sc["product"]["sku"]]
    now = datetime.now(UTC)

    async with _client(golden_env) as client:
        pb = await client.post(
            "/api/v1/price-books",
            headers=ctx["headers"],
            json={
                "name": "Expired Gasket Schedule",
                "kind": "customer_agreement",
                "customer_id": ctx["customer_id"],
                "currency": "INR",
                "effective_from": (now - timedelta(days=60)).isoformat(),
                "effective_to": (now - timedelta(days=1)).isoformat(),
                "active": True,
                "reference_code": "EXP-2025",
                "rules": [{"product_id": prod["_id"], "sku": prod["sku"], "min_qty": "1", "unit_price": "140.00"}],
            },
        )
        assert pb.status_code == 201

        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text=f"1. {prod['sku']} Custom Gasket Sheet 3mm PTFE - 10 pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        assert q_res.status_code == 201
        quote, rev = _extract_quote_and_latest_rev(q_res.json())
        assert any(f["code"] == sc["expected"]["block_code"] for f in rev["policy_flags"])

        sub_res = await client.post(
            f"/api/v1/quotes/{quote['_id']}/revisions/1/submit",
            headers=ctx["headers"],
        )
        assert sub_res.status_code == sc["expected"]["submit_or_issue_status"]
        assert sub_res.json()["error"]["code"] == "QUOTE_BLOCKED"


async def test_golden_13_exact_decimal_quote_totals_and_tax(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["13"]
    ctx = await _setup_workspace_fixture(
        golden_env, "13", tax_components=sc["tax_components"]
    )
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G13-UNIT50",
                "name": "Precision Flange Coupling M12",
                "description": "Precision Flange Coupling M12 Machined",
                "family": "fitting",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "30.00",
                "standard_price": sc["unit_price"],
                "currency": "INR",
            }
        ],
    )
    prod = prods["G13-UNIT50"]

    async with _client(golden_env) as client:
        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text=f"1. G13-UNIT50 Precision Flange Coupling M12 - {sc['qty']} pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={
                "rfq_id": rfq["rfq"]["_id"],
                "allow_partial": False,
                "discount_pct_default": sc["discount_pct"],
                "tax_components": sc["tax_components"],
            },
        )
        assert q_res.status_code == 201, q_res.text
        _, rev = _extract_quote_and_latest_rev(q_res.json())
        for field in ("gross_subtotal", "discount_total", "net_subtotal", "tax_total", "grand_total"):
            assert rev["totals"][field] == sc["expected"][field]


async def test_golden_14_split_cgst_sgst_9_pct_without_double_tax(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["14"]
    ctx = await _setup_workspace_fixture(
        golden_env, "14", tax_components=sc["tax_components"]
    )
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G14-UNIT50",
                "name": "Machined Shaft Collar 25mm",
                "description": "Machined Shaft Collar 25mm Steel",
                "family": "hardware",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "30.00",
                "standard_price": "50.00",
                "currency": "INR",
            }
        ],
    )
    prod = prods["G14-UNIT50"]

    async with _client(golden_env) as client:
        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text="1. G14-UNIT50 Machined Shaft Collar 25mm - 100 pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={
                "rfq_id": rfq["rfq"]["_id"],
                "allow_partial": False,
                "discount_pct_default": "10",
                "tax_components": sc["tax_components"],
            },
        )
        assert q_res.status_code == 201
        _, rev = _extract_quote_and_latest_rev(q_res.json())
        assert rev["totals"]["net_subtotal"] == sc["expected"]["net_subtotal"]
        assert rev["totals"]["tax_total"] == sc["expected"]["tax_total"]
        assert rev["totals"]["grand_total"] == sc["expected"]["grand_total"]
        assert len(rev["totals"]["tax_breakdown"]) == 2
        assert rev["totals"]["tax_breakdown"][0]["name"] == "CGST"
        assert rev["totals"]["tax_breakdown"][0]["amount"] == "405.00"
        assert rev["totals"]["tax_breakdown"][1]["name"] == "SGST"
        assert rev["totals"]["tax_breakdown"][1]["amount"] == "405.00"


async def test_golden_15_margin_below_floor_requires_approval(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["15"]
    ctx = await _setup_workspace_fixture(
        golden_env,
        "15",
        approval_policy={"min_margin_pct": sc["min_margin_pct"], "solo_self_approve_allowed": False, "require_distinct_approver": True},
    )
    approver = await _invite_and_accept_member(
        golden_env,
        ctx["headers"],
        email=f"approver-15-{uuid4().hex[:6]}@fictional-qa.example.com",
        full_name="Policy Approver",
        roles=["approver"],
    )
    rep = await _invite_and_accept_member(
        golden_env,
        ctx["headers"],
        email=f"rep-15-{uuid4().hex[:6]}@fictional-qa.example.com",
        full_name="Sales Rep",
        roles=["sales_rep"],
    )
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G15-LOWMARGIN",
                "name": "Bronze Bushing Sleeve 20x28",
                "description": "Bronze Bushing Sleeve 20x28 Machined",
                "family": "hardware",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": sc["cost"],
                "standard_price": sc["unit_price"],
                "currency": "INR",
            }
        ],
    )
    prod = prods["G15-LOWMARGIN"]

    async with _client(golden_env) as client:
        _, rfq = await _create_rfq(
            golden_env,
            rep["headers"],
            customer_id=ctx["customer_id"],
            raw_text=f"1. G15-LOWMARGIN Bronze Bushing Sleeve 20x28 - {sc['qty']} pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=rep["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=rep["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        assert q_res.status_code == 201
        qid = q_res.json()["quote"]["_id"]

        owner_q = await client.get(f"/api/v1/quotes/{qid}", headers=ctx["headers"])
        _, owner_rev = _extract_quote_and_latest_rev(owner_q.json())
        assert owner_rev["totals"]["margin_pct"] == sc["expected"]["margin_pct"]
        assert any(f["code"] == sc["expected"]["flag_code"] for f in owner_rev["policy_flags"])

        sub_res = await client.post(f"/api/v1/quotes/{qid}/revisions/1/submit", headers=rep["headers"])
        assert sub_res.status_code == 200
        _, sub_rev = _extract_quote_and_latest_rev(sub_res.json())
        assert sub_rev["status"] == sc["expected"]["status_after_submit"]

        issue_blocked = await client.post(f"/api/v1/quotes/{qid}/revisions/1/issue", headers=ctx["headers"])
        assert issue_blocked.status_code == 400
        assert issue_blocked.json()["error"]["code"] == "APPROVAL_REQUIRED"

        app_res = await client.post(
            f"/api/v1/quotes/{qid}/revisions/1/approve",
            headers=approver["headers"],
            json={"comment": "Strategic customer retention approved"},
        )
        assert app_res.status_code == 200
        _, app_rev = _extract_quote_and_latest_rev(app_res.json())
        assert app_rev["status"] == "approved"


async def test_golden_16_half_up_rounding_0_05_at_10_pct_tax(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["16"]
    ctx = await _setup_workspace_fixture(
        golden_env, "16", tax_components=sc["tax_components"]
    )
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G16-MICRO-PIN",
                "name": "Micro Dowel Pin 1x4mm",
                "description": "Precision Micro Dowel Pin 1x4mm Alloy Steel",
                "family": "hardware",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "0.02",
                "standard_price": sc["unit_price"],
                "currency": "INR",
            }
        ],
    )
    prod = prods["G16-MICRO-PIN"]

    async with _client(golden_env) as client:
        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text="1. G16-MICRO-PIN Micro Dowel Pin 1x4mm - 1 pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={
                "rfq_id": rfq["rfq"]["_id"],
                "allow_partial": False,
                "tax_components": sc["tax_components"],
            },
        )
        assert q_res.status_code == 201
        _, rev = _extract_quote_and_latest_rev(q_res.json())
        assert rev["totals"]["net_subtotal"] == sc["expected"]["net_subtotal"]
        assert rev["totals"]["tax_total"] == sc["expected"]["tax_total"]
        assert rev["totals"]["grand_total"] == sc["expected"]["grand_total"]


async def test_golden_17_usd_price_on_inr_quote_blocked(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["17"]
    ctx = await _setup_workspace_fixture(golden_env, "17", default_currency=sc["quote_currency"])
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G17-USD-BEARING",
                "name": "Deep Groove Bearing 6205-2RS Imported",
                "description": "Deep Groove Ball Bearing 6205-2RS USD Imported",
                "family": "bearing",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "8.00",
                "standard_price": sc["unit_price"],
                "currency": sc["product_currency"],
            }
        ],
    )
    prod = prods["G17-USD-BEARING"]

    async with _client(golden_env) as client:
        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text="1. G17-USD-BEARING Deep Groove Bearing 6205-2RS - 10 pcs",
            currency="INR",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False, "currency": "INR"},
        )
        assert q_res.status_code == 201
        quote, rev = _extract_quote_and_latest_rev(q_res.json())
        assert any(f["code"] == sc["expected"]["block_code"] for f in rev["policy_flags"])

        sub_res = await client.post(
            f"/api/v1/quotes/{quote['_id']}/revisions/1/submit",
            headers=ctx["headers"],
        )
        assert sub_res.status_code == sc["expected"]["submit_blocked_status"]
        assert sub_res.json()["error"]["code"] == "QUOTE_BLOCKED"


# ---------------------------------------------------------------------------
# Golden 18 - Golden 23: OCR Gate, Idempotency, Partial Quotes, Revisions, Concurrency, RBAC
# ---------------------------------------------------------------------------


async def test_golden_18_scanned_illegible_quantity_requires_human_confirmation(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["18"]
    sc01 = golden_env.scenarios["01"]
    ctx = await _setup_workspace_fixture(golden_env, "18")
    prods = await _add_products(golden_env, ctx["headers"], [sc01["catalog"][1]])
    prod = prods["G01-M8X40-316"]

    scan_bytes = Path(sc["scan_file"]).read_bytes()
    code, rfq = await _create_rfq(
        golden_env,
        ctx["headers"],
        customer_id=ctx["customer_id"],
        file_tuple=("golden_illegible_scan.png", scan_bytes, "image/png"),
    )
    assert code == 201
    line = rfq["lines"][0]
    assert line["requires_ocr_confirmation"] is True
    assert line["extracted"]["qty"] is None

    async with _client(golden_env) as client:
        bad_confirm = await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{line['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        assert bad_confirm.status_code == 400
        assert bad_confirm.json()["error"]["code"] == "OCR_CONFIRMATION_REQUIRED"

        patch_res = await client.patch(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{line['_id']}",
            headers=ctx["headers"],
            json={
                "qty": "50",
                "unit": "pcs",
                "ocr_confirmed": True,
                "reason": "Verified handwritten 50 pcs with buyer",
                "lock_version": line["lock_version"],
            },
        )
        assert patch_res.status_code == 200, patch_res.text
        updated_line = patch_res.json()["line"]
        assert updated_line["requires_ocr_confirmation"] is False
        assert updated_line["extracted"]["qty"] == "50"

        ok_confirm = await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{line['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        assert ok_confirm.status_code == 200


async def test_golden_19_duplicate_upload_and_idempotency_keys(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["19"]
    sc01 = golden_env.scenarios["01"]
    ctx = await _setup_workspace_fixture(golden_env, "19")
    prods = await _add_products(golden_env, ctx["headers"], [sc01["catalog"][1]])
    prod = prods["G01-M8X40-316"]

    rfq_payload = b"1. G01-M8X40-316 Hex Bolt M8 x 40 mm DIN 933 SS 316 - 50 pcs\n"
    idem_rfq = f"rfq-idem-{uuid4().hex}"
    code1, rfq1 = await _create_rfq(
        golden_env,
        ctx["headers"],
        customer_id=ctx["customer_id"],
        file_tuple=("rfq.txt", rfq_payload, "text/plain"),
        extra_headers={"Idempotency-Key": idem_rfq},
    )
    assert code1 == 201
    code2, rfq2 = await _create_rfq(
        golden_env,
        ctx["headers"],
        customer_id=ctx["customer_id"],
        file_tuple=("rfq.txt", rfq_payload, "text/plain"),
        extra_headers={"Idempotency-Key": idem_rfq},
    )
    assert code2 == 201
    assert rfq2["rfq"]["_id"] == rfq1["rfq"]["_id"]
    assert len(rfq2["lines"]) == len(rfq1["lines"]) == 1

    async with _client(golden_env) as client:
        dup_res = await client.post(
            f"/api/v1/rfqs/{rfq1['rfq']['_id']}/documents",
            headers=ctx["headers"],
            files={"files": ("rfq_copy.txt", rfq_payload, "text/plain")},
        )
        assert dup_res.status_code == sc["expected"]["duplicate_doc_status"]
        assert dup_res.json()["error"]["code"] == sc["expected"]["duplicate_doc_code"]

        await client.post(
            f"/api/v1/rfqs/{rfq1['rfq']['_id']}/lines/{rfq1['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq1["rfq"]["_id"], "allow_partial": False},
        )
        qid = q_res.json()["quote"]["_id"]
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/submit", headers=ctx["headers"])
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/approve", headers=ctx["headers"], json={})

        idem_issue = f"issue-idem-{uuid4().hex}"
        iss1 = await client.post(
            f"/api/v1/quotes/{qid}/revisions/1/issue",
            headers={**ctx["headers"], "Idempotency-Key": idem_issue},
        )
        iss2 = await client.post(
            f"/api/v1/quotes/{qid}/revisions/1/issue",
            headers={**ctx["headers"], "Idempotency-Key": idem_issue},
        )
        assert iss1.status_code == 200 and iss2.status_code == 200
        assert iss1.json()["quote"]["quote_number"] == iss2.json()["quote"]["quote_number"]
        counter_id = f"{ctx['org_id']}:quote:{ctx['workspace']['quote_prefix']}"
        counter = await golden_env.db.counters.find_one({"_id": counter_id})
        assert counter is not None and counter["seq"] == 1


async def test_golden_20_partial_quote_10_lines_8_confirmed_2_unresolved(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["20"]
    sc01 = golden_env.scenarios["01"]
    ctx = await _setup_workspace_fixture(golden_env, "20")
    catalog = [
        {
            "sku": f"G20-ITEM-{i:02d}",
            "name": f"Precision Pin Type {i:02d} SS 304",
            "description": f"Precision Pin Type {i:02d} Stainless Steel 304",
            "family": "hardware",
            "selling_unit": "pcs",
            "moq": "1",
            "pack_multiple": "1",
            "cost": "10.00",
            "standard_price": "18.00",
            "currency": "INR",
        }
        for i in range(1, 9)
    ] + sc01["catalog"]
    prods = await _add_products(golden_env, ctx["headers"], catalog)

    rfq_lines_txt = [f"{i}. G20-ITEM-{i:02d} Precision Pin Type {i:02d} - 10 pcs" for i in range(1, 9)]
    rfq_lines_txt.append("9. M8 x 40 SS bolts, 2 boxes")
    rfq_lines_txt.append("10. M8 x 40 SS bolts, 3 boxes")
    _, rfq = await _create_rfq(
        golden_env,
        ctx["headers"],
        customer_id=ctx["customer_id"],
        raw_text="\n".join(rfq_lines_txt),
    )
    assert len(rfq["lines"]) == sc["total_lines"]

    async with _client(golden_env) as client:
        for i in range(8):
            ln = rfq["lines"][i]
            await client.post(
                f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{ln['_id']}/confirm",
                headers=ctx["headers"],
                json={"product_id": prods[f"G20-ITEM-{i + 1:02d}"]["_id"]},
            )

        full_q = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        assert full_q.status_code == sc["expected"]["full_quote_status"]
        assert full_q.json()["error"]["code"] == sc["expected"]["full_quote_code"]

        no_reason = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": True, "partial_reason": ""},
        )
        assert no_reason.status_code == sc["expected"]["missing_reason_status"]
        assert no_reason.json()["error"]["code"] == sc["expected"]["missing_reason_code"]

        part_q = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={
                "rfq_id": rfq["rfq"]["_id"],
                "allow_partial": True,
                "partial_reason": sc["partial_reason"],
            },
        )
        assert part_q.status_code == 201, part_q.text
        qdoc, rev = _extract_quote_and_latest_rev(part_q.json())
        assert rev["is_partial"] is True
        assert rev["partial_reason"] == sc["partial_reason"]
        assert len(rev["lines"]) == sc["expected"]["quoted_lines_count"]
        assert len(rev["excluded_lines"]) == sc["expected"]["excluded_lines_count"]
        assert any(f["code"] == "PARTIAL_QUOTE" for f in rev["policy_flags"])

        sub = await client.post(f"/api/v1/quotes/{qdoc['_id']}/revisions/1/submit", headers=ctx["headers"])
        assert sub.status_code == 200
        _, sub_rev = _extract_quote_and_latest_rev(sub.json())
        assert sub_rev["status"] == sc["expected"]["status_after_submit"]

        iss_early = await client.post(f"/api/v1/quotes/{qdoc['_id']}/revisions/1/issue", headers=ctx["headers"])
        assert iss_early.status_code == 400
        assert iss_early.json()["error"]["code"] == "APPROVAL_REQUIRED"


async def test_golden_21_post_approval_price_edit_forks_new_revision_keeping_v1_intact(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["21"]
    ctx = await _setup_workspace_fixture(golden_env, "21")
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G21-WASHER-10",
                "name": "Spring Lock Washer M10 SS 316",
                "description": "Spring Lock Washer M10 Stainless Steel 316",
                "family": "fastener",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "2.00",
                "standard_price": "5.00",
                "currency": "INR",
            }
        ],
    )
    prod = prods["G21-WASHER-10"]

    async with _client(golden_env) as client:
        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text="1. G21-WASHER-10 Spring Lock Washer M10 SS 316 - 100 pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        qid = q_res.json()["quote"]["_id"]
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/submit", headers=ctx["headers"])
        app1 = await client.post(f"/api/v1/quotes/{qid}/revisions/1/approve", headers=ctx["headers"], json={})
        assert app1.status_code == 200
        _, v1_before = _extract_quote_and_latest_rev(app1.json(), version=1)
        v1_total_before = v1_before["totals"]["grand_total"]

        fork = await client.patch(
            f"/api/v1/quotes/{qid}/revisions/1",
            headers=ctx["headers"],
            json={
                "lock_version": v1_before["lock_version"],
                "lines": [{"rfq_line_id": v1_before["lines"][0]["rfq_line_id"], "unit_price": "6.50"}],
            },
        )
        assert fork.status_code == 200, fork.text
        q_after_fork = fork.json()["quote"]
        assert q_after_fork["current_version"] == 2
        revs = {r["version"]: r for r in q_after_fork["revisions"]}
        assert revs[1]["totals"]["grand_total"] == v1_total_before
        assert revs[1]["lines"][0]["unit_price"] == "5.00"
        assert revs[2]["status"] == sc["expected"]["v2_status"]
        assert revs[2]["lines"][0]["unit_price"] == "6.50"

        iss_v2_blocked = await client.post(f"/api/v1/quotes/{qid}/revisions/2/issue", headers=ctx["headers"])
        assert iss_v2_blocked.status_code == 400

        await client.post(f"/api/v1/quotes/{qid}/revisions/2/submit", headers=ctx["headers"])
        await client.post(f"/api/v1/quotes/{qid}/revisions/2/approve", headers=ctx["headers"], json={})
        iss_v2 = await client.post(f"/api/v1/quotes/{qid}/revisions/2/issue", headers=ctx["headers"])
        assert iss_v2.status_code == 200
        revs_final = {r["version"]: r for r in iss_v2.json()["quote"]["revisions"]}
        assert revs_final[1]["status"] == sc["expected"]["v1_status_after_v2_issued"]
        assert revs_final[2]["status"] == "issued"


async def test_golden_22_concurrent_edit_and_concurrent_issue_409_conflict(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["22"]
    ctx = await _setup_workspace_fixture(golden_env, "22")
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G22-CONC-NUT",
                "name": "Hex Nut M12 DIN 934 SS 304",
                "description": "Hex Nut M12 DIN 934 Stainless Steel 304",
                "family": "fastener",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "4.00",
                "standard_price": "8.00",
                "currency": "INR",
            }
        ],
    )
    prod = prods["G22-CONC-NUT"]

    async with _client(golden_env) as client:
        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text="1. G22-CONC-NUT Hex Nut M12 DIN 934 SS 304 - 50 pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        quote, v1 = _extract_quote_and_latest_rev(q_res.json())
        qid = quote["_id"]
        stale_lock = v1["lock_version"]

        p1 = await client.patch(
            f"/api/v1/quotes/{qid}/revisions/1",
            headers=ctx["headers"],
            json={"lock_version": stale_lock, "customer_terms": ["Dispatch in 3 days"]},
        )
        assert p1.status_code == 200

        p_stale = await client.patch(
            f"/api/v1/quotes/{qid}/revisions/1",
            headers=ctx["headers"],
            json={"lock_version": stale_lock, "customer_terms": ["Overwrite terms"]},
        )
        assert p_stale.status_code == sc["expected"]["stale_edit_status"]
        assert p_stale.json()["error"]["code"] == sc["expected"]["stale_edit_code"]

        await client.post(f"/api/v1/quotes/{qid}/revisions/1/submit", headers=ctx["headers"])
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/approve", headers=ctx["headers"], json={})

        async def _fire_issue() -> httpx.Response:
            async with _client(golden_env) as c:
                return await c.post(f"/api/v1/quotes/{qid}/revisions/1/issue", headers=ctx["headers"])

        r1, r2 = await asyncio.gather(_fire_issue(), _fire_issue())
        statuses = sorted([r1.status_code, r2.status_code])
        assert statuses == [200, 409], (r1.text, r2.text)
        conflict_resp = r1 if r1.status_code == 409 else r2
        assert conflict_resp.json()["error"]["code"] == "STALE_VERSION_CONFLICT"

        counter_id = f"{ctx['org_id']}:quote:{ctx['workspace']['quote_prefix']}"
        counter = await golden_env.db.counters.find_one({"_id": counter_id})
        assert counter is not None and counter["seq"] == 1


async def test_golden_23_viewer_rbac_403_and_cross_tenant_isolation(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["23"]
    ctx_a = await _setup_workspace_fixture(golden_env, "23a")
    ctx_b = await _setup_workspace_fixture(golden_env, "23b")
    viewer_a = await _invite_and_accept_member(
        golden_env,
        ctx_a["headers"],
        email=f"viewer-23a-{uuid4().hex[:6]}@fictional-qa.example.com",
        full_name="ReadOnly Viewer",
        roles=["viewer"],
        can_download_exports=False,
    )
    prods = await _add_products(
        golden_env,
        ctx_a["headers"],
        [
            {
                "sku": "G23-ISOLATION",
                "name": "Gasket Ring DN50 PTFE",
                "description": "Gasket Ring DN50 Virgin PTFE",
                "family": "hardware",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "25.00",
                "standard_price": "40.00",
                "currency": "INR",
            }
        ],
    )
    prod = prods["G23-ISOLATION"]

    async with _client(golden_env) as client:
        _, rfq = await _create_rfq(
            golden_env,
            ctx_a["headers"],
            customer_id=ctx_a["customer_id"],
            raw_text="1. G23-ISOLATION Gasket Ring DN50 PTFE - 10 pcs",
        )
        rfq_id = rfq["rfq"]["_id"]
        await client.post(
            f"/api/v1/rfqs/{rfq_id}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx_a["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx_a["headers"],
            json={"rfq_id": rfq_id, "allow_partial": False},
        )
        qid = q_res.json()["quote"]["_id"]
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/submit", headers=ctx_a["headers"])

        v_app = await client.post(
            f"/api/v1/quotes/{qid}/revisions/1/approve",
            headers=viewer_a["headers"],
            json={},
        )
        assert v_app.status_code == sc["expected"]["viewer_approve_status"]
        v_exp = await client.get(
            f"/api/v1/quotes/{qid}/revisions/1/download-pdf",
            headers=viewer_a["headers"],
        )
        assert v_exp.status_code == 403

        for url in (
            f"/api/v1/rfqs/{rfq_id}",
            f"/api/v1/quotes/{qid}",
            f"/api/v1/quotes/{qid}/revisions/1/download-pdf",
            f"/api/v1/quotes/{qid}/revisions/1/download-xlsx",
        ):
            r = await client.get(url, headers=ctx_b["headers"])
            assert r.status_code in sc["expected"]["cross_tenant_statuses"], (url, r.status_code, r.text)


# ---------------------------------------------------------------------------
# Golden 24 - Golden 26: Customer PDF/XLSX Security, 200-Line Multipage, Formula Injection
# ---------------------------------------------------------------------------


async def test_golden_24_customer_pdf_and_xlsx_zero_internal_leakage(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["24"]
    ctx = await _setup_workspace_fixture(
        golden_env, "24", tax_components=[{"name": "GST", "rate_pct": "18"}]
    )
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G24-VALVE-PRO",
                "name": "Needle Valve 1/4 NPT SS 316",
                "description": "High Pressure Needle Valve 1/4 NPT Stainless Steel 316",
                "family": "fitting",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "67.50",
                "standard_price": "150.00",
                "currency": "INR",
            }
        ],
    )
    prod = prods["G24-VALVE-PRO"]

    async with _client(golden_env) as client:
        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text="1. G24-VALVE-PRO Needle Valve 1/4 NPT SS 316 - 10 pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        quote, rev1 = _extract_quote_and_latest_rev(q_res.json())
        qid = quote["_id"]
        await client.patch(
            f"/api/v1/quotes/{qid}/revisions/1",
            headers=ctx["headers"],
            json={
                "lock_version": rev1["lock_version"],
                "internal_notes": sc["internal_notes_marker"],
            },
        )
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/submit", headers=ctx["headers"])
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/approve", headers=ctx["headers"], json={})
        iss = await client.post(f"/api/v1/quotes/{qid}/revisions/1/issue", headers=ctx["headers"])
        assert iss.status_code == 200
        qno = iss.json()["quote"]["quote_number"]

        pdf_resp = await client.get(f"/api/v1/quotes/{qid}/revisions/1/download-pdf", headers=ctx["headers"])
        assert pdf_resp.status_code == 200
        reader = PdfReader(BytesIO(pdf_resp.content))
        pdf_text = "\n".join(page.extract_text() or "" for page in reader.pages)
        assert qno in pdf_text
        assert "1,500.00" in pdf_text
        assert "1,770.00" in pdf_text
        _assert_no_forbidden_substrings(pdf_text, sc["expected"]["forbidden_substrings"])

        xlsx_resp = await client.get(f"/api/v1/quotes/{qid}/revisions/1/download-xlsx", headers=ctx["headers"])
        assert xlsx_resp.status_code == 200
        wb = openpyxl.load_workbook(BytesIO(xlsx_resp.content), data_only=False)
        xlsx_dump = "\n".join(
            str(cell.value)
            for ws in wb.worksheets
            for row in ws.iter_rows()
            for cell in row
            if cell.value is not None
        )
        assert "1770" in xlsx_dump
        _assert_no_forbidden_substrings(xlsx_dump, sc["expected"]["forbidden_substrings"])


async def test_golden_25_200_line_multipage_pdf_and_xlsx_reconciliation(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["25"]
    ctx = await _setup_workspace_fixture(
        golden_env, "25", tax_components=[{"name": "GST", "rate_pct": "18"}]
    )

    catalog_bytes = Path(sc["csv_file"]).read_bytes()
    rfq_bytes = Path("fixtures/golden/golden_200_rfq.csv").read_bytes()

    async with _client(golden_env) as client:
        prev = await client.post(
            "/api/v1/imports/preview",
            headers=ctx["headers"],
            files={"file": ("golden_200_lines.csv", catalog_bytes, "text/csv")},
        )
        assert prev.status_code == 200, prev.text
        batch_id = prev.json()["batch_id"]
        assert prev.json()["diff_summary"]["valid_rows"] == 200

        comm = await client.post(
            "/api/v1/imports/commit",
            headers=ctx["headers"],
            json={"batch_id": batch_id},
        )
        assert comm.status_code == 200, comm.text

        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            file_tuple=("golden_200_rfq.csv", rfq_bytes, "text/csv"),
        )
        rfq_id = rfq["rfq"]["_id"]
        assert len(rfq["lines"]) == sc["expected"]["line_count"]

        need_ids = [ln["_id"] for ln in rfq["lines"] if ln["match_state"] != "confirmed"]
        if need_ids:
            bc = await client.post(
                f"/api/v1/rfqs/{rfq_id}/lines/bulk-confirm",
                headers=ctx["headers"],
                json={"line_ids": need_ids},
            )
            assert bc.status_code == 200, bc.text

        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq_id, "allow_partial": False},
        )
        assert q_res.status_code == 201, q_res.text
        qdoc, rev = _extract_quote_and_latest_rev(q_res.json())
        qid = qdoc["_id"]
        assert len(rev["lines"]) == 200

        await client.post(f"/api/v1/quotes/{qid}/revisions/1/submit", headers=ctx["headers"])
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/approve", headers=ctx["headers"], json={})
        iss = await client.post(f"/api/v1/quotes/{qid}/revisions/1/issue", headers=ctx["headers"])
        assert iss.status_code == 200

        pdf_resp = await client.get(f"/api/v1/quotes/{qid}/revisions/1/download-pdf", headers=ctx["headers"])
        assert pdf_resp.status_code == 200
        reader = PdfReader(BytesIO(pdf_resp.content))
        assert len(reader.pages) >= sc["expected"]["min_pdf_pages"]
        page_texts = [p.extract_text() or "" for p in reader.pages]
        full_pdf_text = "\n".join(page_texts)

        assert "₹" in full_pdf_text
        header_pages = sum(1 for pt in page_texts if "Item Description" in pt and "Unit Price" in pt)
        assert header_pages >= 2
        for idx in range(1, 201):
            sku_code = f"G25-ITEM-{idx:03d}"
            assert full_pdf_text.count(sku_code) == 1, f"SKU {sku_code} missing or duplicated in PDF"

        xlsx_resp = await client.get(f"/api/v1/quotes/{qid}/revisions/1/download-xlsx", headers=ctx["headers"])
        assert xlsx_resp.status_code == 200
        wb = openpyxl.load_workbook(BytesIO(xlsx_resp.content), data_only=False)
        ws = wb.active
        net_sum = Decimal(0)
        for r in range(7, 207):
            val = ws.cell(row=r, column=11).value
            assert val is not None
            net_sum += Decimal(str(val))
        assert net_sum.quantize(Decimal("0.01")) == Decimal(rev["totals"]["net_subtotal"])


async def test_golden_26_spreadsheet_formula_injection_neutralized_numeric_preserved(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["26"]
    ctx = await _setup_workspace_fixture(
        golden_env, "26", tax_components=[{"name": "GST", "rate_pct": "18"}]
    )

    csv_bytes = Path(sc["csv_file"]).read_bytes()
    rows = list(csv.DictReader(csv_bytes.decode("utf-8").splitlines()))

    async with _client(golden_env) as client:
        prev = await client.post(
            "/api/v1/imports/preview",
            headers=ctx["headers"],
            files={"file": ("formula_catalog.csv", csv_bytes, "text/csv")},
        )
        assert prev.status_code == 200, prev.text
        comm = await client.post(
            "/api/v1/imports/commit",
            headers=ctx["headers"],
            json={"batch_id": prev.json()["batch_id"]},
        )
        assert comm.status_code == 200

        rfq_text = "\n".join(f"{i + 1}. {r['sku']} - 5 pcs" for i, r in enumerate(rows))
        _, rfq = await _create_rfq(
            golden_env, ctx["headers"], customer_id=ctx["customer_id"], raw_text=rfq_text
        )
        for ln in rfq["lines"]:
            if ln["match_state"] != "confirmed":
                await client.post(
                    f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{ln['_id']}/confirm",
                    headers=ctx["headers"],
                    json={"product_id": ln["candidates"][0]["product_id"]},
                )

        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        assert q_res.status_code == 201
        quote, rev1 = _extract_quote_and_latest_rev(q_res.json())
        qid = quote["_id"]

        payload_lines = [
            {"rfq_line_id": ln["rfq_line_id"], "description": rows[idx]["name"]}
            for idx, ln in enumerate(rev1["lines"])
        ]
        patch_res = await client.patch(
            f"/api/v1/quotes/{qid}/revisions/1",
            headers=ctx["headers"],
            json={
                "lock_version": rev1["lock_version"],
                "lines": payload_lines,
                "customer_terms": [
                    "=CMD|' /C calc'!A0",
                    "+SUM(1+1)",
                    "-2+3",
                    "@SUM(A1:A5)",
                ],
            },
        )
        assert patch_res.status_code == 200

        xlsx_resp = await client.get(f"/api/v1/quotes/{qid}/revisions/1/download-xlsx", headers=ctx["headers"])
        assert xlsx_resp.status_code == 200
        wb = openpyxl.load_workbook(BytesIO(xlsx_resp.content), data_only=False)
        ws = wb.active

        found_sanitized = []
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", f"Live formula detected in cell {cell.coordinate}: {cell.value}"
                if isinstance(cell.value, str):
                    assert not cell.value.startswith(("=", "+", "-", "@")), (
                        f"Unsanitized formula prefix in cell {cell.coordinate}: {cell.value!r}"
                    )
                    if cell.value.startswith("'") and cell.value[1:2] in ("=", "+", "-", "@"):
                        found_sanitized.append(cell.value)

        assert len(found_sanitized) >= 4
        for r in range(7, 11):
            for col in (7, 8, 11, 12, 13):
                c = ws.cell(row=r, column=col)
                assert c.data_type == "n", f"Expected numeric data_type='n' at ({r},{col}), got {c.data_type}"


# ---------------------------------------------------------------------------
# Golden 27 - Golden 30: Auth/Member Revocation, ERPNext Failure, Cost Scrub, Expiry
# ---------------------------------------------------------------------------


async def test_golden_27_reset_password_and_remove_member_session_revocation(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["27"]
    ctx = await _setup_workspace_fixture(golden_env, "27")
    email_b = f"member-b-{uuid4().hex[:6]}@fictional-qa.example.com"
    email_c = f"member-c-{uuid4().hex[:6]}@fictional-qa.example.com"
    mem_b = await _invite_and_accept_member(
        golden_env, ctx["headers"], email=email_b, full_name="Member Bravo", roles=["sales_rep"]
    )
    mem_c = await _invite_and_accept_member(
        golden_env, ctx["headers"], email=email_c, full_name="Member Charlie", roles=["sales_rep"]
    )

    async with _client(golden_env) as client:
        fp = await client.post("/api/v1/auth/forgot-password", json={"email": email_b})
        assert fp.status_code == 200
        outbox = await client.get(f"/api/v1/dev/outbox?to_email={email_b}")
        reset_tok = next(m["token"] for m in outbox.json()["messages"] if m["purpose"] == "reset_password")

        rp = await client.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_tok, "new_password": "NewStrongPass#2026!"},
        )
        assert rp.status_code == 200

        reused = await client.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_tok, "new_password": "AnotherPass#2026!"},
        )
        assert reused.status_code == sc["expected"]["reuse_reset_token_status"]

        old_session = await client.get("/api/v1/me", headers=mem_b["headers"])
        assert old_session.status_code == sc["expected"]["old_session_status"]

        relogin = await client.post(
            "/api/v1/auth/login",
            json={"email": email_b, "password": "NewStrongPass#2026!"},
        )
        assert relogin.status_code == 200
        b_new_headers = {"Authorization": f"Bearer {relogin.json()['access_token']}"}
        assert (await client.get("/api/v1/products", headers=b_new_headers)).status_code == 200

        rm = await client.delete(f"/api/v1/members/{mem_b['member_id']}", headers=ctx["headers"])
        assert rm.status_code == 200

        denied = await client.get("/api/v1/products", headers=b_new_headers)
        assert denied.status_code in sc["expected"]["removed_member_status"]
        assert (await client.get("/api/v1/products", headers=mem_c["headers"])).status_code == sc["expected"]["remaining_member_status"]


async def test_golden_28_erpnext_unavailable_preserves_catalog_and_csv_works(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["28"]
    ctx = await _setup_workspace_fixture(golden_env, "28")
    await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G28-EXISTING",
                "name": "Existing Catalog Coupling SS 304",
                "description": "Existing Catalog Coupling SS 304",
                "family": "fitting",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "45.00",
                "standard_price": "99.00",
                "currency": "INR",
            }
        ],
    )

    async with _client(golden_env) as client:
        conn = await client.post(
            "/api/v1/integrations/erpnext/connect",
            headers=ctx["headers"],
            json={
                "base_url": sc["bad_erpnext_url"],
                "api_key": "fake-key-28",
                "api_secret": "fake-secret-28",
            },
        )
        assert conn.status_code == 200

        test_res = await client.post("/api/v1/integrations/erpnext/test", headers=ctx["headers"], json={})
        assert test_res.status_code >= 400 or test_res.json().get("ok") is False

        sync_res = await client.post("/api/v1/integrations/erpnext/sync", headers=ctx["headers"], json={})
        assert sync_res.status_code >= 400 or sync_res.json().get("ok") is False

        prods_after = await client.get("/api/v1/products", headers=ctx["headers"])
        assert prods_after.status_code == 200
        items = prods_after.json()["products"]
        assert len(items) == 1
        assert items[0]["sku"] == "G28-EXISTING"
        assert items[0]["standard_price"] == "99.00"

        csv_data = (
            b"sku,mpn,brand,name,description,family,standard,material,grade,thread,finish,head_style,selling_unit,moq,pack_multiple,cost,standard_price,currency\n"
            b"G28-CSV-OK,MPN-28,VegaFast,CSV Backup Item,Imported via CSV backup while ERPNext down,fastener,DIN 933,SS,304,M8x1.25,Plain,Hex,pcs,1,1,10.00,20.00,INR\n"
        )
        prev = await client.post(
            "/api/v1/imports/preview",
            headers=ctx["headers"],
            files={"file": ("backup.csv", csv_data, "text/csv")},
        )
        assert prev.status_code == 200
        comm = await client.post(
            "/api/v1/imports/commit",
            headers=ctx["headers"],
            json={"batch_id": prev.json()["batch_id"]},
        )
        assert comm.status_code == 200

        prods_csv = await client.get("/api/v1/products", headers=ctx["headers"])
        assert {p["sku"] for p in prods_csv.json()["products"]} == {"G28-EXISTING", "G28-CSV-OK"}


async def test_golden_29_sales_rep_cost_scrubbed_while_margin_policy_runs(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["29"]
    ctx = await _setup_workspace_fixture(
        golden_env,
        "29",
        approval_policy={"min_margin_pct": sc["min_margin_pct"]},
    )
    rep = await _invite_and_accept_member(
        golden_env,
        ctx["headers"],
        email=f"rep-29-{uuid4().hex[:6]}@fictional-qa.example.com",
        full_name="Rep NoCost",
        roles=["sales_rep"],
    )
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G29-COST-HIDDEN",
                "name": "Flange Adapter DN40 SS 316",
                "description": "Flange Adapter DN40 Stainless Steel 316",
                "family": "fitting",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": sc["cost"],
                "standard_price": sc["unit_price"],
                "currency": "INR",
            }
        ],
    )
    prod = prods["G29-COST-HIDDEN"]

    async with _client(golden_env) as client:
        rep_prods = await client.get("/api/v1/products", headers=rep["headers"])
        assert rep_prods.status_code == 200
        assert "cost" not in rep_prods.json()["products"][0]

        _, rfq = await _create_rfq(
            golden_env,
            rep["headers"],
            customer_id=ctx["customer_id"],
            raw_text="1. G29-COST-HIDDEN Flange Adapter DN40 SS 316 - 10 pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=rep["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=rep["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        assert q_res.status_code == 201
        qjson = q_res.json()["quote"]
        qid = qjson["_id"]

        rep_payload_str = json.dumps(qjson)
        for key in sc["expected"]["scrubbed_keys"]:
            assert key not in rep_payload_str

        _, rev = _extract_quote_and_latest_rev(q_res.json())
        assert any(f["code"] == sc["expected"]["server_flag_code"] for f in rev["policy_flags"])

        pdf_resp = await client.get(f"/api/v1/quotes/{qid}/revisions/1/download-pdf", headers=rep["headers"])
        xlsx_resp = await client.get(f"/api/v1/quotes/{qid}/revisions/1/download-xlsx", headers=rep["headers"])
        pdf_txt = "\n".join(p.extract_text() or "" for p in PdfReader(BytesIO(pdf_resp.content)).pages)
        wb = openpyxl.load_workbook(BytesIO(xlsx_resp.content), data_only=False)
        xlsx_txt = "\n".join(
            str(cell.value) for ws in wb.worksheets for row in ws.iter_rows() for cell in row if cell.value is not None
        )
        for forbidden in (sc["cost"], "margin", "unit_cost_snapshot"):
            assert forbidden not in pdf_txt.lower()
            assert forbidden not in xlsx_txt.lower()


async def test_golden_30_issue_blocked_after_expiry_or_material_change_until_renewed(golden_env: GoldenEnv) -> None:
    sc = golden_env.scenarios["30"]
    ctx = await _setup_workspace_fixture(
        golden_env,
        "30",
        approval_policy={"solo_self_approve_allowed": False},
    )
    approver = await _invite_and_accept_member(
        golden_env,
        ctx["headers"],
        email=f"approver-30-{uuid4().hex[:6]}@fictional-qa.example.com",
        full_name="Approver 30",
        roles=["approver"],
    )
    prods = await _add_products(
        golden_env,
        ctx["headers"],
        [
            {
                "sku": "G30-PUMP-SEAL",
                "name": "Mechanical Pump Seal 25mm Carbon/SiC",
                "description": "Mechanical Pump Seal 25mm Carbon vs Silicon Carbide",
                "family": "bearing",
                "selling_unit": "pcs",
                "moq": "1",
                "pack_multiple": "1",
                "cost": "180.00",
                "standard_price": "260.00",
                "currency": "INR",
            }
        ],
    )
    prod = prods["G30-PUMP-SEAL"]

    async with _client(golden_env) as client:
        _, rfq = await _create_rfq(
            golden_env,
            ctx["headers"],
            customer_id=ctx["customer_id"],
            raw_text="1. G30-PUMP-SEAL Mechanical Pump Seal 25mm - 5 pcs",
        )
        await client.post(
            f"/api/v1/rfqs/{rfq['rfq']['_id']}/lines/{rfq['lines'][0]['_id']}/confirm",
            headers=ctx["headers"],
            json={"product_id": prod["_id"]},
        )
        q_res = await client.post(
            "/api/v1/quotes",
            headers=ctx["headers"],
            json={"rfq_id": rfq["rfq"]["_id"], "allow_partial": False},
        )
        qid = q_res.json()["quote"]["_id"]
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/submit", headers=ctx["headers"])
        await client.post(f"/api/v1/quotes/{qid}/revisions/1/approve", headers=approver["headers"], json={})

        patch_prod = await client.patch(
            f"/api/v1/products/{prod['_id']}",
            headers=ctx["headers"],
            json={"lock_version": prod["lock_version"], "standard_price": "310.00"},
        )
        assert patch_prod.status_code == 200
        mat_block = await client.post(f"/api/v1/quotes/{qid}/revisions/1/issue", headers=ctx["headers"])
        assert mat_block.status_code == sc["expected"]["material_change_status"]
        assert mat_block.json()["error"]["code"] == sc["expected"]["material_change_code"]

        await golden_env.db.quote_revisions.update_one(
            {"quote_id": qid, "version": 1},
            {"$set": {"valid_until": datetime.now(UTC) - timedelta(days=2)}},
        )
        exp_block = await client.post(f"/api/v1/quotes/{qid}/revisions/1/issue", headers=ctx["headers"])
        assert exp_block.status_code == sc["expected"]["expired_issue_status"]
        assert exp_block.json()["error"]["code"] == sc["expected"]["expired_issue_code"]

        v2_res = await client.post(f"/api/v1/quotes/{qid}/revisions", headers=ctx["headers"])
        assert v2_res.status_code == 201
        assert v2_res.json()["quote"]["current_version"] == 2
        await client.post(f"/api/v1/quotes/{qid}/revisions/2/submit", headers=ctx["headers"])
        await client.post(f"/api/v1/quotes/{qid}/revisions/2/approve", headers=approver["headers"], json={})
        iss_v2 = await client.post(f"/api/v1/quotes/{qid}/revisions/2/issue", headers=ctx["headers"])
        assert iss_v2.status_code == 200
        _, v2_rev = _extract_quote_and_latest_rev(iss_v2.json(), version=2)
        assert v2_rev["status"] == "issued"
