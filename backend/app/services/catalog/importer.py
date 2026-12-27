"""CSV/XLSX catalog template generator, validator, dry-run diff, atomic commit, and safe rollback."""

from __future__ import annotations

import copy
import csv
import io
import json
import re
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Font, PatternFill
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase

from backend.app.core.audit import record_audit_event
from backend.app.core.decimals import fmt_money_str, fmt_qty_str, to_decimal
from backend.app.core.errors import QuoteAIError
from backend.app.core.storage import detect_and_validate_upload
from backend.app.models.schemas import ProductFamily
from backend.app.services.matching.normalizer import (
    normalize_bearing_clearance,
    normalize_bearing_seal,
    normalize_finish,
    normalize_grade,
    normalize_head_style,
    normalize_material,
    normalize_standard,
    normalize_thread_system,
    normalize_unit,
    validate_unit_conversions_compat,
)

CANONICAL_COLUMNS: list[str] = [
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
    "dimensions_json",
    "selling_unit",
    "unit_conversions_json",
    "moq",
    "pack_multiple",
    "cost",
    "standard_price",
    "currency",
    "active",
    "attributes_json",
    "stock_location",
    "stock_on_hand",
    "stock_reserved",
    "lead_time_days",
    "price_book_name",
    "price_book_min_qty",
    "price_book_unit_price",
    "price_book_effective_from",
    "price_book_effective_to",
]

_AUTO_COLUMN_SYNONYMS: dict[str, str] = {
    "sku": "sku",
    "sku_code": "sku",
    "item_code": "sku",
    "part_code": "sku",
    "mpn": "mpn",
    "part_number": "mpn",
    "part_no": "mpn",
    "mfg_part_no": "mpn",
    "manufacturer_part_number": "mpn",
    "brand": "brand",
    "manufacturer": "brand",
    "make": "brand",
    "name": "name",
    "item_name": "name",
    "product_name": "name",
    "title": "name",
    "description": "description",
    "desc": "description",
    "family": "family",
    "category": "family",
    "product_family": "family",
    "standard": "standard",
    "spec": "standard",
    "material": "material",
    "grade": "grade",
    "steel_grade": "grade",
    "thread": "thread",
    "finish": "finish",
    "coating": "finish",
    "head_style": "head_style",
    "head": "head_style",
    "dimensions_json": "dimensions_json",
    "dimensions": "dimensions_json",
    "selling_unit": "selling_unit",
    "uom": "selling_unit",
    "unit": "selling_unit",
    "unit_conversions_json": "unit_conversions_json",
    "unit_conversions": "unit_conversions_json",
    "conversions": "unit_conversions_json",
    "moq": "moq",
    "min_order_qty": "moq",
    "pack_multiple": "pack_multiple",
    "pack_size": "pack_multiple",
    "cost": "cost",
    "unit_cost": "cost",
    "standard_price": "standard_price",
    "list_price": "standard_price",
    "unit_price": "standard_price",
    "price": "standard_price",
    "currency": "currency",
    "active": "active",
    "is_active": "active",
    "attributes_json": "attributes_json",
    "attributes": "attributes_json",
    "stock_location": "stock_location",
    "warehouse": "stock_location",
    "location": "stock_location",
    "stock_on_hand": "stock_on_hand",
    "on_hand": "stock_on_hand",
    "stock_qty": "stock_on_hand",
    "stock_reserved": "stock_reserved",
    "reserved": "stock_reserved",
    "lead_time_days": "lead_time_days",
    "lead_time": "lead_time_days",
    "price_book_name": "price_book_name",
    "price_book": "price_book_name",
    "price_book_min_qty": "price_book_min_qty",
    "min_qty": "price_book_min_qty",
    "price_book_unit_price": "price_book_unit_price",
    "tier_price": "price_book_unit_price",
    "price_book_effective_from": "price_book_effective_from",
    "effective_from": "price_book_effective_from",
    "price_book_effective_to": "price_book_effective_to",
    "effective_to": "price_book_effective_to",
}

_SAMPLE_TEMPLATE_ROWS: list[dict[str, str]] = [
    {
        "sku": "00128",
        "mpn": "KF-M8X40-316",
        "brand": "Kestrel",
        "name": "M8 x 40 mm SS316 Hex Head Bolt DIN 933",
        "description": "Full thread metric hex bolt stainless steel 316",
        "family": "fastener",
        "standard": "DIN 933",
        "material": "stainless steel",
        "grade": "316",
        "thread": "M8x1.25",
        "finish": "plain",
        "head_style": "hex",
        "dimensions_json": '{"diameter_mm": "8", "length_mm": "40", "pitch_mm": "1.25"}',
        "selling_unit": "pcs",
        "unit_conversions_json": '{"box": "50"}',
        "moq": "10",
        "pack_multiple": "10",
        "cost": "14.50",
        "standard_price": "22.00",
        "currency": "INR",
        "active": "true",
        "attributes_json": '{"property_class": "70"}',
        "stock_location": "Main Warehouse",
        "stock_on_hand": "1200",
        "stock_reserved": "100",
        "lead_time_days": "2",
        "price_book_name": "Industrial Standard 2026",
        "price_book_min_qty": "100",
        "price_book_unit_price": "19.50",
        "price_book_effective_from": "2026-01-01",
        "price_book_effective_to": "2026-12-31",
    },
    {
        "sku": "00205",
        "mpn": "6205-2RS-C3",
        "brand": "Kestrel",
        "name": "Deep Groove Ball Bearing 6205-2RS-C3",
        "description": "25x52x15 mm sealed deep groove ball bearing C3 clearance",
        "family": "bearing",
        "standard": "ISO 15",
        "material": "chrome steel",
        "grade": "",
        "thread": "",
        "finish": "plain",
        "head_style": "",
        "dimensions_json": '{"bore_mm": "25", "od_mm": "52", "width_mm": "15"}',
        "selling_unit": "pcs",
        "unit_conversions_json": '{"box": "10"}',
        "moq": "1",
        "pack_multiple": "1",
        "cost": "210.00",
        "standard_price": "345.00",
        "currency": "INR",
        "active": "true",
        "attributes_json": '{"bearing_series": "6205", "seal": "2RS", "clearance": "C3"}',
        "stock_location": "Main Warehouse",
        "stock_on_hand": "180",
        "stock_reserved": "20",
        "lead_time_days": "3",
        "price_book_name": "",
        "price_book_min_qty": "",
        "price_book_unit_price": "",
        "price_book_effective_from": "",
        "price_book_effective_to": "",
    },
]

_VALID_THREAD_SYSTEMS = frozenset({"BSP", "BSPP", "BSPT", "NPT", "NPTF", "METRIC", "UNC", "UNF"})
_VALID_SEALS = frozenset({"2RS", "RS", "ZZ", "Z", "OPEN"})
_VALID_CLEARANCES = frozenset({"C2", "CN", "C3", "C4", "C5"})


def generate_catalog_template_csv() -> bytes:
    """Return UTF-8 CSV catalog import template with canonical columns and leading-zero examples."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CANONICAL_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in _SAMPLE_TEMPLATE_ROWS:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8")


def generate_catalog_template_xlsx() -> bytes:
    """Return XLSX catalog import template with TEXT-formatted SKU/MPN columns and instructions."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Catalog"

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    ws.append(CANONICAL_COLUMNS)
    for col_idx in range(1, len(CANONICAL_COLUMNS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    text_cols = {1, 2, 13, 15, 18, 19, 22, 28, 29, 30, 31}
    for row_idx, sample in enumerate(_SAMPLE_TEMPLATE_ROWS, start=2):
        for col_idx, col_name in enumerate(CANONICAL_COLUMNS, start=1):
            c = ws.cell(row=row_idx, column=col_idx, value=sample.get(col_name, ""))
            if col_idx in text_cols:
                c.number_format = "@"

    for col_idx, col_name in enumerate(CANONICAL_COLUMNS, start=1):
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = max(16, min(38, len(col_name) + 6))

    inst = wb.create_sheet("Instructions")
    instructions = [
        ["Field / Rule", "Guidance"],
        ["sku", "Required unique tenant SKU. Formatted as Text (@) to preserve leading zeros (e.g. '00128' != '128')."],
        ["standard_price", "Leave blank when missing (stored as null). Enter '0.00' ONLY for explicit zero-price items."],
        ["unit_conversions_json", "JSON object mapping non-selling units to exact Decimal multipliers (e.g. {\"box\": \"50\"})."],
        ["family", "One of: fastener, bearing, fitting, hardware."],
        ["dimensions_json", "JSON object e.g. {\"diameter_mm\": \"8\", \"length_mm\": \"40\", \"pitch_mm\": \"1.25\"}."],
        ["attributes_json", "Family attributes JSON e.g. {\"seal\": \"2RS\", \"clearance\": \"C3\"} or {\"thread_system\": \"BSP\", \"nominal_size\": \"1/2\\\"\"}."],
        ["price_book_*", "Optional active price tier. Overlapping active dates for the same SKU/book/min_qty are rejected."],
    ]
    for r in instructions:
        inst.append(r)
    inst.column_dimensions["A"].width = 24
    inst.column_dimensions["B"].width = 96

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _normalize_header_key(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", raw.strip().lower()).strip("_")


def _cell_str_preserving_zeros(cell: Any) -> str:
    val = cell.value
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, int):
        fmt = str(getattr(cell, "number_format", "") or "")
        if re.fullmatch(r"0+", fmt):
            return str(val).zfill(len(fmt))
        return str(val)
    if isinstance(val, float):
        return fmt_qty_str(to_decimal(str(val)))
    return str(val).strip()


def _parse_tabular_data(
    *,
    filename: str,
    data: bytes,
    sheet_name: str | None,
) -> tuple[str, list[str], str | None, list[str], list[tuple[int, dict[str, str]]]]:
    ext = Path(filename or "").suffix.lower()
    if ext not in (".csv", ".xlsx"):
        if data.startswith(b"PK\x03\x04"):
            ext = ".xlsx"
        else:
            ext = ".csv"

    if ext == ".xlsx":
        detect_and_validate_upload(
            filename=filename if filename.lower().endswith(".xlsx") else f"{filename}.xlsx",
            data=data,
            max_bytes=20 * 1024 * 1024,
        )
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        try:
            available_sheets = list(wb.sheetnames)
            if not available_sheets:
                raise QuoteAIError(400, "EMPTY_WORKBOOK", "XLSX workbook has no sheets.")
            if sheet_name is not None:
                if sheet_name not in available_sheets:
                    raise QuoteAIError(
                        400,
                        "INVALID_SHEET",
                        f"Sheet '{sheet_name}' not found. Available: {available_sheets}",
                        {"available_sheets": available_sheets},
                    )
                selected_sheet = sheet_name
            else:
                non_doc = [
                    s for s in available_sheets if s.lower() not in ("instructions", "readme", "notes")
                ]
                selected_sheet = non_doc[0] if non_doc else available_sheets[0]

            ws = wb[selected_sheet]
            all_rows: list[tuple[int, list[str]]] = []
            for r_idx, row in enumerate(ws.iter_rows(values_only=False), start=1):
                vals = [_cell_str_preserving_zeros(c) for c in row]
                if any(vals):
                    all_rows.append((r_idx, vals))
        finally:
            wb.close()

        if not all_rows:
            raise QuoteAIError(400, "EMPTY_SHEET", f"Sheet '{selected_sheet}' contains no rows.")
        headers = [h.strip() for h in all_rows[0][1]]
        rows_out: list[tuple[int, dict[str, str]]] = []
        for r_idx, vals in all_rows[1:]:
            row_map = {
                headers[i]: (vals[i] if i < len(vals) else "")
                for i in range(len(headers))
                if headers[i]
            }
            rows_out.append((r_idx, row_map))
        return "xlsx", available_sheets, selected_sheet, [h for h in headers if h], rows_out

    # CSV parsing
    detect_and_validate_upload(
        filename=filename if filename.lower().endswith(".csv") else f"{filename}.csv",
        data=data,
        max_bytes=20 * 1024 * 1024,
    )
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1", errors="replace")

    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel

    raw_rows = list(csv.reader(io.StringIO(text), dialect))
    non_empty = [(idx + 1, [str(c or "").strip() for c in r]) for idx, r in enumerate(raw_rows) if any(str(c or "").strip() for c in r)]
    if not non_empty:
        raise QuoteAIError(400, "EMPTY_CSV", "CSV file contains no rows.")
    headers = non_empty[0][1]
    rows_out = []
    for r_idx, vals in non_empty[1:]:
        row_map = {
            headers[i]: (vals[i] if i < len(vals) else "")
            for i in range(len(headers))
            if headers[i]
        }
        rows_out.append((r_idx, row_map))
    return "csv", [], None, [h for h in headers if h], rows_out


def _resolve_column_mapping(
    detected_columns: list[str],
    user_mapping: dict[str, str] | None,
) -> dict[str, str]:
    """Return {source_header: canonical_column} mapping."""
    resolved: dict[str, str] = {}
    canonical_set = set(CANONICAL_COLUMNS)

    for col in detected_columns:
        norm = _normalize_header_key(col)
        if norm in canonical_set:
            resolved[col] = norm
        elif norm in _AUTO_COLUMN_SYNONYMS:
            resolved[col] = _AUTO_COLUMN_SYNONYMS[norm]

    if user_mapping:
        for k, v in user_mapping.items():
            k_str, v_str = str(k).strip(), str(v).strip()
            if not k_str or not v_str:
                continue
            # Support both {source_col: canonical_col} and {canonical_col: source_col}
            if v_str in canonical_set and k_str in detected_columns:
                resolved[k_str] = v_str
            elif k_str in canonical_set and v_str in detected_columns:
                resolved[v_str] = k_str
    return resolved


def _parse_bool(val: str, *, default: bool = True) -> tuple[bool, bool]:
    if not val:
        return default, True
    low = val.strip().lower()
    if low in ("true", "1", "yes", "y", "active"):
        return True, True
    if low in ("false", "0", "no", "n", "inactive"):
        return False, True
    return default, False


def _parse_json_dict(raw: str, field_name: str) -> tuple[dict[str, Any] | None, str | None]:
    if not raw.strip():
        return {}, None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, f"Invalid JSON in {field_name}: {exc.msg}"
    if not isinstance(parsed, dict):
        return None, f"{field_name} must be a JSON object."
    return parsed, None


def _parse_iso_dt(raw: Any, *, is_end: bool = False) -> tuple[datetime | None, str | None]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, None
    if isinstance(raw, datetime):
        return (raw if raw.tzinfo else raw.replace(tzinfo=UTC)), None
    if isinstance(raw, date):
        return datetime(
            raw.year,
            raw.month,
            raw.day,
            23 if is_end else 0,
            59 if is_end else 0,
            59 if is_end else 0,
            tzinfo=UTC,
        ), None
    s = str(raw).strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            d = date.fromisoformat(s)
            return datetime(
                d.year,
                d.month,
                d.day,
                23 if is_end else 0,
                59 if is_end else 0,
                59 if is_end else 0,
                tzinfo=UTC,
            ), None
        dt = datetime.fromisoformat(s)
        return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)), None
    except ValueError:
        return None, f"Invalid ISO date/datetime: {s!r}"


def _ranges_overlap(
    start_a: datetime | None,
    end_a: datetime | None,
    start_b: datetime | None,
    end_b: datetime | None,
) -> bool:
    min_dt = datetime.min.replace(tzinfo=UTC)
    max_dt = datetime.max.replace(tzinfo=UTC)
    a0 = start_a or min_dt
    a1 = end_a or max_dt
    b0 = start_b or min_dt
    b1 = end_b or max_dt
    return a0 <= b1 and b0 <= a1


async def _cursor_all(cursor: Any) -> list[dict[str, Any]]:
    if hasattr(cursor, "to_list"):
        return list(await cursor.to_list(length=None))
    return [doc async for doc in cursor]


def _validate_family_specs(
    *,
    family: str,
    dimensions: dict[str, Any],
    attributes: dict[str, Any],
    grade: str | None,
) -> tuple[list[str], list[str]]:
    """Validate family-specific dimensions & attributes JSON, returning (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []

    for dim_key in ("diameter_mm", "length_mm", "pitch_mm", "bore_mm", "od_mm", "width_mm"):
        if dim_key in dimensions and dimensions[dim_key] not in (None, ""):
            try:
                d_val = to_decimal(dimensions[dim_key], field_name=f"dimensions.{dim_key}")
                if d_val <= 0:
                    errors.append(f"dimensions.{dim_key} must be > 0.")
                else:
                    dimensions[dim_key] = fmt_qty_str(d_val)
            except ValueError as exc:
                errors.append(str(exc))

    if family == ProductFamily.FASTENER.value:
        if not dimensions.get("diameter_mm") and not attributes.get("nominal_size"):
            warnings.append("Fastener row lacks diameter_mm in dimensions_json.")
        if not grade:
            warnings.append("Fastener row lacks grade (e.g. 304, 316, 8.8).")
    elif family == ProductFamily.BEARING.value:
        seal = attributes.get("seal") or attributes.get("bearing_seal")
        if seal is not None and str(seal).strip():
            norm_seal = normalize_bearing_seal(str(seal))
            if norm_seal not in _VALID_SEALS:
                warnings.append(f"Non-standard bearing seal '{seal}' in attributes_json.")
            else:
                attributes["seal"] = norm_seal
        clr = attributes.get("clearance") or attributes.get("bearing_clearance")
        if clr is not None and str(clr).strip():
            norm_clr = normalize_bearing_clearance(str(clr))
            if norm_clr not in _VALID_CLEARANCES:
                errors.append(f"Invalid bearing clearance '{clr}' in attributes_json.")
            else:
                attributes["clearance"] = norm_clr
    elif family == ProductFamily.FITTING.value:
        tsys = attributes.get("thread_system")
        if tsys is not None and str(tsys).strip():
            norm_ts = normalize_thread_system(str(tsys))
            if norm_ts not in _VALID_THREAD_SYSTEMS:
                errors.append(f"Unsupported fitting thread_system '{tsys}'.")
            else:
                attributes["thread_system"] = norm_ts
        if not (attributes.get("nominal_size") or attributes.get("thread_size") or dimensions.get("nominal_size")):
            warnings.append("Fitting row lacks nominal_size/thread_size.")

    return errors, warnings


def _product_comparable_payload(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "mpn": doc.get("mpn"),
        "brand": doc.get("brand"),
        "name": doc.get("name"),
        "description": doc.get("description", ""),
        "family": doc.get("family"),
        "standard": doc.get("standard"),
        "material": doc.get("material"),
        "grade": doc.get("grade"),
        "dimensions": doc.get("dimensions") or {},
        "thread": doc.get("thread"),
        "finish": doc.get("finish"),
        "head_style": doc.get("head_style"),
        "selling_unit": doc.get("selling_unit", "pcs"),
        "unit_conversions": doc.get("unit_conversions") or {},
        "moq": doc.get("moq", "1"),
        "pack_multiple": doc.get("pack_multiple", "1"),
        "cost": doc.get("cost"),
        "standard_price": doc.get("standard_price"),
        "currency": doc.get("currency", "INR"),
        "active": bool(doc.get("active", True)),
        "attributes": doc.get("attributes") or {},
    }


async def preview_catalog_import(
    db: AsyncDatabase[dict[str, Any]],
    org_id: str,
    filename: str,
    data: bytes,
    sheet_name: str | None = None,
    column_mapping: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Parse CSV/XLSX catalog upload, validate rules, compute dry-run diff, and save preview batch."""
    source_type, available_sheets, selected_sheet, detected_cols, raw_rows = _parse_tabular_data(
        filename=filename, data=data, sheet_name=sheet_name
    )
    applied_mapping = _resolve_column_mapping(detected_cols, column_mapping)

    existing_products = await _cursor_all(db.products.find({"org_id": org_id}))
    products_by_sku = {str(p["sku"]): p for p in existing_products}
    products_by_stripped: dict[str, list[str]] = {}
    for sku_k in products_by_sku:
        if sku_k.isdigit():
            products_by_stripped.setdefault(sku_k.lstrip("0"), []).append(sku_k)

    existing_books = await _cursor_all(db.price_books.find({"org_id": org_id, "active": True}))
    existing_batches = await _cursor_all(db.catalog_batches.find({"org_id": org_id}))
    next_version = max((int(b.get("version_num", 0)) for b in existing_batches), default=0) + 1

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    diff_items: list[dict[str, Any]] = []
    normalized_rows: list[dict[str, Any]] = []

    seen_skus: dict[str, list[int]] = {}
    seen_mpn_brand: dict[tuple[str, str], list[int]] = {}
    seen_digit_stripped: dict[str, set[str]] = {}
    # Collect price rule checks for overlap detection: list of rule dicts
    batch_price_rules: list[dict[str, Any]] = []

    creates = 0
    updates = 0
    unchanged = 0
    stock_updates = 0
    price_book_updates = 0

    def _add_error(row_no: int, sku_val: str, code: str, msg: str) -> None:
        errors.append({"row_no": row_no, "sku": sku_val, "code": code, "message": msg})

    def _add_warning(row_no: int, sku_val: str, code: str, msg: str) -> None:
        warnings.append({"row_no": row_no, "sku": sku_val, "code": code, "message": msg})

    for row_no, raw_map in raw_rows:
        mapped: dict[str, str] = {}
        for src_col, src_val in raw_map.items():
            target = applied_mapping.get(src_col)
            if target:
                mapped[target] = src_val.strip()

        sku = mapped.get("sku", "").strip()
        row_errors_before = len(errors)
        row_warnings: list[str] = []

        if not sku:
            _add_error(row_no, "", "MISSING_SKU", f"Row {row_no}: SKU is required.")
            diff_items.append(
                {"row_no": row_no, "sku": "", "action": "error", "changed_fields": {}, "warnings": []}
            )
            continue

        # Duplicate exact SKU tracking (preserving leading zeros)
        seen_skus.setdefault(sku, []).append(row_no)
        if len(seen_skus[sku]) > 1:
            _add_error(
                row_no,
                sku,
                "DUPLICATE_SKU_IN_FILE",
                f"Row {row_no}: Duplicate SKU '{sku}' also seen on row {seen_skus[sku][0]}.",
            )

        # Leading-zero sibling warning (e.g. "00128" alongside "128")
        if sku.isdigit():
            stripped = sku.lstrip("0")
            prev_forms = seen_digit_stripped.setdefault(stripped, set())
            for db_sib in products_by_stripped.get(stripped, []):
                if db_sib != sku:
                    msg = f"SKU '{sku}' shares numeric digits with existing SKU '{db_sib}' (kept distinct)."
                    _add_warning(row_no, sku, "LEADING_ZERO_SIBLING_SKU", msg)
                    row_warnings.append(msg)
                    duplicates.append(
                        {"sku": sku, "sibling_sku": db_sib, "rows": [row_no], "kind": "leading_zero_sibling"}
                    )
            for file_sib in prev_forms:
                if file_sib != sku:
                    msg = f"SKU '{sku}' shares numeric digits with file SKU '{file_sib}' (kept distinct)."
                    _add_warning(row_no, sku, "LEADING_ZERO_SIBLING_SKU", msg)
                    row_warnings.append(msg)
                    duplicates.append(
                        {"sku": sku, "sibling_sku": file_sib, "rows": [row_no], "kind": "leading_zero_sibling"}
                    )
            prev_forms.add(sku)

        mpn = mapped.get("mpn") or None
        brand = mapped.get("brand") or None
        if mpn:
            key_mb = (mpn.upper(), (brand or "").upper())
            seen_mpn_brand.setdefault(key_mb, []).append(row_no)
            if len(seen_mpn_brand[key_mb]) > 1:
                _add_warning(
                    row_no,
                    sku,
                    "DUPLICATE_MPN_BRAND",
                    f"Row {row_no}: (MPN '{mpn}', Brand '{brand or ''}') appears on multiple SKUs.",
                )

        name = mapped.get("name", "").strip()
        if not name:
            _add_error(row_no, sku, "MISSING_NAME", f"Row {row_no}: Product name is required.")

        family_raw = (mapped.get("family") or "fastener").strip().lower()
        try:
            family = ProductFamily(family_raw).value
        except ValueError:
            _add_error(
                row_no,
                sku,
                "INVALID_FAMILY",
                f"Row {row_no}: Invalid family '{family_raw}'. Must be fastener, bearing, fitting, or hardware.",
            )
            family = ProductFamily.FASTENER.value

        selling_unit = normalize_unit(mapped.get("selling_unit") or "pcs") or "pcs"

        # Unit conversions JSON & compatibility
        unit_convs_raw, uc_err = _parse_json_dict(mapped.get("unit_conversions_json", ""), "unit_conversions_json")
        unit_conversions: dict[str, str] = {}
        if uc_err:
            _add_error(row_no, sku, "INVALID_JSON", f"Row {row_no}: {uc_err}")
        elif unit_convs_raw is not None:
            compat_errs = validate_unit_conversions_compat(selling_unit, unit_convs_raw)
            for cerr in compat_errs:
                _add_error(row_no, sku, "INCOMPATIBLE_UNIT_CONVERSION", f"Row {row_no}: {cerr}")
            if not compat_errs:
                for k, v in unit_convs_raw.items():
                    k_norm = normalize_unit(str(k))
                    if k_norm:
                        unit_conversions[k_norm] = fmt_qty_str(to_decimal(v))

        # Check selling_unit change compatibility against existing product
        existing_prod = products_by_sku.get(sku)
        if existing_prod and existing_prod.get("selling_unit") != selling_unit:
            old_uc = existing_prod.get("unit_conversions") or {}
            if old_uc and not unit_conversions:
                compat_old = validate_unit_conversions_compat(selling_unit, old_uc)
                if compat_old:
                    _add_error(
                        row_no,
                        sku,
                        "INCOMPATIBLE_UNIT_CHANGE",
                        f"Row {row_no}: Changing selling_unit from '{existing_prod.get('selling_unit')}' to '{selling_unit}' invalidates existing unit_conversions.",
                    )

        # MOQ, Pack Multiple
        moq_str = "1"
        if mapped.get("moq"):
            try:
                moq_dec = to_decimal(mapped["moq"], field_name="moq")
                if moq_dec <= 0:
                    _add_error(row_no, sku, "INVALID_MOQ", f"Row {row_no}: MOQ must be > 0.")
                else:
                    moq_str = fmt_qty_str(moq_dec)
            except ValueError as exc:
                _add_error(row_no, sku, "INVALID_MOQ", f"Row {row_no}: {exc}")

        pack_str = "1"
        if mapped.get("pack_multiple"):
            try:
                pack_dec = to_decimal(mapped["pack_multiple"], field_name="pack_multiple")
                if pack_dec <= 0:
                    _add_error(row_no, sku, "INVALID_PACK_MULTIPLE", f"Row {row_no}: pack_multiple must be > 0.")
                else:
                    pack_str = fmt_qty_str(pack_dec)
            except ValueError as exc:
                _add_error(row_no, sku, "INVALID_PACK_MULTIPLE", f"Row {row_no}: {exc}")

        # Cost (optional)
        cost_str: str | None = None
        if mapped.get("cost", "") != "":
            try:
                c_dec = to_decimal(mapped["cost"], field_name="cost")
                if c_dec < 0:
                    _add_error(row_no, sku, "NEGATIVE_COST", f"Row {row_no}: cost cannot be negative.")
                else:
                    cost_str = fmt_money_str(c_dec)
            except ValueError as exc:
                _add_error(row_no, sku, "INVALID_COST", f"Row {row_no}: {exc}")

        # Standard Price: distinguish MISSING (None) vs explicit 0.00 ("0.00")
        raw_price = mapped.get("standard_price", "")
        standard_price_str: str | None = None
        if raw_price == "":
            msg = f"Row {row_no}: Missing standard_price (stored as null, distinct from 0.00)."
            _add_warning(row_no, sku, "MISSING_STANDARD_PRICE", msg)
            row_warnings.append(msg)
        else:
            try:
                p_dec = to_decimal(raw_price, field_name="standard_price")
                if p_dec < 0:
                    _add_error(row_no, sku, "INVALID_PRICE", f"Row {row_no}: standard_price cannot be negative.")
                else:
                    standard_price_str = fmt_money_str(p_dec)
                    if p_dec == Decimal(0):
                        msg = f"Row {row_no}: Explicit 0.00 standard_price recorded."
                        _add_warning(row_no, sku, "ZERO_STANDARD_PRICE", msg)
                        row_warnings.append(msg)
            except ValueError as exc:
                _add_error(row_no, sku, "INVALID_PRICE", f"Row {row_no}: {exc}")

        currency = (mapped.get("currency") or "INR").strip().upper()
        if len(currency) != 3 or not currency.isalpha():
            _add_error(row_no, sku, "INVALID_CURRENCY", f"Row {row_no}: Invalid currency '{currency}'.")

        active_val, active_ok = _parse_bool(mapped.get("active", ""), default=True)
        if not active_ok:
            _add_error(row_no, sku, "INVALID_ACTIVE_FLAG", f"Row {row_no}: Invalid active flag '{mapped.get('active')}'.")

        # Dimensions & Attributes JSON
        dims_dict, d_err = _parse_json_dict(mapped.get("dimensions_json", ""), "dimensions_json")
        if d_err:
            _add_error(row_no, sku, "INVALID_JSON", f"Row {row_no}: {d_err}")
            dims_dict = {}
        attrs_dict, a_err = _parse_json_dict(mapped.get("attributes_json", ""), "attributes_json")
        if a_err:
            _add_error(row_no, sku, "INVALID_JSON", f"Row {row_no}: {a_err}")
            attrs_dict = {}

        grade_norm = normalize_grade(mapped.get("grade")) if mapped.get("grade") else None
        material_norm = normalize_material(mapped.get("material")) if mapped.get("material") else None
        standard_norm = normalize_standard(mapped.get("standard")) if mapped.get("standard") else None
        finish_norm = normalize_finish(mapped.get("finish")) if mapped.get("finish") else None
        head_norm = normalize_head_style(mapped.get("head_style")) if mapped.get("head_style") else None

        fam_errs, fam_warns = _validate_family_specs(
            family=family,
            dimensions=dims_dict or {},
            attributes=attrs_dict or {},
            grade=grade_norm,
        )
        for fe in fam_errs:
            _add_error(row_no, sku, "INVALID_FAMILY_ATTRIBUTES", f"Row {row_no}: {fe}")
        for fw in fam_warns:
            _add_warning(row_no, sku, "MISSING_FAMILY_ATTRIBUTE", f"Row {row_no}: {fw}")
            row_warnings.append(fw)

        # Stock snapshot validation
        stock_entry: dict[str, Any] | None = None
        if mapped.get("stock_on_hand", "") != "" or mapped.get("stock_reserved", "") != "":
            try:
                on_hand = to_decimal(mapped.get("stock_on_hand") or "0", field_name="stock_on_hand")
                reserved = to_decimal(mapped.get("stock_reserved") or "0", field_name="stock_reserved")
                if on_hand < 0 or reserved < 0:
                    _add_error(row_no, sku, "NEGATIVE_STOCK", f"Row {row_no}: stock quantities cannot be negative.")
                else:
                    if reserved > on_hand:
                        _add_warning(
                            row_no,
                            sku,
                            "RESERVED_EXCEEDS_ON_HAND",
                            f"Row {row_no}: reserved ({reserved}) exceeds on_hand ({on_hand}).",
                        )
                    atp = max(Decimal(0), on_hand - reserved)
                    lead_days = 0
                    if mapped.get("lead_time_days", "") != "":
                        lead_days = int(to_decimal(mapped["lead_time_days"], field_name="lead_time_days"))
                        if lead_days < 0:
                            _add_error(row_no, sku, "NEGATIVE_LEAD_TIME", f"Row {row_no}: lead_time_days < 0.")
                    stock_entry = {
                        "location": mapped.get("stock_location") or "Main Warehouse",
                        "on_hand": fmt_qty_str(on_hand),
                        "reserved": fmt_qty_str(reserved),
                        "available_to_promise": fmt_qty_str(atp),
                        "lead_time_days": lead_days,
                    }
            except (ValueError, TypeError) as exc:
                _add_error(row_no, sku, "INVALID_STOCK", f"Row {row_no}: {exc}")

        # Price book validation + overlap detection
        pb_name = mapped.get("price_book_name", "").strip()
        pb_price_raw = mapped.get("price_book_unit_price", "").strip()
        pb_entry: dict[str, Any] | None = None
        if pb_name or pb_price_raw:
            if not pb_name:
                pb_name = "Standard Price Book"
            if pb_price_raw == "":
                _add_error(
                    row_no,
                    sku,
                    "MISSING_PRICE_BOOK_PRICE",
                    f"Row {row_no}: price_book_name '{pb_name}' specified without price_book_unit_price.",
                )
            else:
                try:
                    pb_price_dec = to_decimal(pb_price_raw, field_name="price_book_unit_price")
                    pb_min_dec = (
                        to_decimal(mapped["price_book_min_qty"], field_name="price_book_min_qty")
                        if mapped.get("price_book_min_qty", "") != ""
                        else Decimal(1)
                    )
                    if pb_price_dec < 0 or pb_min_dec <= 0:
                        _add_error(
                            row_no,
                            sku,
                            "INVALID_PRICE_BOOK_RULE",
                            f"Row {row_no}: invalid price_book price or min_qty.",
                        )
                    else:
                        eff_from, f_err = _parse_iso_dt(mapped.get("price_book_effective_from"), is_end=False)
                        eff_to, t_err = _parse_iso_dt(mapped.get("price_book_effective_to"), is_end=True)
                        if f_err:
                            _add_error(row_no, sku, "INVALID_PRICE_DATE", f"Row {row_no}: {f_err}")
                        if t_err:
                            _add_error(row_no, sku, "INVALID_PRICE_DATE", f"Row {row_no}: {t_err}")
                        if eff_from and eff_to and eff_from > eff_to:
                            _add_error(
                                row_no,
                                sku,
                                "INVALID_PRICE_DATE_RANGE",
                                f"Row {row_no}: price_book_effective_from > price_book_effective_to.",
                            )
                        pb_entry = {
                            "row_no": row_no,
                            "name": pb_name,
                            "sku": sku,
                            "currency": currency,
                            "min_qty": fmt_qty_str(pb_min_dec),
                            "unit_price": fmt_money_str(pb_price_dec),
                            "effective_from": eff_from,
                            "effective_to": eff_to,
                        }
                        if active_val:
                            # Check overlap with existing active MongoDB price books
                            for eb in existing_books:
                                if str(eb.get("currency", "")).upper() != currency:
                                    continue
                                eb_from, _ = _parse_iso_dt(eb.get("effective_from"), is_end=False)
                                eb_to, _ = _parse_iso_dt(eb.get("effective_to"), is_end=True)
                                if not _ranges_overlap(eff_from, eff_to, eb_from, eb_to):
                                    continue
                                for erule in eb.get("rules", []):
                                    if (
                                        str(erule.get("sku")) == sku
                                        and fmt_qty_str(to_decimal(erule.get("min_qty", "1")))
                                        == pb_entry["min_qty"]
                                        and str(eb.get("name", "")).lower() != pb_name.lower()
                                        and fmt_money_str(to_decimal(erule.get("unit_price", "0")))
                                        != pb_entry["unit_price"]
                                    ):
                                        _add_error(
                                            row_no,
                                            sku,
                                            "OVERLAPPING_ACTIVE_PRICE",
                                            f"Row {row_no}: Active price rule in '{pb_name}' overlaps existing active price book '{eb.get('name')}' for SKU '{sku}'.",
                                        )
                            # Check overlap with other rules in the same batch
                            for prev_r in batch_price_rules:
                                if (
                                    prev_r["sku"] == sku
                                    and prev_r["currency"] == currency
                                    and prev_r["min_qty"] == pb_entry["min_qty"]
                                    and _ranges_overlap(
                                        eff_from, eff_to, prev_r["effective_from"], prev_r["effective_to"]
                                    )
                                    and prev_r["unit_price"] != pb_entry["unit_price"]
                                ):
                                    _add_error(
                                        row_no,
                                        sku,
                                        "OVERLAPPING_ACTIVE_PRICE",
                                        f"Row {row_no}: Active price overlaps row {prev_r['row_no']} for SKU '{sku}'.",
                                    )
                            batch_price_rules.append(pb_entry)
                except ValueError as exc:
                    _add_error(row_no, sku, "INVALID_PRICE_BOOK_RULE", f"Row {row_no}: {exc}")

        row_has_errors = len(errors) > row_errors_before
        if row_has_errors:
            diff_items.append(
                {
                    "row_no": row_no,
                    "sku": sku,
                    "action": "error",
                    "changed_fields": {},
                    "warnings": row_warnings,
                }
            )
            continue

        product_payload = {
            "sku": sku,
            "mpn": mpn,
            "brand": brand,
            "name": name,
            "description": mapped.get("description", ""),
            "family": family,
            "standard": standard_norm,
            "material": material_norm,
            "grade": grade_norm,
            "dimensions": dims_dict or {},
            "thread": mapped.get("thread") or None,
            "finish": finish_norm,
            "head_style": head_norm,
            "selling_unit": selling_unit,
            "unit_conversions": unit_conversions,
            "moq": moq_str,
            "pack_multiple": pack_str,
            "cost": cost_str,
            "standard_price": standard_price_str,
            "currency": currency,
            "active": active_val,
            "attributes": attrs_dict or {},
        }

        if existing_prod is None:
            creates += 1
            action = "create"
            changed_fields: dict[str, dict[str, Any]] = {}
        else:
            old_cmp = _product_comparable_payload(existing_prod)
            new_cmp = _product_comparable_payload(product_payload)
            changed_fields = {
                k: {"old": old_cmp.get(k), "new": new_cmp.get(k)}
                for k in new_cmp
                if old_cmp.get(k) != new_cmp.get(k)
            }
            if changed_fields:
                updates += 1
                action = "update"
            else:
                unchanged += 1
                action = "unchanged"

        if stock_entry is not None:
            stock_updates += 1
        if pb_entry is not None:
            price_book_updates += 1

        diff_items.append(
            {
                "row_no": row_no,
                "sku": sku,
                "action": action,
                "changed_fields": changed_fields,
                "warnings": row_warnings,
            }
        )
        normalized_rows.append(
            {
                "row_no": row_no,
                "action": action,
                "product": product_payload,
                "stock": stock_entry,
                "price_book": (
                    {
                        **pb_entry,
                        "effective_from": pb_entry["effective_from"].isoformat()
                        if pb_entry["effective_from"]
                        else None,
                        "effective_to": pb_entry["effective_to"].isoformat()
                        if pb_entry["effective_to"]
                        else None,
                    }
                    if pb_entry
                    else None
                ),
            }
        )

    for dup_sku, row_list in seen_skus.items():
        if len(row_list) > 1:
            duplicates.append({"sku": dup_sku, "rows": row_list, "kind": "duplicate_sku"})
    for (mpn_k, brand_k), row_list in seen_mpn_brand.items():
        if len(row_list) > 1:
            duplicates.append(
                {"mpn": mpn_k, "brand": brand_k, "rows": row_list, "kind": "duplicate_mpn_brand"}
            )

    diff_summary = {
        "total_rows": len(raw_rows),
        "valid_rows": len(normalized_rows),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "duplicate_count": sum(1 for d in duplicates if d["kind"] == "duplicate_sku"),
        "creates": creates,
        "updates": updates,
        "unchanged": unchanged,
        "stock_updates": stock_updates,
        "price_book_updates": price_book_updates,
    }

    batch_id = f"bat_{uuid.uuid4().hex[:16]}"
    can_commit = len(errors) == 0 and len(normalized_rows) > 0

    batch_doc = {
        "_id": batch_id,
        "org_id": org_id,
        "version_num": next_version,
        "filename": filename,
        "source_type": source_type,
        "available_sheets": available_sheets,
        "selected_sheet": selected_sheet,
        "detected_columns": detected_cols,
        "applied_column_mapping": applied_mapping,
        "status": "preview",
        "can_commit": can_commit,
        "diff_summary": diff_summary,
        "diff_items": diff_items,
        "errors": errors,
        "warnings": warnings,
        "duplicates": duplicates,
        "normalized_rows": normalized_rows,
        "prior_snapshots": None,
        "rolled_back_at": None,
        "created_at": datetime.now(UTC),
    }
    await db.catalog_batches.insert_one(batch_doc)

    return {
        "batch_id": batch_id,
        "version_num": next_version,
        "status": "preview",
        "can_commit": can_commit,
        "source_type": source_type,
        "available_sheets": available_sheets,
        "selected_sheet": selected_sheet,
        "detected_columns": detected_cols,
        "applied_column_mapping": applied_mapping,
        "diff_summary": diff_summary,
        "diff_items": diff_items,
        "errors": errors,
        "warnings": warnings,
        "duplicates": duplicates,
    }


async def commit_catalog_import(
    db: AsyncDatabase[dict[str, Any]],
    org_id: str,
    batch_id: str,
    actor_id: str,
    actor_email: str,
    session: AsyncClientSession | None = None,
) -> dict[str, Any]:
    """Atomically commit a validated preview batch while saving prior snapshots for safe rollback."""
    batch = await db.catalog_batches.find_one({"_id": batch_id, "org_id": org_id}, session=session)
    if not batch:
        raise QuoteAIError(404, "BATCH_NOT_FOUND", f"Catalog batch '{batch_id}' not found.")
    if batch.get("status") != "preview":
        raise QuoteAIError(
            409,
            "BATCH_NOT_IN_PREVIEW",
            f"Catalog batch '{batch_id}' is in status '{batch.get('status')}', expected 'preview'.",
        )
    if batch.get("errors"):
        raise QuoteAIError(
            400,
            "BATCH_HAS_ERRORS",
            "Cannot commit catalog batch with validation errors.",
            {"error_count": len(batch["errors"])},
        )

    rows = batch.get("normalized_rows") or []
    version_num = int(batch["version_num"])
    now = datetime.now(UTC)

    touched_skus = [r["product"]["sku"] for r in rows]
    existing_prods_cursor = db.products.find(
        {"org_id": org_id, "sku": {"$in": touched_skus}}, session=session
    )
    existing_prods = await _cursor_all(existing_prods_cursor)
    existing_by_sku = {str(p["sku"]): p for p in existing_prods}

    prior_products_snapshot: list[dict[str, Any]] = []
    created_product_ids: list[str] = []
    created_stock_snapshot_ids: list[str] = []
    prior_price_books_snapshot: dict[str, dict[str, Any]] = {}
    created_price_book_ids: list[str] = []

    sku_to_product_id: dict[str, str] = {}

    for row in rows:
        pdata = row["product"]
        sku = pdata["sku"]
        existing = existing_by_sku.get(sku)

        if existing is None:
            prod_id = f"prd_{uuid.uuid4().hex[:16]}"
            doc = {
                "_id": prod_id,
                "org_id": org_id,
                **pdata,
                "catalog_version": version_num,
                "lock_version": 1,
                "updated_at": now,
            }
            await db.products.insert_one(doc, session=session)
            created_product_ids.append(prod_id)
            sku_to_product_id[sku] = prod_id
        else:
            prod_id = str(existing["_id"])
            sku_to_product_id[sku] = prod_id
            if row["action"] == "update":
                prior_products_snapshot.append(copy.deepcopy(existing))
                updated_doc = {
                    **existing,
                    **pdata,
                    "catalog_version": version_num,
                    "lock_version": int(existing.get("lock_version", 1)) + 1,
                    "updated_at": now,
                }
                await db.products.replace_one(
                    {"_id": prod_id, "org_id": org_id}, updated_doc, session=session
                )

        if row.get("stock"):
            st = row["stock"]
            snap_id = f"stk_{uuid.uuid4().hex[:16]}"
            snap_doc = {
                "_id": snap_id,
                "org_id": org_id,
                "product_id": prod_id,
                "sku": sku,
                "location": st["location"],
                "on_hand": st["on_hand"],
                "reserved": st["reserved"],
                "available_to_promise": st["available_to_promise"],
                "lead_time_days": st["lead_time_days"],
                "captured_at": now,
                "source": f"catalog_batch:{batch_id}",
            }
            await db.stock_snapshots.insert_one(snap_doc, session=session)
            created_stock_snapshot_ids.append(snap_id)

    # Apply price book entries grouped by (price_book_name, currency)
    pb_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        pb = row.get("price_book")
        if pb:
            pb_groups.setdefault((pb["name"], pb["currency"]), []).append(pb)

    for (pb_name, pb_currency), rules_in in pb_groups.items():
        existing_pb = await db.price_books.find_one(
            {"org_id": org_id, "name": pb_name, "currency": pb_currency},
            session=session,
        )
        new_rules = [
            {
                "product_id": sku_to_product_id[r["sku"]],
                "sku": r["sku"],
                "min_qty": r["min_qty"],
                "unit_price": r["unit_price"],
                "currency": pb_currency,
            }
            for r in rules_in
        ]
        eff_from, _ = _parse_iso_dt(rules_in[0].get("effective_from"), is_end=False)
        eff_to, _ = _parse_iso_dt(rules_in[0].get("effective_to"), is_end=True)

        if existing_pb is None:
            pb_id = f"pbk_{uuid.uuid4().hex[:16]}"
            pb_doc = {
                "_id": pb_id,
                "org_id": org_id,
                "name": pb_name,
                "kind": "price_book",
                "customer_id": None,
                "currency": pb_currency,
                "effective_from": eff_from,
                "effective_to": eff_to,
                "active": True,
                "reference_code": f"BATCH-{version_num}",
                "rules": new_rules,
                "updated_at": now,
            }
            await db.price_books.insert_one(pb_doc, session=session)
            created_price_book_ids.append(pb_id)
        else:
            pb_id = str(existing_pb["_id"])
            if pb_id not in prior_price_books_snapshot:
                prior_price_books_snapshot[pb_id] = copy.deepcopy(existing_pb)
            merged_rules = [
                er
                for er in existing_pb.get("rules", [])
                if not any(
                    str(er.get("sku")) == nr["sku"] and str(er.get("min_qty")) == nr["min_qty"]
                    for nr in new_rules
                )
            ]
            merged_rules.extend(new_rules)
            updated_pb = {
                **existing_pb,
                "rules": merged_rules,
                "effective_from": eff_from or existing_pb.get("effective_from"),
                "effective_to": eff_to or existing_pb.get("effective_to"),
                "updated_at": now,
            }
            await db.price_books.replace_one({"_id": pb_id, "org_id": org_id}, updated_pb, session=session)

    prior_snapshots = {
        "products": prior_products_snapshot,
        "created_product_ids": created_product_ids,
        "created_stock_snapshot_ids": created_stock_snapshot_ids,
        "price_books": list(prior_price_books_snapshot.values()),
        "created_price_book_ids": created_price_book_ids,
        "touched_skus": touched_skus,
    }

    await db.catalog_batches.update_one(
        {"_id": batch_id, "org_id": org_id},
        {
            "$set": {
                "status": "committed",
                "committed_at": now,
                "committed_by": actor_id,
                "prior_snapshots": prior_snapshots,
            }
        },
        session=session,
    )

    await record_audit_event(
        db,
        org_id=org_id,
        actor_id=actor_id,
        actor_email=actor_email,
        action="catalog.import.committed",
        record_type="catalog_batch",
        record_id=batch_id,
        version=version_num,
        details=batch["diff_summary"],
        session=session,
    )

    return {
        "batch_id": batch_id,
        "version_num": version_num,
        "status": "committed",
        "committed_at": now.isoformat(),
        "diff_summary": batch["diff_summary"],
        "created_products": len(created_product_ids),
        "updated_products": len(prior_products_snapshot),
        "stock_snapshots_created": len(created_stock_snapshot_ids),
    }


async def rollback_catalog_batch(
    db: AsyncDatabase[dict[str, Any]],
    org_id: str,
    batch_id: str,
    actor_id: str,
    actor_email: str,
    session: AsyncClientSession | None = None,
) -> dict[str, Any]:
    """Safely roll back a committed catalog batch using its saved prior snapshots."""
    batch = await db.catalog_batches.find_one({"_id": batch_id, "org_id": org_id}, session=session)
    if not batch:
        raise QuoteAIError(404, "BATCH_NOT_FOUND", f"Catalog batch '{batch_id}' not found.")
    if batch.get("status") != "committed":
        raise QuoteAIError(
            409,
            "BATCH_NOT_COMMITTED",
            f"Only committed batches can be rolled back (current status: '{batch.get('status')}').",
        )

    version_num = int(batch["version_num"])
    snaps = batch.get("prior_snapshots") or {}
    touched_skus = set(snaps.get("touched_skus") or [])

    # Guard against corrupting newer committed edits on overlapping SKUs
    newer_batches = await _cursor_all(
        db.catalog_batches.find(
            {"org_id": org_id, "status": "committed", "version_num": {"$gt": version_num}},
            session=session,
        )
    )
    for nb in newer_batches:
        nb_skus = set((nb.get("prior_snapshots") or {}).get("touched_skus") or [])
        overlap = sorted(touched_skus & nb_skus)
        if overlap:
            raise QuoteAIError(
                409,
                "ROLLBACK_CONFLICT_NEWER_BATCH",
                f"Cannot safely roll back batch v{version_num}: newer committed batch v{nb['version_num']} modified overlapping SKUs {overlap[:5]}. Roll back newer batch first.",
                {"blocking_batch_id": nb["_id"], "overlapping_skus": overlap},
            )

    # 1. Restore modified existing products to their exact prior snapshots
    for prior_prod in snaps.get("products") or []:
        await db.products.replace_one(
            {"_id": prior_prod["_id"], "org_id": org_id},
            prior_prod,
            upsert=True,
            session=session,
        )

    # 2. Delete ONLY newly created products from this batch
    created_prod_ids = snaps.get("created_product_ids") or []
    if created_prod_ids:
        await db.products.delete_many(
            {"_id": {"$in": created_prod_ids}, "org_id": org_id},
            session=session,
        )

    # 3. Delete ONLY stock snapshots inserted by this batch
    created_stk_ids = snaps.get("created_stock_snapshot_ids") or []
    if created_stk_ids:
        await db.stock_snapshots.delete_many(
            {"_id": {"$in": created_stk_ids}, "org_id": org_id},
            session=session,
        )

    # 4. Restore modified price books & delete newly created price books
    for prior_pb in snaps.get("price_books") or []:
        await db.price_books.replace_one(
            {"_id": prior_pb["_id"], "org_id": org_id},
            prior_pb,
            upsert=True,
            session=session,
        )
    created_pb_ids = snaps.get("created_price_book_ids") or []
    if created_pb_ids:
        await db.price_books.delete_many(
            {"_id": {"$in": created_pb_ids}, "org_id": org_id},
            session=session,
        )

    now = datetime.now(UTC)
    await db.catalog_batches.update_one(
        {"_id": batch_id, "org_id": org_id},
        {
            "$set": {
                "status": "rolled_back",
                "rolled_back_at": now,
                "rolled_back_by": actor_id,
            }
        },
        session=session,
    )

    await record_audit_event(
        db,
        org_id=org_id,
        actor_id=actor_id,
        actor_email=actor_email,
        action="catalog.import.rolled_back",
        record_type="catalog_batch",
        record_id=batch_id,
        version=version_num,
        details={
            "restored_products": len(snaps.get("products") or []),
            "deleted_created_products": len(created_prod_ids),
            "deleted_stock_snapshots": len(created_stk_ids),
        },
        session=session,
    )

    return {
        "batch_id": batch_id,
        "version_num": version_num,
        "status": "rolled_back",
        "rolled_back_at": now.isoformat(),
        "restored_products": len(snaps.get("products") or []),
        "deleted_created_products": len(created_prod_ids),
    }


async def list_catalog_batches(
    db: AsyncDatabase[dict[str, Any]],
    org_id: str,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Return tenant catalog batch history sorted newest first (without heavy row blobs)."""
    cursor = db.catalog_batches.find({"org_id": org_id}).sort("version_num", -1).limit(limit)
    batches = await _cursor_all(cursor)
    return [
        {
            "batch_id": b["_id"],
            "version_num": b.get("version_num"),
            "filename": b.get("filename"),
            "source_type": b.get("source_type"),
            "status": b.get("status"),
            "can_commit": b.get("can_commit", False),
            "diff_summary": b.get("diff_summary"),
            "created_at": b.get("created_at"),
            "committed_at": b.get("committed_at"),
            "rolled_back_at": b.get("rolled_back_at"),
        }
        for b in batches
    ]


async def get_catalog_batch(
    db: AsyncDatabase[dict[str, Any]],
    org_id: str,
    batch_id: str,
) -> dict[str, Any]:
    """Return full details for a specific catalog import batch."""
    batch = await db.catalog_batches.find_one({"_id": batch_id, "org_id": org_id})
    if not batch:
        raise QuoteAIError(404, "BATCH_NOT_FOUND", f"Catalog batch '{batch_id}' not found.")
    return {k: v for k, v in batch.items() if k not in ("normalized_rows", "prior_snapshots")}
