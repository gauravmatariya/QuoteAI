"""Customer-facing openpyxl XLSX quotation export with formula-injection hardening."""

from __future__ import annotations

import io
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from backend.app.core.decimals import to_decimal

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_excel_text(value: Any) -> str:
    """Neutralize Excel/CSV formula injection prefixes on any untrusted text field."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    if text[0] in _FORMULA_PREFIXES or text.lstrip(" ").startswith(_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def _currency_number_format(currency: str) -> str:
    ccy = currency.strip().upper()
    if ccy == "INR":
        return '"₹"#,##0.00'
    if ccy == "USD":
        return '"$"#,##0.00'
    if ccy == "EUR":
        return '"€"#,##0.00'
    if ccy == "GBP":
        return '"£"#,##0.00'
    return f'"{ccy} "#,##0.00'


def _numeric_decimal(val: Any) -> Decimal:
    return to_decimal(val if val is not None else "0", field_name="xlsx_numeric")


def generate_quote_xlsx(
    *,
    workspace: dict[str, Any],
    customer: dict[str, Any] | None,
    quote: dict[str, Any],
    revision: dict[str, Any],
) -> bytes:
    """Generate customer-safe XLSX quotation preserving genuine numeric monetary cells."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Quotation"

    currency = str(revision.get("currency") or workspace.get("default_currency") or "INR")
    ccy_fmt = _currency_number_format(currency)
    quote_number = quote.get("quote_number") or f"DRAFT-{str(quote.get('_id', ''))[-6:].upper()}"
    version = int(revision.get("version", 1))

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    sub_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    title_font = Font(name="Calibri", size=14, bold=True, color="0F172A")
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    ws["A1"] = safe_excel_text(workspace.get("name") or "QuoteAI Supplier")
    ws["A1"].font = title_font
    ws["A2"] = safe_excel_text(f"Quotation: {quote_number} (Rev v{version})")
    ws["A2"].font = bold_font
    ws["D2"] = safe_excel_text(f"Currency: {currency}")
    ws["A3"] = safe_excel_text(
        f"Customer: {(customer or {}).get('name') or quote.get('customer_name') or 'Customer'}"
    )
    ws["D3"] = safe_excel_text(f"Status: {revision.get('status', 'draft')}")
    if workspace.get("gstin"):
        ws["A4"] = safe_excel_text(f"GSTIN: {workspace['gstin']}")
    if revision.get("valid_until"):
        ws["D4"] = safe_excel_text(f"Valid Until: {str(revision['valid_until'])[:10]}")

    headers = [
        "Line #",
        "SKU",
        "Description",
        "Requested Qty",
        "Quoted Qty",
        "Unit",
        "Unit Price",
        "Gross Amount",
        "Discount %",
        "Discount Amount",
        "Net Amount",
        "Tax Amount",
        "Line Total",
    ]
    start_row = 6
    for col_idx, heading in enumerate(headers, start=1):
        cell = ws.cell(row=start_row, column=col_idx, value=heading)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="right" if col_idx >= 4 and col_idx != 6 else "left")
        cell.border = thin_border

    ws.freeze_panes = f"A{start_row + 1}"

    row_idx = start_row + 1
    for line in revision.get("lines", []):
        ws.cell(row=row_idx, column=1, value=int(line.get("line_no", row_idx - start_row)))
        c_sku = ws.cell(row=row_idx, column=2, value=safe_excel_text(line.get("sku")))
        c_sku.data_type = "s"
        c_desc = ws.cell(row=row_idx, column=3, value=safe_excel_text(line.get("description")))
        c_desc.data_type = "s"
        c_req = ws.cell(row=row_idx, column=4, value=_numeric_decimal(line.get("requested_qty")))
        c_qty = ws.cell(row=row_idx, column=5, value=_numeric_decimal(line.get("quoted_qty")))
        c_unit = ws.cell(row=row_idx, column=6, value=safe_excel_text(line.get("selling_unit")))
        c_unit.data_type = "s"
        c_up = ws.cell(row=row_idx, column=7, value=_numeric_decimal(line.get("unit_price")))
        c_gross = ws.cell(row=row_idx, column=8, value=_numeric_decimal(line.get("gross_amount")))
        c_dpct = ws.cell(row=row_idx, column=9, value=_numeric_decimal(line.get("discount_pct")))
        c_damt = ws.cell(row=row_idx, column=10, value=_numeric_decimal(line.get("discount_amount")))
        c_net = ws.cell(row=row_idx, column=11, value=_numeric_decimal(line.get("net_amount")))
        c_tax = ws.cell(row=row_idx, column=12, value=_numeric_decimal(line.get("tax_amount")))
        c_tot = ws.cell(row=row_idx, column=13, value=_numeric_decimal(line.get("line_total")))

        for cell in (c_up, c_gross, c_damt, c_net, c_tax, c_tot):
            cell.number_format = ccy_fmt
        c_dpct.number_format = '0.00"%"'
        c_req.number_format = "#,##0.###"
        c_qty.number_format = "#,##0.###"

        for col_idx in range(1, 14):
            ws.cell(row=row_idx, column=col_idx).border = thin_border
        row_idx += 1

    # Totals summary section
    totals = revision.get("totals") or {}
    row_idx += 1
    summary_pairs: list[tuple[str, Decimal]] = [
        ("Gross Subtotal", _numeric_decimal(totals.get("gross_subtotal"))),
        ("Discount Total", _numeric_decimal(totals.get("discount_total"))),
        ("Net Subtotal", _numeric_decimal(totals.get("net_subtotal"))),
    ]
    for tb in totals.get("tax_breakdown") or []:
        summary_pairs.append(
            (f"{tb.get('name', 'Tax')} ({tb.get('rate_pct', '0.00')}%)", _numeric_decimal(tb.get("amount")))
        )
    for ch in revision.get("charges") or []:
        summary_pairs.append((str(ch.get("label", "Charge")), _numeric_decimal(ch.get("amount"))))
    summary_pairs.append(("Grand Total", _numeric_decimal(totals.get("grand_total"))))

    for idx_s, (label, amount_val) in enumerate(summary_pairs):
        lbl_cell = ws.cell(row=row_idx, column=11, value=safe_excel_text(label))
        lbl_cell.data_type = "s"
        val_cell = ws.cell(row=row_idx, column=13, value=amount_val)
        val_cell.number_format = ccy_fmt
        lbl_cell.border = thin_border
        val_cell.border = thin_border
        if idx_s == len(summary_pairs) - 1:
            lbl_cell.font = bold_font
            val_cell.font = bold_font
            lbl_cell.fill = sub_fill
            val_cell.fill = sub_fill
        row_idx += 1

    # Customer terms (formula-safe)
    terms = revision.get("customer_terms") or []
    if terms:
        row_idx += 1
        ws.cell(row=row_idx, column=1, value="Terms & Conditions").font = bold_font
        row_idx += 1
        for term in terms:
            c_term = ws.cell(row=row_idx, column=1, value=safe_excel_text(term))
            c_term.data_type = "s"
            row_idx += 1

    # Excluded lines sheet if partial
    excluded = revision.get("excluded_lines") or []
    if excluded:
        ex_ws = wb.create_sheet(title="Excluded Lines")
        for idx_h, h in enumerate(["Line #", "Description", "Reason"], start=1):
            c = ex_ws.cell(row=1, column=idx_h, value=h)
            c.font = header_font
            c.fill = header_fill
        for idx_r, ex in enumerate(excluded, start=2):
            ex_ws.cell(row=idx_r, column=1, value=int(ex.get("line_no", idx_r - 1)))
            c2 = ex_ws.cell(row=idx_r, column=2, value=safe_excel_text(ex.get("description")))
            c2.data_type = "s"
            c3 = ex_ws.cell(row=idx_r, column=3, value=safe_excel_text(ex.get("reason")))
            c3.data_type = "s"
        ex_ws.column_dimensions["A"].width = 10
        ex_ws.column_dimensions["B"].width = 48
        ex_ws.column_dimensions["C"].width = 48

    widths = [8, 22, 44, 14, 12, 8, 14, 15, 11, 15, 15, 14, 16]
    for idx_w, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx_w)].width = w

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
