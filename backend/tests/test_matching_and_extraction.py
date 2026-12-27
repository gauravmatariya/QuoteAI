"""Unit, integration, and property tests for QuoteAI extraction, matching, and catalog importer."""

from __future__ import annotations

import copy
import io
import json
from decimal import Decimal
from email.message import EmailMessage
from typing import Any

import openpyxl
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import Table, TableStyle

from backend.app.core.errors import QuoteAIError
from backend.app.models.schemas import (
    AttributeStatus,
    ExtractionMethod,
    MatchState,
    SourceKind,
)
from backend.app.services.catalog.importer import (
    commit_catalog_import,
    generate_catalog_template_csv,
    generate_catalog_template_xlsx,
    get_catalog_batch,
    list_catalog_batches,
    preview_catalog_import,
    rollback_catalog_batch,
)
from backend.app.services.extraction.extractor import extract_document, parse_line_text
from backend.app.services.matching.engine import (
    MODEL_VERSION,
    PARSER_VERSION,
    match_rfq_lines,
    match_single_line,
)
from backend.app.services.matching.normalizer import (
    convert_length_to_mm,
    convert_requested_unit_to_pieces,
)

FONT_PATH = "backend/app/assets/fonts/DejaVuSans.ttf"


# ---------------------------------------------------------------------------
# Lightweight in-memory AsyncDatabase mock for catalog importer unit/flow tests
# ---------------------------------------------------------------------------


class _FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs

    def sort(self, field: str, direction: int = 1) -> _FakeCursor:
        self._docs.sort(key=lambda d: d.get(field) or 0, reverse=(direction < 0))
        return self

    def limit(self, n: int) -> _FakeCursor:
        self._docs = self._docs[:n]
        return self

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        res = self._docs if length is None else self._docs[:length]
        return [copy.deepcopy(d) for d in res]


def _matches_filter(doc: dict[str, Any], flt: dict[str, Any]) -> bool:
    for k, v in flt.items():
        val = doc.get(k)
        if isinstance(v, dict):
            if "$in" in v and val not in v["$in"]:
                return False
            if "$gt" in v and not (val is not None and val > v["$gt"]):
                return False
        else:
            if val != v:
                return False
    return True


class _FakeCollection:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []

    def find(self, flt: dict[str, Any] | None = None, session: Any = None) -> _FakeCursor:
        flt = flt or {}
        matched = [copy.deepcopy(d) for d in self.docs if _matches_filter(d, flt)]
        return _FakeCursor(matched)

    async def find_one(self, flt: dict[str, Any], session: Any = None) -> dict[str, Any] | None:
        for d in self.docs:
            if _matches_filter(d, flt):
                return copy.deepcopy(d)
        return None

    async def insert_one(self, doc: dict[str, Any], session: Any = None) -> None:
        self.docs.append(copy.deepcopy(doc))

    async def replace_one(
        self, flt: dict[str, Any], doc: dict[str, Any], upsert: bool = False, session: Any = None
    ) -> None:
        for idx, existing in enumerate(self.docs):
            if _matches_filter(existing, flt):
                self.docs[idx] = copy.deepcopy(doc)
                return
        if upsert:
            self.docs.append(copy.deepcopy(doc))

    async def update_one(
        self, flt: dict[str, Any], update: dict[str, Any], session: Any = None
    ) -> None:
        for existing in self.docs:
            if _matches_filter(existing, flt):
                if "$set" in update:
                    existing.update(copy.deepcopy(update["$set"]))
                return

    async def delete_many(self, flt: dict[str, Any], session: Any = None) -> None:
        self.docs = [d for d in self.docs if not _matches_filter(d, flt)]


class _FakeAsyncDB:
    def __init__(self) -> None:
        self.products = _FakeCollection()
        self.stock_snapshots = _FakeCollection()
        self.price_books = _FakeCollection()
        self.catalog_batches = _FakeCollection()
        self.audit_events = _FakeCollection()


# ---------------------------------------------------------------------------
# Sample catalog fixtures for matching tests
# ---------------------------------------------------------------------------


def _sample_products() -> list[dict[str, Any]]:
    return [
        {
            "_id": "prd_00128",
            "sku": "00128",
            "mpn": "KF-M8X40-316",
            "brand": "Kestrel",
            "name": "M8 x 40 mm SS316 Hex Head Bolt DIN 933",
            "description": "Stainless steel 316 hex bolt full thread",
            "family": "fastener",
            "standard": "DIN 933",
            "material": "stainless steel",
            "grade": "316",
            "dimensions": {"diameter_mm": "8", "length_mm": "40", "pitch_mm": "1.25"},
            "finish": "plain",
            "head_style": "hex",
            "selling_unit": "pcs",
            "unit_conversions": {"box": "50"},
            "moq": "10",
            "pack_multiple": "10",
            "active": True,
            "attributes": {},
        },
        {
            "_id": "prd_128",
            "sku": "128",
            "mpn": "KF-M8X40-304",
            "brand": "Kestrel",
            "name": "M8 x 40 mm SS304 Hex Head Bolt DIN 933",
            "description": "Stainless steel 304 hex bolt full thread",
            "family": "fastener",
            "standard": "DIN 933",
            "material": "stainless steel",
            "grade": "304",
            "dimensions": {"diameter_mm": "8", "length_mm": "40", "pitch_mm": "1.25"},
            "finish": "plain",
            "head_style": "hex",
            "selling_unit": "pcs",
            "unit_conversions": {},
            "moq": "10",
            "pack_multiple": "100",
            "active": True,
            "attributes": {},
        },
        {
            "_id": "prd_brg_2rs",
            "sku": "BR-6205-2RS",
            "mpn": "6205-2RS",
            "brand": "ApexBearing",
            "name": "Deep Groove Ball Bearing 6205-2RS",
            "description": "25x52x15mm sealed ball bearing",
            "family": "bearing",
            "standard": "ISO 15",
            "material": "chrome steel",
            "dimensions": {"bore_mm": "25", "od_mm": "52", "width_mm": "15"},
            "selling_unit": "pcs",
            "unit_conversions": {"box": "10"},
            "active": True,
            "attributes": {"bearing_series": "6205", "seal": "2RS", "clearance": "CN"},
        },
        {
            "_id": "prd_brg_zz_c3",
            "sku": "BR-6205-ZZ-C3",
            "mpn": "6205-ZZ-C3",
            "brand": "ApexBearing",
            "name": "Deep Groove Ball Bearing 6205-ZZ-C3",
            "description": "25x52x15mm shielded ball bearing C3 clearance",
            "family": "bearing",
            "standard": "ISO 15",
            "material": "chrome steel",
            "dimensions": {"bore_mm": "25", "od_mm": "52", "width_mm": "15"},
            "selling_unit": "pcs",
            "unit_conversions": {},
            "active": True,
            "attributes": {"bearing_series": "6205", "seal": "ZZ", "clearance": "C3"},
        },
        {
            "_id": "prd_fit_bsp",
            "sku": "FT-BSP-050",
            "mpn": "FT-ELB-BSP-1-2-316",
            "brand": "FluidLock",
            "name": '1/2" BSP SS316 90 Deg Female Elbow',
            "description": 'Stainless steel 316 1/2" BSP pipe elbow fitting',
            "family": "fitting",
            "standard": "ISO 49",
            "material": "stainless steel",
            "grade": "316",
            "dimensions": {"nominal_size": '1/2"'},
            "thread": '1/2" BSP',
            "selling_unit": "pcs",
            "unit_conversions": {},
            "active": True,
            "attributes": {"thread_system": "BSP", "nominal_size": '1/2"'},
        },
        {
            "_id": "prd_rod_127",
            "sku": "KF-ROD-127",
            "mpn": "KF-12.7X100-316",
            "brand": "Kestrel",
            "name": "12.7mm x 100mm SS316 Dowel Pin",
            "description": "12.7 mm diameter precision dowel pin stainless 316",
            "family": "fastener",
            "material": "stainless steel",
            "grade": "316",
            "dimensions": {"diameter_mm": "12.7", "length_mm": "100"},
            "selling_unit": "pcs",
            "unit_conversions": {},
            "active": True,
            "attributes": {},
        },
    ]


# ---------------------------------------------------------------------------
# 1. Spec Extraction & Normalization Tests
# ---------------------------------------------------------------------------


def test_parse_line_preserves_leading_zeros_and_unicode() -> None:
    p1 = parse_line_text("SKU 00128 M8 × 40 mm SS316 Hex Bolt 100 pcs")
    p2 = parse_line_text("SKU 128 M8 × 40 mm SS304 Hex Bolt 100 pcs")
    assert p1.part_code == "00128"
    assert p2.part_code == "128"
    assert p1.part_code != p2.part_code
    assert p1.diameter_mm == "8"
    assert p1.length_mm == "40"
    assert p1.pitch_mm is None  # missing pitch stays missing!
    assert p1.grade == "316"
    assert p1.qty == "100"
    assert p1.unit == "pcs"


def test_parse_line_decimal_mpn_slashes_and_cm_conversion() -> None:
    p_cm = parse_line_text("M8 × 4 cm A4 Hex Bolt x 200 nos")
    assert p_cm.diameter_mm == "8"
    assert p_cm.length_mm == "40"
    assert p_cm.grade == "316"
    assert p_cm.qty == "200"
    assert p_cm.unit == "pcs"

    p_mpn = parse_line_text("KF-DIN912-M10X50-12.9 M10x1.5x50 SHCS 25 pcs")
    assert p_mpn.part_code == "KF-DIN912-M10X50-12.9"
    assert p_mpn.diameter_mm == "10"
    assert p_mpn.pitch_mm == "1.5"
    assert p_mpn.length_mm == "50"
    assert p_mpn.head_style == "socket_cap"

    p_fit = parse_line_text('1/2" BSP SS316 Hex Nipple 10 pcs')
    assert p_fit.thread_system == "BSP"
    assert p_fit.thread_size == '1/2"'
    assert p_fit.diameter_mm is None
    assert p_fit.head_style is None


def test_parse_line_does_not_invent_illegible_numbers() -> None:
    p = parse_line_text("M8x?? SS316 Hex Bolt Qty ??? pcs")
    assert p.diameter_mm == "8"
    assert p.length_mm is None
    assert p.qty is None


@given(cm_val=st.decimals(min_value="0.1", max_value="500.0", places=2))
def test_decimal_unit_conversion_exact_no_float_drift(cm_val: Decimal) -> None:
    mm_val, _ = convert_length_to_mm(cm_val, "cm")
    assert mm_val == (cm_val * Decimal(10)).normalize()
    pieces, status, _ = convert_requested_unit_to_pieces(
        "2", "box", {"sku": "X", "selling_unit": "pcs", "unit_conversions": {"box": "50"}}
    )
    assert status == "converted"
    assert pieces == Decimal(100)


# ---------------------------------------------------------------------------
# 2. Matching & Constraint Gate Tests
# ---------------------------------------------------------------------------


def test_match_leading_zero_00128_vs_128_strict() -> None:
    products = _sample_products()
    l_00128 = parse_line_text("00128 50 pcs")
    res_a = match_single_line(l_00128, "00128 50 pcs", products, [])
    assert res_a["match_state"] == MatchState.EXACT_CANDIDATE.value
    assert res_a["candidates"][0]["sku"] == "00128"
    assert res_a["feature_meta"]["model_version"] == MODEL_VERSION
    assert res_a["feature_meta"]["parser_version"] == PARSER_VERSION

    l_128 = parse_line_text("SKU 128 50 pcs")
    res_b = match_single_line(l_128, "SKU 128 50 pcs", products, [])
    assert res_b["match_state"] == MatchState.EXACT_CANDIDATE.value
    assert res_b["candidates"][0]["sku"] == "128"

    # Non-existent 000128 must NOT silently match 00128 or 128
    l_000128 = parse_line_text("SKU 000128 50 pcs")
    res_c = match_single_line(l_000128, "SKU 000128 50 pcs", products, [])
    assert res_c["match_state"] == MatchState.CONFLICT.value
    assert all(c["blocked"] for c in res_c["candidates"])


def test_match_blocks_304_when_316_requested() -> None:
    only_304 = [p for p in _sample_products() if p["sku"] == "128"]
    line = parse_line_text("M8x40 SS316 Hex Bolt 100 pcs")
    res = match_single_line(line, "M8x40 SS316 Hex Bolt 100 pcs", only_304, [])
    assert res["match_state"] == MatchState.CONFLICT.value
    assert len(res["candidates"]) == 1
    assert res["candidates"][0]["blocked"] is True
    assert "GRADE_MISMATCH" in res["candidates"][0]["reason_codes"]
    grade_cmp = next(
        c for c in res["candidates"][0]["attribute_comparisons"] if c["attribute"] == "grade"
    )
    assert grade_cmp["status"] == AttributeStatus.DIFFERENT.value


def test_match_blocks_exact_mpn_when_description_conflicts_on_length() -> None:
    products = _sample_products()
    raw = "KF-M8X40-316 M8x50 SS316 Hex Bolt 100 pcs"
    line = parse_line_text(raw)
    res = match_single_line(line, raw, products, [])
    assert res["match_state"] == MatchState.CONFLICT.value
    blocked = [c for c in res["candidates"] if c["sku"] == "00128"]
    assert blocked and blocked[0]["blocked"] is True
    assert "LENGTH_MISMATCH" in blocked[0]["reason_codes"]


def test_match_40mm_vs_4cm_traceable_converted() -> None:
    products = _sample_products()
    raw = "M8 × 4 cm SS316 Hex Head Bolt DIN 933 100 pcs"
    line = parse_line_text(raw)
    res = match_single_line(line, raw, products, [])
    assert res["match_state"] == MatchState.EXACT_CANDIDATE.value
    top = res["candidates"][0]
    assert top["sku"] == "00128"
    len_cmp = next(c for c in top["attribute_comparisons"] if c["attribute"] == "length_mm")
    assert len_cmp["status"] == AttributeStatus.CONVERTED.value


def test_match_box_conversion_hold_vs_explicit() -> None:
    products = _sample_products()
    # SKU 128 has NO unit_conversions["box"] (only pack_multiple=100) -> MUST hold!
    raw_hold = "M8x40 SS304 Hex Bolt DIN 933 - 2 boxes"
    res_hold = match_single_line(parse_line_text(raw_hold), raw_hold, products, [])
    assert res_hold["match_state"] == MatchState.NEEDS_CONFIRMATION.value
    top_hold = res_hold["candidates"][0]
    assert top_hold["sku"] == "128"
    assert top_hold["converted_pieces"] is None
    assert "unit_conversion:box" in res_hold["missing_fields"]

    # SKU 00128 HAS explicit unit_conversions["box"] = "50" -> converts 2 boxes -> 100 pcs!
    raw_ok = "M8x40 SS316 Hex Bolt DIN 933 - 2 boxes"
    res_ok = match_single_line(parse_line_text(raw_ok), raw_ok, products, [])
    assert res_ok["match_state"] == MatchState.EXACT_CANDIDATE.value
    top_ok = res_ok["candidates"][0]
    assert top_ok["sku"] == "00128"
    assert top_ok["converted_pieces"] == "100"


def test_match_incompatible_threads_and_nominal_vs_mm() -> None:
    products = _sample_products()
    raw_npt = '1/2" NPT SS316 90 Deg Elbow 10 pcs'
    res_npt = match_single_line(parse_line_text(raw_npt), raw_npt, products, [])
    assert res_npt["match_state"] == MatchState.CONFLICT.value
    bsp_cand = next(c for c in res_npt["candidates"] if c["sku"] == "FT-BSP-050")
    assert bsp_cand["blocked"] is True
    assert "THREAD_SYSTEM_MISMATCH" in bsp_cand["reason_codes"]

    # 1/2" BSP must NEVER match 12.7 mm dowel pin
    raw_bsp = '1/2" BSP SS316 Elbow 5 pcs'
    res_bsp = match_single_line(parse_line_text(raw_bsp), raw_bsp, products, [])
    assert res_bsp["match_state"] == MatchState.EXACT_CANDIDATE.value
    assert res_bsp["candidates"][0]["sku"] == "FT-BSP-050"
    assert all(c["sku"] != "KF-ROD-127" or c["blocked"] for c in res_bsp["candidates"])


def test_match_bearing_seals_clearance_and_approved_alias_override_guard() -> None:
    products = _sample_products()
    # Conflicting seal/clearance
    raw_c = "6205-2RS C3 Bearing 5 pcs"
    res_c = match_single_line(parse_line_text(raw_c), raw_c, products, [])
    assert res_c["match_state"] == MatchState.CONFLICT.value

    # Missing seal on bearing
    raw_open = "6205 Bearing 5 pcs"
    res_open = match_single_line(parse_line_text(raw_open), raw_open, products, [])
    assert res_open["match_state"] == MatchState.NEEDS_CONFIRMATION.value
    assert "bearing_seal" in res_open["missing_fields"]

    # Approved alias works when compatible, BLOCKED when specs conflict!
    aliases = [
        {
            "_id": "als_1",
            "alias_text": "ACME-FAST-840",
            "product_id": "prd_00128",
            "sku": "00128",
            "approved": True,
        }
    ]
    res_ok = match_single_line(
        parse_line_text("ACME-FAST-840 100 pcs"), "ACME-FAST-840 100 pcs", products, aliases
    )
    assert res_ok["match_state"] == MatchState.EXACT_CANDIDATE.value
    assert res_ok["candidates"][0]["sku"] == "00128"

    res_bad = match_single_line(
        parse_line_text("ACME-FAST-840 M8x50 SS304 100 pcs"),
        "ACME-FAST-840 M8x50 SS304 100 pcs",
        products,
        aliases,
    )
    assert res_bad["match_state"] == MatchState.CONFLICT.value


def test_match_tied_candidates_and_unanswerable_and_ocr_gate() -> None:
    # Tied candidates across two brands with identical specs
    tied_catalog = [
        {
            "_id": "p_a",
            "sku": "TIE-A",
            "mpn": "6206-2RS",
            "brand": "BrandAlpha",
            "name": "Ball Bearing 6206-2RS",
            "family": "bearing",
            "selling_unit": "pcs",
            "active": True,
            "attributes": {"bearing_series": "6206", "seal": "2RS", "clearance": "CN"},
        },
        {
            "_id": "p_b",
            "sku": "TIE-B",
            "mpn": "6206-2RS",
            "brand": "BrandBeta",
            "name": "Ball Bearing 6206-2RS",
            "family": "bearing",
            "selling_unit": "pcs",
            "active": True,
            "attributes": {"bearing_series": "6206", "seal": "2RS", "clearance": "CN"},
        },
    ]
    res_tie = match_single_line(
        parse_line_text("Ball Bearing 6206-2RS 10 pcs"),
        "Ball Bearing 6206-2RS 10 pcs",
        tied_catalog,
        [],
    )
    assert res_tie["match_state"] == MatchState.NEEDS_CONFIRMATION.value
    assert len(res_tie["candidates"]) == 2

    # Unanswerable
    res_none = match_single_line(
        parse_line_text("Hydraulic Piston Pump HPP-900 2 pcs"),
        "Hydraulic Piston Pump HPP-900 2 pcs",
        _sample_products(),
        [],
    )
    assert res_none["match_state"] == MatchState.NO_MATCH.value

    # OCR low confidence forces needs_confirmation even on exact SKU
    batch = match_rfq_lines(
        [
            {
                "raw_text": "SKU 00128 50 pcs",
                "extracted": parse_line_text("SKU 00128 50 pcs").model_dump(mode="json"),
                "requires_ocr_confirmation": True,
            }
        ],
        _sample_products(),
        [],
    )
    assert batch[0]["match_state"] == MatchState.NEEDS_CONFIRMATION.value


# ---------------------------------------------------------------------------
# 3. Document Extraction Tests (.eml, CSV, XLSX, PDF text+table, Scan OCR)
# ---------------------------------------------------------------------------


def test_extract_eml_strips_tracking_and_reads_attachment() -> None:
    msg = EmailMessage()
    msg["Subject"] = "RFQ for Fasteners"
    msg["From"] = "buyer@example.com"
    msg.set_content(
        "Hi Team,\nPlease quote:\n1. SKU 00128 M8x40 SS316 Hex Bolt 100 pcs\n"
        "Visit https://tracker.evil.example/open?id=999\nThanks,\nBuyer"
    )
    msg.add_alternative(
        "<html><body><script>alert('xss')</script>"
        "<img src='https://tracker.evil.example/pixel.gif'/>"
        "<p>1. SKU 00128 M8x40 SS316 Hex Bolt 100 pcs</p></body></html>",
        subtype="html",
    )
    csv_att = b"sku,description,qty,unit\n00205,Bearing 6205-2RS-C3,10,pcs\n"
    msg.add_attachment(csv_att, maintype="text", subtype="csv", filename="extra.csv")

    drafts, meta = extract_document(msg.as_bytes(), "rfq.eml", SourceKind.EML)
    assert meta["stripped_urls_count"] >= 2
    assert meta["attachments_processed"] == ["extra.csv"]
    assert len(drafts) == 2
    assert drafts[0].extracted.part_code == "00128"
    assert drafts[1].extracted.part_code == "00205"
    assert "tracker.evil" not in drafts[0].raw_text


def test_extract_csv_and_xlsx_leading_zeros() -> None:
    csv_bytes = b"Part Code,Description,Qty,Unit\n00128,M8x40 SS316 Hex Bolt,50,pcs\n128,M8x40 SS304 Hex Bolt,20,pcs\n"
    csv_drafts, _ = extract_document(csv_bytes, "rfq.csv", SourceKind.CSV)
    assert [d.extracted.part_code for d in csv_drafts] == ["00128", "128"]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Items"
    ws.append(["SKU", "Description", "Qty", "Unit"])
    c1 = ws.cell(row=2, column=1, value=128)
    c1.number_format = "00000"  # Excel numeric 128 formatted as 00128
    ws.cell(row=2, column=2, value="M8x40 SS316 Hex Bolt")
    ws.cell(row=2, column=3, value=40)
    ws.cell(row=2, column=4, value="pcs")
    buf = io.BytesIO()
    wb.save(buf)

    xlsx_drafts, xlsx_meta = extract_document(buf.getvalue(), "rfq.xlsx", SourceKind.XLSX)
    assert xlsx_meta["sheets"] == ["Items"]
    assert xlsx_drafts[0].extracted.part_code == "00128"
    assert xlsx_drafts[0].source_location.sheet == "Items"


def test_extract_text_first_pdf_tables_and_coordinates() -> None:
    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica", 11)
    c.drawString(50, 780, "1. SKU 00128 M8x40 SS316 Hex Bolt 100 pcs")
    tbl = Table(
        [
            ["SKU", "Description", "Qty", "Unit"],
            ["00205", "Deep Groove Bearing 6205-2RS", "12", "pcs"],
        ],
        colWidths=[80, 240, 60, 60],
    )
    tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "black")]))
    tbl.wrapOn(c, 50, 650)
    tbl.drawOn(c, 50, 650)
    c.showPage()
    c.save()

    drafts, meta = extract_document(buf.getvalue(), "rfq.pdf", SourceKind.PDF)
    assert meta["extraction_strategy"] == "text_first"
    assert meta["pages_ocr"] == []
    methods = {d.extraction_method for d in drafts}
    assert ExtractionMethod.PDF_TABLE in methods
    assert ExtractionMethod.PDF_TEXT in methods
    assert all(d.source_location.bbox is not None for d in drafts)
    codes = {d.extracted.part_code for d in drafts}
    assert "00128" in codes and "00205" in codes


def _render_ocr_test_image(text_lines: list[str], *, font_size: int = 26, exif_rotate_90: bool = False) -> bytes:
    img = Image.new("RGB", (900, 240), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT_PATH, font_size)
    y = 35
    for line in text_lines:
        draw.text((30, y), line, fill="black", font=font)
        y += 55
    if exif_rotate_90:
        # Rotate image physically 90 deg CCW and tag EXIF Orientation=6 (90 deg CW needed)
        rotated = img.rotate(90, expand=True)
        exif = rotated.getexif()
        exif[274] = 6
        out = io.BytesIO()
        rotated.save(out, format="JPEG", exif=exif.tobytes())
        return out.getvalue()
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def test_extract_scanned_pdf_and_exif_ocr_and_illegible_gate() -> None:
    # 1. Image with EXIF rotation tag=6
    rot_jpg = _render_ocr_test_image(["1. M8x40 SS316 Hex Bolt 100 pcs"], exif_rotate_90=True)
    img_drafts, img_meta = extract_document(rot_jpg, "scan.jpg", SourceKind.IMAGE)
    assert img_meta["exif_transposed"] is True
    assert len(img_drafts) >= 1
    assert img_drafts[0].extraction_method == ExtractionMethod.OCR
    assert img_drafts[0].ocr_confidence is not None

    # 2. Scanned PDF (image-only, zero native PDF text) triggers pypdfium2 + RapidOCR fallback
    clean_png = _render_ocr_test_image(["1. SKU 00128 M8 x 40 SS316 Bolt 50 pcs"])
    pdf_buf = io.BytesIO()
    c = pdf_canvas.Canvas(pdf_buf, pagesize=A4)
    c.drawImage(ImageReader(io.BytesIO(clean_png)), 40, 500, width=500, height=140)
    c.showPage()
    c.save()

    pdf_drafts, pdf_meta = extract_document(pdf_buf.getvalue(), "scanned.pdf", SourceKind.PDF)
    assert pdf_meta["pages_ocr"] == [1]
    assert len(pdf_drafts) >= 1
    assert pdf_drafts[0].extraction_method == ExtractionMethod.OCR

    # 3. Illegible / ambiguous OCR scan forces requires_ocr_confirmation=True
    illegible_png = _render_ocr_test_image(["M8x?? SS316 Hex Bolt Qty ??? pcs"])
    ill_drafts, _ = extract_document(illegible_png, "blur.png", SourceKind.IMAGE)
    assert len(ill_drafts) >= 1
    assert ill_drafts[0].requires_ocr_confirmation is True
    assert ill_drafts[0].extracted.length_mm is None
    assert ill_drafts[0].extracted.qty is None


# ---------------------------------------------------------------------------
# 4. Catalog Importer Tests (Templates, Validation, Diff, Commit, Rollback)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_catalog_importer_templates_validation_commit_and_rollback() -> None:
    csv_tpl = generate_catalog_template_csv()
    assert b"00128" in csv_tpl and b"unit_conversions_json" in csv_tpl

    xlsx_tpl = generate_catalog_template_xlsx()
    wb_tpl = openpyxl.load_workbook(io.BytesIO(xlsx_tpl), read_only=True)
    assert "Catalog" in wb_tpl.sheetnames and "Instructions" in wb_tpl.sheetnames
    wb_tpl.close()

    db: Any = _FakeAsyncDB()
    org_id = "org_test"

    # Pre-seed an existing valid product that batch 1 will NOT touch + one that batch 1 updates
    await db.products.insert_one(
        {
            "_id": "prd_untouched",
            "org_id": org_id,
            "sku": "UNTOUCHED-1",
            "name": "Untouched Existing Washer",
            "family": "fastener",
            "selling_unit": "pcs",
            "standard_price": "5.00",
            "currency": "INR",
            "active": True,
            "catalog_version": 0,
            "lock_version": 1,
        }
    )
    await db.products.insert_one(
        {
            "_id": "prd_upd",
            "org_id": org_id,
            "sku": "00128",
            "mpn": "KF-M8X40-316",
            "brand": "Kestrel",
            "name": "Old M8x40 SS316 Bolt",
            "description": "",
            "family": "fastener",
            "standard": "DIN 933",
            "material": "stainless steel",
            "grade": "316",
            "dimensions": {"diameter_mm": "8", "length_mm": "40"},
            "thread": None,
            "finish": "plain",
            "head_style": "hex",
            "selling_unit": "pcs",
            "unit_conversions": {"box": "50"},
            "moq": "1",
            "pack_multiple": "1",
            "cost": None,
            "standard_price": "18.00",
            "currency": "INR",
            "active": True,
            "attributes": {},
            "catalog_version": 0,
            "lock_version": 1,
        }
    )

    # Validation test: bad CSV with duplicate SKU, incompatible unit, missing price vs 0.00, overlapping prices
    bad_csv = (
        b"sku,name,family,selling_unit,unit_conversions_json,standard_price,price_book_name,price_book_min_qty,price_book_unit_price,price_book_effective_from,price_book_effective_to\n"
        b'00128,Bolt A,fastener,pcs,"{""kg"": ""2""}",,BookA,10,15.00,2026-01-01,2026-12-31\n'
        b'00128,Bolt A Dup,fastener,pcs,"{""box"": ""50""}",0.00,BookA,10,14.00,2026-06-01,2026-12-31\n'
    )
    bad_prev = await preview_catalog_import(db, org_id, "bad.csv", bad_csv)
    assert bad_prev["can_commit"] is False
    err_codes = {e["code"] for e in bad_prev["errors"]}
    assert "DUPLICATE_SKU_IN_FILE" in err_codes
    assert "INCOMPATIBLE_UNIT_CONVERSION" in err_codes
    assert "OVERLAPPING_ACTIVE_PRICE" in err_codes
    warn_codes = {w["code"] for w in bad_prev["warnings"]}
    assert "MISSING_STANDARD_PRICE" in warn_codes
    assert "ZERO_STANDARD_PRICE" in warn_codes

    with pytest.raises(QuoteAIError) as exc_info:
        await commit_catalog_import(db, org_id, bad_prev["batch_id"], "usr_1", "mgr@example.com")
    assert exc_info.value.code == "BATCH_HAS_ERRORS"

    # Multi-sheet XLSX + custom column mapping + missing price vs 0.00 + leading-zero sibling ("00128" & "128")
    wb = openpyxl.Workbook()
    ws_ignored = wb.active
    ws_ignored.title = "Notes"
    ws_ignored.append(["Info"])
    ws = wb.create_sheet("ImportSheet")
    ws.append(
        [
            "item_sku",
            "item_title",
            "fam",
            "uom",
            "price",
            "dims",
            "grade",
            "on_hand",
            "pb_name",
            "pb_price",
        ]
    )
    # Row 1: update "00128" price from 18.00 -> 0.00 (explicit zero price)
    c_sku1 = ws.cell(row=2, column=1, value="00128")
    c_sku1.number_format = "@"
    ws.cell(row=2, column=2, value="Updated M8x40 SS316 Bolt")
    ws.cell(row=2, column=3, value="fastener")
    ws.cell(row=2, column=4, value="pcs")
    ws.cell(row=2, column=5, value="0.00")
    ws.cell(row=2, column=6, value=json.dumps({"diameter_mm": "8", "length_mm": "40"}))
    ws.cell(row=2, column=7, value="316")
    ws.cell(row=2, column=8, value="250")
    ws.cell(row=2, column=9, value="2026 Book")
    ws.cell(row=2, column=10, value="19.00")

    # Row 2: create "128" with MISSING price (blank)
    c_sku2 = ws.cell(row=3, column=1, value="128")
    c_sku2.number_format = "@"
    ws.cell(row=3, column=2, value="SS304 M8x40 Bolt")
    ws.cell(row=3, column=3, value="fastener")
    ws.cell(row=3, column=4, value="pcs")
    ws.cell(row=3, column=5, value="")
    ws.cell(row=3, column=6, value=json.dumps({"diameter_mm": "8", "length_mm": "40"}))
    ws.cell(row=3, column=7, value="304")
    ws.cell(row=3, column=8, value="100")

    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)

    col_map = {
        "item_sku": "sku",
        "item_title": "name",
        "fam": "family",
        "uom": "selling_unit",
        "price": "standard_price",
        "dims": "dimensions_json",
        "on_hand": "stock_on_hand",
        "pb_name": "price_book_name",
        "pb_price": "price_book_unit_price",
    }
    prev = await preview_catalog_import(
        db,
        org_id,
        "catalog_v1.xlsx",
        xlsx_buf.getvalue(),
        sheet_name="ImportSheet",
        column_mapping=col_map,
    )
    assert prev["can_commit"] is True
    assert prev["selected_sheet"] == "ImportSheet"
    assert prev["diff_summary"]["creates"] == 1
    assert prev["diff_summary"]["updates"] == 1
    assert any(w["code"] == "LEADING_ZERO_SIBLING_SKU" for w in prev["warnings"])

    commit_res = await commit_catalog_import(
        db, org_id, prev["batch_id"], "usr_1", "mgr@example.com"
    )
    assert commit_res["status"] == "committed"

    p_00128 = await db.products.find_one({"org_id": org_id, "sku": "00128"})
    p_128 = await db.products.find_one({"org_id": org_id, "sku": "128"})
    assert p_00128 is not None and p_00128["standard_price"] == "0.00"
    assert p_128 is not None and p_128["standard_price"] is None
    assert len(db.stock_snapshots.docs) == 2
    assert len(db.price_books.docs) == 1

    # Batch history check
    history = await list_catalog_batches(db, org_id)
    assert len(history) == 2
    batch_detail = await get_catalog_batch(db, org_id, prev["batch_id"])
    assert batch_detail["status"] == "committed"

    # Rollback safely restores 00128 to 18.00, removes 128 & snapshots & price book, keeps UNTOUCHED-1
    rb = await rollback_catalog_batch(
        db, org_id, prev["batch_id"], "usr_1", "mgr@example.com"
    )
    assert rb["status"] == "rolled_back"
    restored_00128 = await db.products.find_one({"org_id": org_id, "sku": "00128"})
    assert restored_00128 is not None and restored_00128["standard_price"] == "18.00"
    assert await db.products.find_one({"org_id": org_id, "sku": "128"}) is None
    assert await db.products.find_one({"org_id": org_id, "sku": "UNTOUCHED-1"}) is not None
    assert len(db.stock_snapshots.docs) == 0
    assert len(db.price_books.docs) == 0
    assert len(db.audit_events.docs) == 2


@pytest.mark.asyncio
async def test_catalog_rollback_blocks_when_newer_batch_overlaps() -> None:
    db: Any = _FakeAsyncDB()
    org_id = "org_test"

    csv1 = b"sku,name,family,standard_price\nSKU-A,Bolt A,fastener,10.00\n"
    p1 = await preview_catalog_import(db, org_id, "b1.csv", csv1)
    await commit_catalog_import(db, org_id, p1["batch_id"], "u1", "u1@example.com")

    csv2 = b"sku,name,family,standard_price\nSKU-A,Bolt A v2,fastener,12.00\n"
    p2 = await preview_catalog_import(db, org_id, "b2.csv", csv2)
    await commit_catalog_import(db, org_id, p2["batch_id"], "u1", "u1@example.com")

    # Rolling back b1 while b2 is committed on SKU-A MUST raise conflict!
    with pytest.raises(QuoteAIError) as exc_info:
        await rollback_catalog_batch(db, org_id, p1["batch_id"], "u1", "u1@example.com")
    assert exc_info.value.code == "ROLLBACK_CONFLICT_NEWER_BATCH"

    # Rolling back b2 first succeeds, and then rolling back b1 succeeds cleanly!
    await rollback_catalog_batch(db, org_id, p2["batch_id"], "u1", "u1@example.com")
    await rollback_catalog_batch(db, org_id, p1["batch_id"], "u1", "u1@example.com")
    assert await db.products.find_one({"org_id": org_id, "sku": "SKU-A"}) is None
