"""Fictional sample company seed ('Kestrel Fasteners & Hardware Pvt Ltd') + fixture generator."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from pymongo.asynchronous.database import AsyncDatabase

from backend.app.models.schemas import (
    ApprovalPolicy,
    ExtractedLineDraft,
    ExtractionMethod,
    MatchState,
    ProductFamily,
    SourceLocation,
)
from backend.app.services.pricing.calculator import calculate_quote_pricing

CANONICAL_SAMPLE_ORG_ID = "org_sample_kestrel"

_FONTS_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
_FIXTURES_SAMPLE_DIR = Path(__file__).resolve().parents[3] / "fixtures" / "sample"

SAMPLE_CATALOG_ROWS: list[dict[str, Any]] = [
    {
        "sku": "KFH-HEX-M10X40-304",
        "mpn": "DIN933-M10X40-A2",
        "brand": "Kestrel",
        "name": "Hex Bolt M10 x 40 mm DIN 933 SS 304",
        "description": "Metric Hex Head Bolt Full Thread M10 x 40 mm Stainless Steel 304 (A2-70) DIN 933",
        "family": ProductFamily.FASTENER.value,
        "standard": "DIN 933",
        "material": "SS",
        "grade": "304",
        "dimensions": {"diameter_mm": 10.0, "length_mm": 40.0, "pitch_mm": 1.5, "nominal_size": "M10x40"},
        "thread": "M10x1.5",
        "finish": "Passivated",
        "head_style": "Hex",
        "selling_unit": "pcs",
        "unit_conversions": {"box": "50", "carton": "500"},
        "moq": "50",
        "pack_multiple": "50",
        "cost": "11.50",
        "standard_price": "16.50",
        "currency": "INR",
        "stock_on_hand": "2400",
        "stock_reserved": "200",
        "lead_time_days": 2,
    },
    {
        "sku": "KFH-HEX-M10X40-316",
        "mpn": "DIN933-M10X40-A4",
        "brand": "Kestrel",
        "name": "Hex Bolt M10 x 40 mm DIN 933 SS 316",
        "description": "Metric Hex Head Bolt Full Thread M10 x 40 mm Marine Grade Stainless Steel 316 (A4-70) DIN 933",
        "family": ProductFamily.FASTENER.value,
        "standard": "DIN 933",
        "material": "SS",
        "grade": "316",
        "dimensions": {"diameter_mm": 10.0, "length_mm": 40.0, "pitch_mm": 1.5, "nominal_size": "M10x40"},
        "thread": "M10x1.5",
        "finish": "Passivated",
        "head_style": "Hex",
        "selling_unit": "pcs",
        "unit_conversions": {"box": "50", "carton": "500"},
        "moq": "50",
        "pack_multiple": "50",
        "cost": "16.20",
        "standard_price": "23.00",
        "currency": "INR",
        "stock_on_hand": "1100",
        "stock_reserved": "100",
        "lead_time_days": 3,
    },
    {
        "sku": "KFH-SHCS-M8X40-304",
        "mpn": "DIN912-M8X40-A2",
        "brand": "Kestrel",
        "name": "Socket Head Cap Screw M8 x 40 mm DIN 912 SS 304",
        "description": "Allen Socket Head Cap Screw M8 x 40 mm Stainless Steel 304 DIN 912",
        "family": ProductFamily.FASTENER.value,
        "standard": "DIN 912",
        "material": "SS",
        "grade": "304",
        "dimensions": {"diameter_mm": 8.0, "length_mm": 40.0, "pitch_mm": 1.25, "nominal_size": "M8x40"},
        "thread": "M8x1.25",
        "finish": "Plain",
        "head_style": "Socket Cap",
        "selling_unit": "pcs",
        "unit_conversions": {"box": "50"},
        "moq": "50",
        "pack_multiple": "50",
        "cost": "9.20",
        "standard_price": "13.50",
        "currency": "INR",
        "stock_on_hand": "1800",
        "stock_reserved": "150",
        "lead_time_days": 2,
    },
    {
        "sku": "KFH-HEX-M8X40-304",
        "mpn": "DIN933-M8X40-A2",
        "brand": "Kestrel",
        "name": "Hex Bolt M8 x 40 mm DIN 933 SS 304",
        "description": "Metric Hex Bolt M8 x 40 mm Stainless Steel 304 DIN 933",
        "family": ProductFamily.FASTENER.value,
        "standard": "DIN 933",
        "material": "SS",
        "grade": "304",
        "dimensions": {"diameter_mm": 8.0, "length_mm": 40.0, "pitch_mm": 1.25, "nominal_size": "M8x40"},
        "thread": "M8x1.25",
        "finish": "Passivated",
        "head_style": "Hex",
        "selling_unit": "pcs",
        "unit_conversions": {"box": "50"},
        "moq": "50",
        "pack_multiple": "50",
        "cost": "7.40",
        "standard_price": "11.00",
        "currency": "INR",
        "stock_on_hand": "3200",
        "stock_reserved": "200",
        "lead_time_days": 2,
    },
    {
        "sku": "KFH-HEX-M8X40-316",
        "mpn": "DIN933-M8X40-A4",
        "brand": "Kestrel",
        "name": "Hex Bolt M8 x 40 mm DIN 933 SS 316",
        "description": "Metric Hex Bolt M8 x 40 mm Stainless Steel 316 DIN 933",
        "family": ProductFamily.FASTENER.value,
        "standard": "DIN 933",
        "material": "SS",
        "grade": "316",
        "dimensions": {"diameter_mm": 8.0, "length_mm": 40.0, "pitch_mm": 1.25, "nominal_size": "M8x40"},
        "thread": "M8x1.25",
        "finish": "Passivated",
        "head_style": "Hex",
        "selling_unit": "pcs",
        "unit_conversions": {"box": "50"},
        "moq": "50",
        "pack_multiple": "50",
        "cost": "10.60",
        "standard_price": "15.50",
        "currency": "INR",
        "stock_on_hand": "950",
        "stock_reserved": "50",
        "lead_time_days": 3,
    },
    {
        "sku": "KFH-NUT-M10-304",
        "mpn": "DIN934-M10-A2",
        "brand": "Kestrel",
        "name": "Hex Nut M10 DIN 934 SS 304",
        "description": "Heavy Metric Hex Nut M10 x 1.5 Pitch Stainless Steel 304 DIN 934",
        "family": ProductFamily.FASTENER.value,
        "standard": "DIN 934",
        "material": "SS",
        "grade": "304",
        "dimensions": {"diameter_mm": 10.0, "pitch_mm": 1.5, "nominal_size": "M10"},
        "thread": "M10x1.5",
        "finish": "Passivated",
        "head_style": "Hex",
        "selling_unit": "pcs",
        "unit_conversions": {"box": "100"},
        "moq": "100",
        "pack_multiple": "100",
        "cost": "3.10",
        "standard_price": "4.80",
        "currency": "INR",
        "stock_on_hand": "5000",
        "stock_reserved": "500",
        "lead_time_days": 1,
    },
    {
        "sku": "KFH-WSH-M10-304",
        "mpn": "DIN125A-M10-A2",
        "brand": "Kestrel",
        "name": "Flat Washer M10 DIN 125A SS 304",
        "description": "Plain Flat Washer M10 Form A Stainless Steel 304 DIN 125A",
        "family": ProductFamily.FASTENER.value,
        "standard": "DIN 125A",
        "material": "SS",
        "grade": "304",
        "dimensions": {"diameter_mm": 10.0, "nominal_size": "M10"},
        "thread": None,
        "finish": "Plain",
        "head_style": "Flat",
        "selling_unit": "pcs",
        "unit_conversions": {"box": "100"},
        "moq": "100",
        "pack_multiple": "100",
        "cost": "1.40",
        "standard_price": "2.25",
        "currency": "INR",
        "stock_on_hand": "8000",
        "stock_reserved": "400",
        "lead_time_days": 1,
    },
    {
        "sku": "KFH-BRG-6205-2RS",
        "mpn": "6205-2RS1",
        "brand": "SKF",
        "name": "Deep Groove Ball Bearing 6205-2RS (25x52x15 mm)",
        "description": "Single Row Deep Groove Ball Bearing 6205-2RS Double Rubber Seal 25x52x15 mm",
        "family": ProductFamily.BEARING.value,
        "standard": "ISO 15",
        "material": "Chrome Steel",
        "grade": "100Cr6",
        "dimensions": {"bore_mm": 25.0, "od_mm": 52.0, "width_mm": 15.0, "nominal_size": "6205-2RS"},
        "thread": None,
        "finish": "Ground",
        "head_style": None,
        "selling_unit": "pcs",
        "unit_conversions": {"box": "10"},
        "moq": "2",
        "pack_multiple": "1",
        "cost": "185.00",
        "standard_price": "265.00",
        "currency": "INR",
        "stock_on_hand": "120",
        "stock_reserved": "10",
        "lead_time_days": 2,
    },
    {
        "sku": "KFH-BRG-6205-ZZ",
        "mpn": "6205-2Z",
        "brand": "SKF",
        "name": "Deep Groove Ball Bearing 6205-ZZ (25x52x15 mm)",
        "description": "Single Row Deep Groove Ball Bearing 6205-ZZ Double Metal Shield 25x52x15 mm",
        "family": ProductFamily.BEARING.value,
        "standard": "ISO 15",
        "material": "Chrome Steel",
        "grade": "100Cr6",
        "dimensions": {"bore_mm": 25.0, "od_mm": 52.0, "width_mm": 15.0, "nominal_size": "6205-ZZ"},
        "thread": None,
        "finish": "Ground",
        "head_style": None,
        "selling_unit": "pcs",
        "unit_conversions": {"box": "10"},
        "moq": "2",
        "pack_multiple": "1",
        "cost": "172.00",
        "standard_price": "248.00",
        "currency": "INR",
        "stock_on_hand": "95",
        "stock_reserved": "5",
        "lead_time_days": 2,
    },
    {
        "sku": "KFH-BRG-6306-2RS",
        "mpn": "6306-2RS1",
        "brand": "SKF",
        "name": "Deep Groove Ball Bearing 6306-2RS (30x72x19 mm)",
        "description": "Single Row Deep Groove Ball Bearing 6306-2RS Rubber Sealed 30x72x19 mm",
        "family": ProductFamily.BEARING.value,
        "standard": "ISO 15",
        "material": "Chrome Steel",
        "grade": "100Cr6",
        "dimensions": {"bore_mm": 30.0, "od_mm": 72.0, "width_mm": 19.0, "nominal_size": "6306-2RS"},
        "thread": None,
        "finish": "Ground",
        "head_style": None,
        "selling_unit": "pcs",
        "unit_conversions": {},
        "moq": "1",
        "pack_multiple": "1",
        "cost": "310.00",
        "standard_price": "440.00",
        "currency": "INR",
        "stock_on_hand": "14",
        "stock_reserved": "2",
        "lead_time_days": 4,
    },
    {
        "sku": "KFH-FIT-ELB-12-316",
        "mpn": "SWG-ELB-050-316",
        "brand": "SwageLine",
        "name": "1/2 inch BSP Male Elbow Fitting SS 316",
        "description": "1/2\" BSP Male 90 deg Hydraulic Elbow Fitting Stainless Steel 316",
        "family": ProductFamily.FITTING.value,
        "standard": "BSPT",
        "material": "SS",
        "grade": "316",
        "dimensions": {"nominal_size": "1/2 BSP"},
        "thread": "1/2 BSP",
        "finish": "Machined",
        "head_style": None,
        "selling_unit": "pcs",
        "unit_conversions": {"pack": "5"},
        "moq": "5",
        "pack_multiple": "5",
        "cost": "145.00",
        "standard_price": "215.00",
        "currency": "INR",
        "stock_on_hand": "65",
        "stock_reserved": "5",
        "lead_time_days": 3,
    },
    {
        "sku": "KFH-FIT-TEE-12-316",
        "mpn": "SWG-TEE-050-316",
        "brand": "SwageLine",
        "name": "1/2 inch BSP Equal Tee Fitting SS 316",
        "description": "1/2\" BSP Female Equal Tee Pipe Fitting Stainless Steel 316",
        "family": ProductFamily.FITTING.value,
        "standard": "BSPP",
        "material": "SS",
        "grade": "316",
        "dimensions": {"nominal_size": "1/2 BSP"},
        "thread": "1/2 BSP",
        "finish": "Machined",
        "head_style": None,
        "selling_unit": "pcs",
        "unit_conversions": {"pack": "5"},
        "moq": "5",
        "pack_multiple": "5",
        "cost": "210.00",
        "standard_price": "305.00",
        "currency": "INR",
        "stock_on_hand": "40",
        "stock_reserved": "0",
        "lead_time_days": 3,
    },
    {
        "sku": "KFH-HEX-M12X60-88",
        "mpn": "DIN931-M12X60-88",
        "brand": "Unbrako",
        "name": "Hex Bolt M12 x 60 mm DIN 931 Grade 8.8 Zinc Plated",
        "description": "High Tensile Hex Bolt Partial Thread M12 x 60 mm Grade 8.8 Carbon Steel Zinc Plated DIN 931",
        "family": ProductFamily.FASTENER.value,
        "standard": "DIN 931",
        "material": "Carbon Steel",
        "grade": "8.8",
        "dimensions": {"diameter_mm": 12.0, "length_mm": 60.0, "pitch_mm": 1.75, "nominal_size": "M12x60"},
        "thread": "M12x1.75",
        "finish": "Zinc Plated",
        "head_style": "Hex",
        "selling_unit": "pcs",
        "unit_conversions": {"box": "25"},
        "moq": "25",
        "pack_multiple": "25",
        "cost": "14.00",
        "standard_price": "20.50",
        "currency": "INR",
        "stock_on_hand": "1500",
        "stock_reserved": "100",
        "lead_time_days": 2,
    },
    {
        "sku": "00128",
        "mpn": "DIN7985-M6X25-A2",
        "brand": "Kestrel",
        "name": "Pan Head Machine Screw M6 x 25 mm DIN 7985 SS 304",
        "description": "Phillips Pan Head Machine Screw M6 x 25 mm Stainless Steel 304 DIN 7985",
        "family": ProductFamily.FASTENER.value,
        "standard": "DIN 7985",
        "material": "SS",
        "grade": "304",
        "dimensions": {"diameter_mm": 6.0, "length_mm": 25.0, "pitch_mm": 1.0, "nominal_size": "M6x25"},
        "thread": "M6x1.0",
        "finish": "Plain",
        "head_style": "Pan",
        "selling_unit": "pcs",
        "unit_conversions": {"box": "100"},
        "moq": "100",
        "pack_multiple": "100",
        "cost": "2.60",
        "standard_price": "4.00",
        "currency": "INR",
        "stock_on_hand": "3000",
        "stock_reserved": "0",
        "lead_time_days": 1,
    },
    {
        "sku": "128",
        "mpn": "DIN127-M6-A2",
        "brand": "Kestrel",
        "name": "Spring Lock Washer M6 DIN 127 SS 304",
        "description": "Helical Spring Lock Washer M6 Stainless Steel 304 DIN 127",
        "family": ProductFamily.HARDWARE.value,
        "standard": "DIN 127",
        "material": "SS",
        "grade": "304",
        "dimensions": {"diameter_mm": 6.0, "nominal_size": "M6"},
        "thread": None,
        "finish": "Plain",
        "head_style": None,
        "selling_unit": "pcs",
        "unit_conversions": {"box": "100"},
        "moq": "100",
        "pack_multiple": "100",
        "cost": "0.85",
        "standard_price": "1.40",
        "currency": "INR",
        "stock_on_hand": "6000",
        "stock_reserved": "0",
        "lead_time_days": 1,
    },
]


def _sample_workspace_doc(org_id: str, now: datetime) -> dict[str, Any]:
    return {
        "_id": org_id,
        "name": "Kestrel Fasteners & Hardware Pvt Ltd",
        "slug": f"kestrel-fasteners-{org_id[-8:]}",
        "quote_prefix": "KFH",
        "default_currency": "INR",
        "timezone": "Asia/Kolkata",
        "validity_days": 30,
        "address": "Plot 42, MIDC Industrial Area, Bhosari, Pune, Maharashtra 411026",
        "gstin": "27AABCK4829N1Z5",
        "contact_email": "sales@kestrelfasteners.example",
        "contact_phone": "+91 20 6712 4400",
        "bank_details": "HDFC Bank | A/C: 50200018492011 | IFSC: HDFC0001204 | Bhosari MIDC",
        "fulfilment_locations": ["Pune Central Warehouse", "Chennai Hub"],
        "standard_terms": [
            "Payment: Net 30 days from date of invoice.",
            "Delivery: Ex-Works Pune Central Warehouse; freight extra at actuals.",
            "GST: CGST 9% + SGST 9% (18% total) applicable on taxable value.",
            "Material Test Certificates (EN 10204 3.1) supplied upon request.",
        ],
        "logo_blob_key": None,
        "approval_policy": ApprovalPolicy(
            solo_self_approve_allowed=True,
            require_distinct_approver=False,
            min_margin_pct="18.00",
            max_discount_pct="10.00",
            max_auto_quote_total="250000.00",
            require_approval_on_stale_stock=True,
            stock_stale_hours=48,
        ).model_dump(),
        "tax_config": [
            {"name": "CGST", "rate_pct": "9.00"},
            {"name": "SGST", "rate_pct": "9.00"},
        ],
        "is_sample": True,
        "retention_days": 365,
        "created_at": now,
    }


def _fallback_sample_rfq_lines(
    *,
    org_id: str,
    rfq_id: str,
    doc_id: str,
    prod_by_sku: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Deterministic fallback match payload if matching engine is not yet present."""
    p_brg = prod_by_sku["KFH-BRG-6205-2RS"]
    p_m10_304 = prod_by_sku["KFH-HEX-M10X40-304"]
    p_m10_316 = prod_by_sku["KFH-HEX-M10X40-316"]
    p_m8_hex_304 = prod_by_sku["KFH-HEX-M8X40-304"]
    p_m8_hex_316 = prod_by_sku["KFH-HEX-M8X40-316"]
    p_m8_shcs = prod_by_sku["KFH-SHCS-M8X40-304"]
    p_elbow = prod_by_sku["KFH-FIT-ELB-12-316"]

    def _cand(p: dict[str, Any], rank: int, score: float, channel: str, conv_note: str | None = None, conv_qty: str | None = None, comps: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        return {
            "product_id": str(p["_id"]),
            "sku": str(p["sku"]),
            "mpn": p.get("mpn"),
            "brand": p.get("brand"),
            "name": str(p["name"]),
            "family": p["family"],
            "rank": rank,
            "score": score,
            "match_channel": channel,
            "blocked": False,
            "block_reasons": [],
            "missing_fields": [],
            "reason_codes": [channel],
            "attribute_comparisons": comps or [],
            "unit_conversion_note": conv_note,
            "converted_pieces": conv_qty,
            "feature_contributions": {"spec": score},
        }

    return [
        {
            "_id": f"rln_{uuid.uuid4().hex[:14]}",
            "org_id": org_id,
            "rfq_id": rfq_id,
            "line_no": 1,
            "raw_text": "KFH-BRG-6205-2RS — 6205-2RS Deep Groove Ball Bearing, 20 pcs",
            "source_doc_id": doc_id,
            "source_location": {"page": 1, "row": 1},
            "extraction_method": ExtractionMethod.EMAIL.value,
            "ocr_confidence": None,
            "requires_ocr_confirmation": False,
            "extracted": {
                "part_code": "KFH-BRG-6205-2RS",
                "description": "6205-2RS Deep Groove Ball Bearing",
                "qty": "20",
                "unit": "pcs",
                "bearing_seal": "2RS",
            },
            "normalized_specs": {"family": "bearing"},
            "match_state": MatchState.EXACT_CANDIDATE.value,
            "candidates": [_cand(p_brg, 1, 0.99, "exact_sku")],
            "missing_fields": [],
            "conflicts": [],
            "confirmed_product_id": None,
            "confirmed_sku": None,
            "confirmed_qty": None,
            "confirmed_unit": None,
            "converted_pieces": None,
            "exclusion_reason": None,
            "stale_reason": None,
            "correction_history": [],
            "parser_version": "1.0.0",
            "model_version": "1.0.0",
            "catalog_version": 1,
            "lock_version": 1,
        },
        {
            "_id": f"rln_{uuid.uuid4().hex[:14]}",
            "org_id": org_id,
            "rfq_id": rfq_id,
            "line_no": 2,
            "raw_text": "M10 x 40 Hex Bolt DIN 933 SS304 or SS316 — 200 pcs",
            "source_doc_id": doc_id,
            "source_location": {"page": 1, "row": 2},
            "extraction_method": ExtractionMethod.EMAIL.value,
            "ocr_confidence": None,
            "requires_ocr_confirmation": False,
            "extracted": {
                "description": "M10 x 40 Hex Bolt DIN 933 SS304 or SS316",
                "qty": "200",
                "unit": "pcs",
                "material": "SS",
                "standard": "DIN 933",
                "diameter_mm": "10",
                "length_mm": "40",
                "head_style": "Hex",
            },
            "normalized_specs": {"family": "fastener"},
            "match_state": MatchState.CONFLICT.value,
            "candidates": [
                _cand(
                    p_m10_304,
                    1,
                    0.86,
                    "spec_conflict",
                    comps=[
                        {"attribute": "grade", "requested_value": "304 / 316", "candidate_value": "304", "status": "different", "note": "Buyer mentioned both 304 and 316"}
                    ],
                ),
                _cand(
                    p_m10_316,
                    2,
                    0.85,
                    "spec_conflict",
                    comps=[
                        {"attribute": "grade", "requested_value": "304 / 316", "candidate_value": "316", "status": "different", "note": "Buyer mentioned both 304 and 316"}
                    ],
                ),
            ],
            "missing_fields": [],
            "conflicts": ["Conflicting stainless grade requested: SS 304 vs SS 316"],
            "confirmed_product_id": None,
            "confirmed_sku": None,
            "confirmed_qty": None,
            "confirmed_unit": None,
            "converted_pieces": None,
            "exclusion_reason": None,
            "stale_reason": None,
            "correction_history": [],
            "parser_version": "1.0.0",
            "model_version": "1.0.0",
            "catalog_version": 1,
            "lock_version": 1,
        },
        {
            "_id": f"rln_{uuid.uuid4().hex[:14]}",
            "org_id": org_id,
            "rfq_id": rfq_id,
            "line_no": 3,
            "raw_text": "M8 x 40 SS bolts, 2 boxes",
            "source_doc_id": doc_id,
            "source_location": {"page": 1, "row": 3},
            "extraction_method": ExtractionMethod.EMAIL.value,
            "ocr_confidence": None,
            "requires_ocr_confirmation": False,
            "extracted": {
                "description": "M8 x 40 SS bolts",
                "qty": "2",
                "unit": "box",
                "material": "SS",
                "diameter_mm": "8",
                "length_mm": "40",
            },
            "normalized_specs": {"family": "fastener"},
            "match_state": MatchState.NEEDS_CONFIRMATION.value,
            "candidates": [
                _cand(p_m8_hex_304, 1, 0.78, "hybrid", conv_note="2 boxes = 100 pcs", conv_qty="100"),
                _cand(p_m8_hex_316, 2, 0.74, "hybrid", conv_note="2 boxes = 100 pcs", conv_qty="100"),
                _cand(p_m8_shcs, 3, 0.71, "hybrid", conv_note="2 boxes = 100 pcs", conv_qty="100"),
            ],
            "missing_fields": ["grade", "head_style", "standard"],
            "conflicts": [],
            "confirmed_product_id": None,
            "confirmed_sku": None,
            "confirmed_qty": None,
            "confirmed_unit": None,
            "converted_pieces": None,
            "exclusion_reason": None,
            "stale_reason": None,
            "correction_history": [],
            "parser_version": "1.0.0",
            "model_version": "1.0.0",
            "catalog_version": 1,
            "lock_version": 1,
        },
        {
            "_id": f"rln_{uuid.uuid4().hex[:14]}",
            "org_id": org_id,
            "rfq_id": rfq_id,
            "line_no": 4,
            "raw_text": "APE-BOLT-M10-40 M10x40 hex bolt, 100 pcs",
            "source_doc_id": doc_id,
            "source_location": {"page": 1, "row": 4},
            "extraction_method": ExtractionMethod.EMAIL.value,
            "ocr_confidence": None,
            "requires_ocr_confirmation": False,
            "extracted": {
                "part_code": "APE-BOLT-M10-40",
                "description": "M10x40 hex bolt",
                "qty": "100",
                "unit": "pcs",
                "diameter_mm": "10",
                "length_mm": "40",
                "head_style": "Hex",
            },
            "normalized_specs": {"family": "fastener"},
            "match_state": MatchState.EXACT_CANDIDATE.value,
            "candidates": [_cand(p_m10_304, 1, 0.98, "customer_alias")],
            "missing_fields": [],
            "conflicts": [],
            "confirmed_product_id": None,
            "confirmed_sku": None,
            "confirmed_qty": None,
            "confirmed_unit": None,
            "converted_pieces": None,
            "exclusion_reason": None,
            "stale_reason": None,
            "correction_history": [],
            "parser_version": "1.0.0",
            "model_version": "1.0.0",
            "catalog_version": 1,
            "lock_version": 1,
        },
        {
            "_id": f"rln_{uuid.uuid4().hex[:14]}",
            "org_id": org_id,
            "rfq_id": rfq_id,
            "line_no": 5,
            "raw_text": "1/2 inch BSP Male Elbow Fitting SS 316, 3 pcs",
            "source_doc_id": doc_id,
            "source_location": {"page": 1, "row": 5},
            "extraction_method": ExtractionMethod.EMAIL.value,
            "ocr_confidence": None,
            "requires_ocr_confirmation": False,
            "extracted": {
                "description": "1/2 inch BSP Male Elbow Fitting SS 316",
                "qty": "3",
                "unit": "pcs",
                "material": "SS",
                "grade": "316",
            },
            "normalized_specs": {"family": "fitting"},
            "match_state": MatchState.EXACT_CANDIDATE.value,
            "candidates": [_cand(p_elbow, 1, 0.94, "hybrid")],
            "missing_fields": [],
            "conflicts": [],
            "confirmed_product_id": None,
            "confirmed_sku": None,
            "confirmed_qty": None,
            "confirmed_unit": None,
            "converted_pieces": None,
            "exclusion_reason": None,
            "stale_reason": None,
            "correction_history": [],
            "parser_version": "1.0.0",
            "model_version": "1.0.0",
            "catalog_version": 1,
            "lock_version": 1,
        },
        {
            "_id": f"rln_{uuid.uuid4().hex[:14]}",
            "org_id": org_id,
            "rfq_id": rfq_id,
            "line_no": 6,
            "raw_text": "Custom PTFE flange gasket 150mm OD x 4mm thick, 10 pcs",
            "source_doc_id": doc_id,
            "source_location": {"page": 1, "row": 6},
            "extraction_method": ExtractionMethod.EMAIL.value,
            "ocr_confidence": None,
            "requires_ocr_confirmation": False,
            "extracted": {
                "description": "Custom PTFE flange gasket 150mm OD x 4mm thick",
                "qty": "10",
                "unit": "pcs",
                "material": "PTFE",
            },
            "normalized_specs": {"family": "hardware"},
            "match_state": MatchState.NO_MATCH.value,
            "candidates": [],
            "missing_fields": ["custom_drawing"],
            "conflicts": [],
            "confirmed_product_id": None,
            "confirmed_sku": None,
            "confirmed_qty": None,
            "confirmed_unit": None,
            "converted_pieces": None,
            "exclusion_reason": None,
            "stale_reason": None,
            "correction_history": [],
            "parser_version": "1.0.0",
            "model_version": "1.0.0",
            "catalog_version": 1,
            "lock_version": 1,
        },
    ]


async def _wipe_sample_org_data(db: AsyncDatabase[dict[str, Any]], org_id: str) -> None:
    """Strictly delete ONLY documents scoped to an is_sample=True org_id."""
    org = await db.organizations.find_one({"_id": org_id})
    if org and not org.get("is_sample"):
        raise ValueError(f"Refusing to wipe non-sample org {org_id}")
    for col in (
        db.customers,
        db.products,
        db.customer_aliases,
        db.stock_snapshots,
        db.price_books,
        db.catalog_batches,
        db.rfqs,
        db.documents,
        db.rfq_lines,
        db.clarifications,
        db.quotes,
        db.quote_revisions,
        db.audit_events,
        db.counters,
    ):
        if col is db.counters:
            await col.delete_many({"_id": {"$regex": f"^{org_id}:"}})
        else:
            await col.delete_many({"org_id": org_id})
    await db.organizations.delete_one({"_id": org_id, "is_sample": True})


async def ensure_sample_workspace(
    db: AsyncDatabase[dict[str, Any]],
    *,
    org_id: str = CANONICAL_SAMPLE_ORG_ID,
    reset: bool = False,
) -> str:
    """Idempotently seed fictional Kestrel Fasteners sample workspace & RFQ."""
    existing = await db.organizations.find_one({"_id": org_id})
    if existing and not reset:
        return org_id
    if existing and reset:
        await _wipe_sample_org_data(db, org_id)

    now = datetime.now(UTC)
    await db.organizations.insert_one(_sample_workspace_doc(org_id, now))

    cust_id = f"cust_{org_id[-8:]}_ape"
    pb_std_id = f"pbk_{org_id[-8:]}_std"
    pb_agr_id = f"pbk_{org_id[-8:]}_agr"

    await db.customers.insert_one(
        {
            "_id": cust_id,
            "org_id": org_id,
            "customer_code": "CUST-APE-001",
            "name": "Aarav Precision Engineering Pvt Ltd",
            "contact_name": "Rohan Kulkarni",
            "contact_email": "procurement@aaravprecision.example",
            "contact_phone": "+91 20 2714 9821",
            "bill_to": "Plot C-18, Chakan MIDC Phase II, Pune, Maharashtra 410501",
            "ship_to": "Gate 2 Receiving Bay, Chakan MIDC Phase II, Pune 410501",
            "preferred_currency": "INR",
            "price_book_id": pb_std_id,
            "payment_terms": "Net 30 days",
            "delivery_terms": "Ex-Works Pune",
            "revision": 1,
            "lock_version": 1,
            "created_at": now,
        }
    )

    prod_docs: list[dict[str, Any]] = []
    stock_docs: list[dict[str, Any]] = []
    prod_by_sku: dict[str, dict[str, Any]] = {}
    for row in SAMPLE_CATALOG_ROWS:
        pid = f"prd_{uuid.uuid4().hex[:14]}"
        pdoc = {
            "_id": pid,
            "org_id": org_id,
            "sku": row["sku"],
            "mpn": row["mpn"],
            "brand": row["brand"],
            "name": row["name"],
            "description": row["description"],
            "family": row["family"],
            "standard": row["standard"],
            "material": row["material"],
            "grade": row["grade"],
            "dimensions": row["dimensions"],
            "thread": row["thread"],
            "finish": row["finish"],
            "head_style": row["head_style"],
            "selling_unit": row["selling_unit"],
            "unit_conversions": row["unit_conversions"],
            "moq": row["moq"],
            "pack_multiple": row["pack_multiple"],
            "cost": row["cost"],
            "standard_price": row["standard_price"],
            "currency": row["currency"],
            "active": True,
            "attributes": {},
            "catalog_version": 1,
            "lock_version": 1,
            "updated_at": now,
        }
        prod_docs.append(pdoc)
        prod_by_sku[row["sku"]] = pdoc

        on_hand = int(row["stock_on_hand"])
        reserved = int(row["stock_reserved"])
        stock_docs.append(
            {
                "_id": f"stk_{uuid.uuid4().hex[:14]}",
                "org_id": org_id,
                "product_id": pid,
                "sku": row["sku"],
                "location": "Pune Central Warehouse",
                "on_hand": str(on_hand),
                "reserved": str(reserved),
                "available_to_promise": str(max(0, on_hand - reserved)),
                "lead_time_days": row["lead_time_days"],
                "captured_at": now - timedelta(hours=2),
                "source": "warehouse_sync",
            }
        )

    await db.products.insert_many(prod_docs)
    await db.stock_snapshots.insert_many(stock_docs)

    await db.price_books.insert_many(
        [
            {
                "_id": pb_std_id,
                "org_id": org_id,
                "name": "Standard Price Book 2026",
                "kind": "standard",
                "customer_id": None,
                "currency": "INR",
                "effective_from": now - timedelta(days=30),
                "effective_to": now + timedelta(days=335),
                "active": True,
                "reference_code": "STD-2026",
                "rules": [
                    {
                        "product_id": str(p["_id"]),
                        "sku": p["sku"],
                        "min_qty": "1",
                        "unit_price": p["standard_price"],
                        "currency": "INR",
                    }
                    for p in prod_docs
                ],
            },
            {
                "_id": pb_agr_id,
                "org_id": org_id,
                "name": "Aarav Precision Annual Rate Agreement 2026",
                "kind": "customer_agreement",
                "customer_id": cust_id,
                "currency": "INR",
                "effective_from": now - timedelta(days=15),
                "effective_to": now + timedelta(days=350),
                "active": True,
                "reference_code": "AGR-APE-2026",
                "rules": [
                    {
                        "product_id": str(prod_by_sku["KFH-HEX-M10X40-304"]["_id"]),
                        "sku": "KFH-HEX-M10X40-304",
                        "min_qty": "1",
                        "unit_price": "15.50",
                        "currency": "INR",
                    },
                    {
                        "product_id": str(prod_by_sku["KFH-HEX-M10X40-304"]["_id"]),
                        "sku": "KFH-HEX-M10X40-304",
                        "min_qty": "200",
                        "unit_price": "14.50",
                        "currency": "INR",
                    },
                    {
                        "product_id": str(prod_by_sku["KFH-BRG-6205-2RS"]["_id"]),
                        "sku": "KFH-BRG-6205-2RS",
                        "min_qty": "1",
                        "unit_price": "245.00",
                        "currency": "INR",
                    },
                ],
            },
        ]
    )

    alias_doc = {
        "_id": f"ali_{uuid.uuid4().hex[:14]}",
        "org_id": org_id,
        "customer_id": cust_id,
        "alias_text": "APE-BOLT-M10-40",
        "alias_normalized": "apeboltm1040",
        "product_id": str(prod_by_sku["KFH-HEX-M10X40-304"]["_id"]),
        "sku": "KFH-HEX-M10X40-304",
        "approved": True,
        "approved_by": "seed",
        "created_at": now,
    }
    await db.customer_aliases.insert_one(alias_doc)

    # Seed flagship Sample RFQ showcasing exact, conflict, ambiguous boxes, alias, MOQ, no-match
    rfq_id = f"rfq_{org_id[-8:]}_0042"
    doc_id = f"doc_{org_id[-8:]}_0042"
    sample_raw_lines = [
        ("KFH-BRG-6205-2RS — 6205-2RS Deep Groove Ball Bearing, 20 pcs", "KFH-BRG-6205-2RS", "6205-2RS Deep Groove Ball Bearing", "20", "pcs"),
        ("M10 x 40 Hex Bolt DIN 933 SS304 or SS316 — 200 pcs", None, "M10 x 40 Hex Bolt DIN 933 SS304 or SS316", "200", "pcs"),
        ("M8 x 40 SS bolts, 2 boxes", None, "M8 x 40 SS bolts", "2", "box"),
        ("APE-BOLT-M10-40 M10x40 hex bolt, 100 pcs", "APE-BOLT-M10-40", "M10x40 hex bolt", "100", "pcs"),
        ("1/2 inch BSP Male Elbow Fitting SS 316, 3 pcs", None, "1/2 inch BSP Male Elbow Fitting SS 316", "3", "pcs"),
        ("Custom PTFE flange gasket 150mm OD x 4mm thick, 10 pcs", None, "Custom PTFE flange gasket 150mm OD x 4mm thick", "10", "pcs"),
    ]

    await db.documents.insert_one(
        {
            "_id": doc_id,
            "org_id": org_id,
            "rfq_id": rfq_id,
            "filename": "aarav_rfq_email.eml",
            "content_type": "message/rfc822",
            "size_bytes": 1024,
            "sha256": f"sample_sha_{org_id[-8:]}",
            "storage_key": f"{org_id}/sample/aarav_rfq_email.eml",
            "source_kind": "eml",
            "version": 1,
            "page_count": 1,
            "extraction_status": "completed",
            "created_at": now,
        }
    )

    line_docs: list[dict[str, Any]] = []
    try:
        from backend.app.services.extraction.extractor import parse_line_text
        from backend.app.services.matching.engine import (
            MODEL_VERSION,
            PARSER_VERSION,
            match_rfq_lines,
        )

        drafts: list[ExtractedLineDraft] = []
        for idx, (raw, pcode, _desc, qty_s, unit_s) in enumerate(sample_raw_lines, start=1):
            parsed = parse_line_text(raw)
            if pcode and not parsed.part_code:
                parsed.part_code = pcode
            if not parsed.qty:
                parsed.qty = qty_s
            if not parsed.unit:
                parsed.unit = unit_s
            drafts.append(
                ExtractedLineDraft(
                    line_no=idx,
                    raw_text=raw,
                    source_location=SourceLocation(page=1, row=idx),
                    extraction_method=ExtractionMethod.EMAIL,
                    extracted=parsed,
                )
            )
        match_input: list[dict[str, Any] | ExtractedLineDraft] = list(drafts)
        matched = match_rfq_lines(match_input, prod_docs, [alias_doc])
        for draft, mres in zip(drafts, matched, strict=True):
            line_docs.append(
                {
                    "_id": f"rln_{uuid.uuid4().hex[:14]}",
                    "org_id": org_id,
                    "rfq_id": rfq_id,
                    "line_no": draft.line_no,
                    "raw_text": draft.raw_text,
                    "source_doc_id": doc_id,
                    "source_location": draft.source_location.model_dump(),
                    "extraction_method": draft.extraction_method.value,
                    "ocr_confidence": None,
                    "requires_ocr_confirmation": False,
                    "extracted": draft.extracted.model_dump(),
                    "normalized_specs": mres.get("feature_meta", {}),
                    "match_state": mres["match_state"],
                    "candidates": mres["candidates"],
                    "missing_fields": mres["missing_fields"],
                    "conflicts": mres["conflicts"],
                    "confirmed_product_id": None,
                    "confirmed_sku": None,
                    "confirmed_qty": None,
                    "confirmed_unit": None,
                    "converted_pieces": None,
                    "exclusion_reason": None,
                    "stale_reason": None,
                    "correction_history": [],
                    "parser_version": PARSER_VERSION,
                    "model_version": MODEL_VERSION,
                    "catalog_version": 1,
                    "lock_version": 1,
                }
            )
    except ImportError:
        line_docs = _fallback_sample_rfq_lines(
            org_id=org_id,
            rfq_id=rfq_id,
            doc_id=doc_id,
            prod_by_sku=prod_by_sku,
        )

    await db.rfq_lines.insert_many(line_docs)
    await db.rfqs.insert_one(
        {
            "_id": rfq_id,
            "org_id": org_id,
            "rfq_number": "RFQ-2026-0042",
            "customer_id": cust_id,
            "status": "reviewing",
            "received_at": now - timedelta(hours=1),
            "due_date": now + timedelta(days=3),
            "required_delivery_date": now + timedelta(days=10),
            "destination": "Chakan MIDC Phase II, Pune",
            "currency": "INR",
            "buyer_notes": "Please highlight SS 304 vs SS 316 grade options clearly and include GST 18%.",
            "document_ids": [doc_id],
            "content_checksums": [f"sample_sha_{org_id[-8:]}"],
            "line_count_raw": len(line_docs),
            "line_count_active": len(line_docs),
            "lock_version": 1,
            "created_at": now - timedelta(hours=1),
        }
    )
    return org_id


def _build_scanned_rfq_png_bytes() -> bytes:
    """Render crisp, high-contrast scanned RFQ PNG using Pillow & bundled DejaVuSans fonts."""
    img = Image.new("RGB", (1240, 900), color=(248, 250, 252))
    draw = ImageDraw.Draw(img)

    font_title = ImageFont.truetype(str(_FONTS_DIR / "DejaVuSans-Bold.ttf"), 28)
    font_bold = ImageFont.truetype(str(_FONTS_DIR / "DejaVuSans-Bold.ttf"), 18)
    font_reg = ImageFont.truetype(str(_FONTS_DIR / "DejaVuSans.ttf"), 17)

    # Outer paper border
    draw.rectangle([(40, 35), (1200, 860)], fill=(255, 255, 255), outline=(148, 163, 184), width=2)
    draw.text((70, 65), "AARAV PRECISION ENGINEERING PVT LTD", fill=(15, 23, 42), font=font_title)
    draw.text((70, 108), "Plot C-18, Chakan MIDC Phase II, Pune 410501 | Purchase Enquiry: RFQ-SCAN-0042", fill=(71, 85, 105), font=font_reg)
    draw.line([(70, 148), (1170, 148)], fill=(15, 23, 42), width=2)

    draw.text((70, 168), "To: Kestrel Fasteners & Hardware Pvt Ltd", fill=(15, 23, 42), font=font_bold)
    draw.text((70, 198), "Please quote your best Ex-Works Pune rates & stock availability:", fill=(51, 65, 85), font=font_reg)

    # Table header
    y = 250
    draw.rectangle([(70, y), (1170, y + 44)], fill=(15, 23, 42))
    draw.text((88, y + 11), "No.", fill=(255, 255, 255), font=font_bold)
    draw.text((155, y + 11), "Item / Part Description", fill=(255, 255, 255), font=font_bold)
    draw.text((890, y + 11), "Qty", fill=(255, 255, 255), font=font_bold)
    draw.text((1000, y + 11), "Unit", fill=(255, 255, 255), font=font_bold)

    rows = [
        ("1", "KFH-BRG-6205-2RS Deep Groove Ball Bearing 25x52x15mm", "20", "pcs"),
        ("2", "Hex Bolt M10 x 40 mm DIN 933 SS 304", "200", "pcs"),
        ("3", "M8 x 40 SS Bolts", "2", "boxes"),
        ("4", "Hex Nut M10 DIN 934 SS 304", "300", "pcs"),
        ("5", "1/2 inch BSP Male Elbow Fitting SS 316", "5", "pcs"),
    ]
    y += 44
    for no, desc, qty, unit in rows:
        draw.rectangle([(70, y), (1170, y + 58)], outline=(203, 213, 225), width=1)
        draw.text((92, y + 18), no, fill=(15, 23, 42), font=font_reg)
        draw.text((155, y + 18), desc, fill=(15, 23, 42), font=font_reg)
        draw.text((895, y + 18), qty, fill=(15, 23, 42), font=font_reg)
        draw.text((1005, y + 18), unit, fill=(15, 23, 42), font=font_reg)
        y += 58

    draw.text((70, 640), "Authorized Signatory: Rohan Kulkarni (Procurement)", fill=(51, 65, 85), font=font_reg)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def generate_sample_fixtures(output_dir: Path | None = None) -> dict[str, Path]:
    """Write committed sample CSV, .eml, scanned PNG, and expected quote JSON fixtures."""
    out = output_dir or _FIXTURES_SAMPLE_DIR
    out.mkdir(parents=True, exist_ok=True)

    # 1. CSV catalog
    csv_path = out / "kestrel_catalog.csv"
    fieldnames = [
        "sku",
        "mpn",
        "brand",
        "name",
        "description",
        "family",
        "standard",
        "material",
        "grade",
        "thread",
        "finish",
        "head_style",
        "selling_unit",
        "moq",
        "pack_multiple",
        "cost",
        "standard_price",
        "currency",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in SAMPLE_CATALOG_ROWS:
            writer.writerow({k: row.get(k, "") for k in fieldnames})

    # 2. Sample EML RFQ
    eml_path = out / "aarav_rfq_email.eml"
    msg = EmailMessage()
    msg["From"] = "Rohan Kulkarni <procurement@aaravprecision.example>"
    msg["To"] = "Kestrel Sales <sales@kestrelfasteners.example>"
    msg["Subject"] = "RFQ-2026-0042 — Fasteners, Bearings & SS316 Fittings"
    msg.set_content(
        "Hello Kestrel Sales Team,\n\n"
        "Please send your quotation for the following items:\n"
        "1. KFH-BRG-6205-2RS — 6205-2RS Deep Groove Ball Bearing, 20 pcs\n"
        "2. M10 x 40 Hex Bolt DIN 933 SS304 or SS316 — 200 pcs\n"
        "3. M8 x 40 SS bolts, 2 boxes\n"
        "4. APE-BOLT-M10-40 M10x40 hex bolt, 100 pcs\n"
        "5. 1/2 inch BSP Male Elbow Fitting SS 316, 3 pcs\n"
        "6. Custom PTFE flange gasket 150mm OD x 4mm thick, 10 pcs\n\n"
        "Regards,\nRohan Kulkarni\nAarav Precision Engineering Pvt Ltd\n"
    )
    eml_path.write_bytes(msg.as_bytes())

    # 3. Scanned PNG RFQ
    png_path = out / "aarav_rfq_scan.png"
    png_path.write_bytes(_build_scanned_rfq_png_bytes())

    # 4. Expected Quote JSON computed cleanly through pricing calculator
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    products_by_id: dict[str, dict[str, Any]] = {}
    products_by_sku: dict[str, dict[str, Any]] = {}
    stock_by_pid: dict[str, dict[str, Any]] = {}
    for idx, row in enumerate(SAMPLE_CATALOG_ROWS, start=1):
        pid = f"prd_sample_{idx}"
        p = {**row, "_id": pid, "active": True}
        products_by_id[pid] = p
        products_by_sku[row["sku"]] = p
        on_hand = int(row["stock_on_hand"])
        reserved = int(row["stock_reserved"])
        stock_by_pid[pid] = {
            "product_id": pid,
            "on_hand": str(on_hand),
            "reserved": str(reserved),
            "available_to_promise": str(max(0, on_hand - reserved)),
            "location": "Pune Central Warehouse",
            "lead_time_days": row["lead_time_days"],
            "captured_at": now - timedelta(hours=2),
        }

    cust = {"_id": "cust_ape", "name": "Aarav Precision Engineering Pvt Ltd"}
    agr_book = {
        "_id": "pbk_agr",
        "name": "Aarav Precision Annual Rate Agreement 2026",
        "kind": "customer_agreement",
        "customer_id": "cust_ape",
        "currency": "INR",
        "active": True,
        "effective_from": now - timedelta(days=15),
        "effective_to": now + timedelta(days=300),
        "reference_code": "AGR-APE-2026",
        "rules": [
            {"sku": "KFH-HEX-M10X40-304", "min_qty": "1", "unit_price": "15.50", "currency": "INR"},
            {"sku": "KFH-HEX-M10X40-304", "min_qty": "200", "unit_price": "14.50", "currency": "INR"},
            {"sku": "KFH-BRG-6205-2RS", "min_qty": "1", "unit_price": "245.00", "currency": "INR"},
        ],
    }

    priced = calculate_quote_pricing(
        line_inputs=[
            {
                "line_no": 1,
                "sku": "KFH-BRG-6205-2RS",
                "description": "Deep Groove Ball Bearing 6205-2RS (25x52x15 mm)",
                "requested_qty": "20",
                "quoted_qty": "20",
                "selling_unit": "pcs",
                "discount_pct": "0.00",
            },
            {
                "line_no": 2,
                "sku": "KFH-HEX-M10X40-304",
                "description": "Hex Bolt M10 x 40 mm DIN 933 SS 304",
                "requested_qty": "200",
                "quoted_qty": "200",
                "selling_unit": "pcs",
                "discount_pct": "0.00",
            },
            {
                "line_no": 3,
                "sku": "KFH-HEX-M8X40-304",
                "description": "Hex Bolt M8 x 40 mm DIN 933 SS 304",
                "requested_qty": "2",
                "requested_unit": "box",
                "selling_unit": "pcs",
                "discount_pct": "0.00",
            },
            {
                "line_no": 4,
                "sku": "KFH-FIT-ELB-12-316",
                "description": "1/2 inch BSP Male Elbow Fitting SS 316",
                "requested_qty": "3",
                "quoted_qty": "5",
                "selling_unit": "pcs",
                "discount_pct": "0.00",
                "qty_change_confirmed": True,
            },
        ],
        products_by_id=products_by_id,
        products_by_sku=products_by_sku,
        customer=cust,
        price_books=[agr_book],
        stock_by_product_id=stock_by_pid,
        quote_currency="INR",
        tax_components=[{"name": "CGST", "rate_pct": "9.00"}, {"name": "SGST", "rate_pct": "9.00"}],
        charges=[],
        as_of=now,
    )

    expected_path = out / "expected_sample_quote.json"
    expected_path.write_text(
        json.dumps(
            {
                "company": "Kestrel Fasteners & Hardware Pvt Ltd",
                "customer": "Aarav Precision Engineering Pvt Ltd",
                "currency": "INR",
                "pricing": priced,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return {
        "csv": csv_path,
        "eml": eml_path,
        "png": png_path,
        "expected_quote": expected_path,
    }
