"""ReportLab A4 branded quotation PDF generator with Unicode support and zero internal leakage."""

from __future__ import annotations

import io
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from PIL import UnidentifiedImageError
from reportlab.graphics.shapes import Circle, Drawing, Line, Rect
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Image as RLImage
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from backend.app.core.decimals import fmt_currency_display, to_decimal

_FONTS_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
_FONTS_REGISTERED = False


def register_quoteai_fonts() -> None:
    """Register bundled DejaVuSans TrueType fonts for ₹, ×, ±, Ø Unicode rendering."""
    global _FONTS_REGISTERED
    if _FONTS_REGISTERED:
        return
    pdfmetrics.registerFont(TTFont("DejaVuSans", str(_FONTS_DIR / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", str(_FONTS_DIR / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFont(
        TTFont("DejaVuSans-Oblique", str(_FONTS_DIR / "DejaVuSans-Oblique.ttf"))
    )
    pdfmetrics.registerFont(TTFont("DejaVuSansMono", str(_FONTS_DIR / "DejaVuSansMono.ttf")))
    pdfmetrics.registerFontFamily(
        "DejaVuSans",
        normal="DejaVuSans",
        bold="DejaVuSans-Bold",
        italic="DejaVuSans-Oblique",
        boldItalic="DejaVuSans-Bold",
    )
    _FONTS_REGISTERED = True


def _build_q_mark_drawing(size: float = 28.0) -> Drawing:
    """Create crisp monochrome geometric Q emblem as a vector ReportLab Drawing."""
    d = Drawing(size, size)
    d.add(
        Rect(
            0,
            0,
            size,
            size,
            rx=5,
            ry=5,
            fillColor=colors.HexColor("#0F172A"),
            strokeColor=colors.HexColor("#0F172A"),
            strokeWidth=0,
        )
    )
    cx = size * 0.48
    cy = size * 0.52
    r = size * 0.25
    d.add(
        Circle(
            cx,
            cy,
            r,
            fillColor=None,
            strokeColor=colors.white,
            strokeWidth=2.5,
        )
    )
    d.add(
        Line(
            cx + r * 0.35,
            cy - r * 0.35,
            size * 0.80,
            size * 0.20,
            strokeColor=colors.white,
            strokeWidth=2.5,
            strokeLineCap=1,
        )
    )
    return d


class _NumberedWatermarkCanvas(canvas.Canvas):
    """Canvas that renders Page X of Y footers and diagonal DRAFT/SAMPLE watermarks."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._watermark_text: str | None = kwargs.pop("watermark_text", None)
        self._footer_left: str = kwargs.pop("footer_left", "QuoteAI")
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total_pages = len(self._saved_page_states)
        for idx, state in enumerate(self._saved_page_states, start=1):
            self.__dict__.update(state)
            self._draw_chrome(page_num=idx, total_pages=total_pages)
            super().showPage()
        super().save()

    def _draw_chrome(self, *, page_num: int, total_pages: int) -> None:
        width, height = A4
        self.saveState()

        if self._watermark_text:
            self.saveState()
            self.translate(width / 2.0, height / 2.0)
            self.rotate(42)
            self.setFont("DejaVuSans-Bold", 64)
            self.setFillColor(colors.Color(0.39, 0.45, 0.55, alpha=0.11))
            self.drawCentredString(0, 0, self._watermark_text)
            self.restoreState()

        # Footer divider & page numbers
        self.setStrokeColor(colors.HexColor("#E2E8F0"))
        self.setLineWidth(0.6)
        self.line(15 * mm, 13 * mm, width - 15 * mm, 13 * mm)

        self.setFont("DejaVuSans", 7.5)
        self.setFillColor(colors.HexColor("#64748B"))
        self.drawString(15 * mm, 8.5 * mm, self._footer_left[:95])
        self.drawRightString(width - 15 * mm, 8.5 * mm, f"Page {page_num} of {total_pages}")
        self.restoreState()


def _format_date(val: Any) -> str:
    if not val:
        return "—"
    if isinstance(val, datetime):
        return val.strftime("%d %b %Y")
    if isinstance(val, str):
        try:
            dt = datetime.fromisoformat(val)
            return dt.strftime("%d %b %Y")
        except ValueError:
            return val[:10]
    return str(val)


def _money_cell(val: Any, currency: str) -> str:
    return fmt_currency_display(to_decimal(val or "0.00"), currency)


def _build_logo_flowable(logo_bytes: bytes | None) -> RLImage | None:
    if not logo_bytes:
        return None
    try:
        with PILImage.open(io.BytesIO(logo_bytes)) as img:
            w_px, h_px = img.size
        if w_px <= 0 or h_px <= 0:
            return None
        max_w = 34 * mm
        max_h = 12 * mm
        scale = min(max_w / w_px, max_h / h_px)
        return RLImage(io.BytesIO(logo_bytes), width=w_px * scale, height=h_px * scale)
    except (OSError, ValueError, UnidentifiedImageError):
        return None


def generate_quote_pdf(
    *,
    workspace: dict[str, Any],
    customer: dict[str, Any] | None,
    quote: dict[str, Any],
    revision: dict[str, Any],
    logo_bytes: bytes | None = None,
) -> bytes:
    """Render a branded A4 quotation PDF from customer-safe quote snapshot fields only."""
    register_quoteai_fonts()

    status = str(revision.get("status", quote.get("status", "draft"))).lower()
    is_sample = bool(quote.get("is_sample") or workspace.get("is_sample"))
    is_draft = status not in ("issued", "accepted")

    watermark_text: str | None = None
    if is_sample:
        watermark_text = "SAMPLE"
    elif is_draft:
        watermark_text = "DRAFT"

    currency = str(revision.get("currency") or workspace.get("default_currency") or "INR")
    quote_number = quote.get("quote_number") or f"DRAFT-{str(quote.get('_id', ''))[-6:].upper()}"
    version = int(revision.get("version", 1))
    supplier_name = str(workspace.get("name") or "QuoteAI Supplier")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=f"Quotation {quote_number} v{version}",
        author=supplier_name,
    )

    base = getSampleStyleSheet()
    s_title = ParagraphStyle(
        "QTitle",
        parent=base["Normal"],
        fontName="DejaVuSans-Bold",
        fontSize=16,
        leading=20,
        textColor=colors.HexColor("#0F172A"),
        alignment=TA_RIGHT,
    )
    s_org = ParagraphStyle(
        "QOrg",
        parent=base["Normal"],
        fontName="DejaVuSans-Bold",
        fontSize=12.5,
        leading=16,
        textColor=colors.HexColor("#0F172A"),
    )
    s_small = ParagraphStyle(
        "QSmall",
        parent=base["Normal"],
        fontName="DejaVuSans",
        fontSize=8.2,
        leading=11.5,
        textColor=colors.HexColor("#334155"),
    )
    s_small_right = ParagraphStyle(
        "QSmallRight",
        parent=s_small,
        alignment=TA_RIGHT,
    )
    s_cell = ParagraphStyle(
        "QCell",
        parent=base["Normal"],
        fontName="DejaVuSans",
        fontSize=8.0,
        leading=10.5,
        textColor=colors.HexColor("#0F172A"),
        alignment=TA_LEFT,
    )
    s_cell_mono = ParagraphStyle(
        "QCellMono",
        parent=s_cell,
        fontName="DejaVuSansMono",
        fontSize=7.4,
    )
    s_cell_right = ParagraphStyle(
        "QCellRight",
        parent=s_cell,
        alignment=TA_RIGHT,
    )
    s_th = ParagraphStyle(
        "QTh",
        parent=base["Normal"],
        fontName="DejaVuSans-Bold",
        fontSize=7.8,
        leading=10,
        textColor=colors.white,
        alignment=TA_LEFT,
    )
    s_th_right = ParagraphStyle("QThRight", parent=s_th, alignment=TA_RIGHT)
    s_section = ParagraphStyle(
        "QSection",
        parent=base["Normal"],
        fontName="DejaVuSans-Bold",
        fontSize=9.2,
        leading=13,
        textColor=colors.HexColor("#0F172A"),
    )

    story: list[Any] = []

    # Header block: Brand mark + optional logo + supplier info | Quotation metadata
    logo_img = _build_logo_flowable(logo_bytes)
    mark_row: list[Any] = [_build_q_mark_drawing(26.0)]
    if logo_img is not None:
        mark_row.append(logo_img)
    brand_tbl = Table([mark_row], colWidths=[30] + ([100] if logo_img else []))
    brand_tbl.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )

    supplier_lines = [f"<b>{escape(supplier_name)}</b>"]
    if workspace.get("address"):
        supplier_lines.append(escape(str(workspace["address"])))
    if workspace.get("gstin"):
        supplier_lines.append(f"GSTIN: {escape(str(workspace['gstin']))}")
    contact_bits = [
        str(x) for x in (workspace.get("contact_phone"), workspace.get("contact_email")) if x
    ]
    if contact_bits:
        supplier_lines.append(escape("  |  ".join(contact_bits)))

    left_header = [
        brand_tbl,
        Paragraph(supplier_lines[0], s_org),
        Paragraph("<br/>".join(supplier_lines[1:]), s_small) if len(supplier_lines) > 1 else Spacer(1, 1),
    ]

    banner = "QUOTATION" if not is_draft else "QUOTATION (DRAFT)"
    meta_rows = [
        f"<b>Quote No:</b> {escape(str(quote_number))} (Rev v{version})",
        f"<b>Status:</b> {escape(status.replace('_', ' ').upper())}",
        f"<b>Issue Date:</b> {_format_date(revision.get('issued_at') or quote.get('created_at'))}",
        f"<b>Valid Until:</b> {_format_date(revision.get('valid_until'))}",
        f"<b>Currency:</b> {escape(currency)}",
    ]
    right_header = [
        Paragraph(banner, s_title),
        Spacer(1, 4),
        Paragraph("<br/>".join(meta_rows), s_small_right),
    ]

    header_tbl = Table([[left_header, right_header]], colWidths=[105 * mm, 75 * mm])
    header_tbl.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LINEBELOW", (0, 0), (-1, -1), 1.0, colors.HexColor("#0F172A")),
            ]
        )
    )
    story.append(header_tbl)
    story.append(Spacer(1, 5 * mm))

    # Customer & Commercial Terms Block
    cust_name = str((customer or {}).get("name") or quote.get("customer_name") or "Valued Customer")
    bill_to = str((customer or {}).get("bill_to") or "—")
    ship_to = str((customer or {}).get("ship_to") or bill_to or "—")
    cust_contact = ", ".join(
        str(x)
        for x in (
            (customer or {}).get("contact_name"),
            (customer or {}).get("contact_email"),
            (customer or {}).get("contact_phone"),
        )
        if x
    )
    pay_terms = str((customer or {}).get("payment_terms") or "Net 30 days")
    deliv_terms = str((customer or {}).get("delivery_terms") or "Ex-Works")

    bill_html = f"<b>Bill To:</b><br/><b>{escape(cust_name)}</b><br/>{escape(bill_to)}"
    if cust_contact:
        bill_html += f"<br/>Attn: {escape(cust_contact)}"
    ship_html = (
        f"<b>Ship To &amp; Commercial Terms:</b><br/>{escape(ship_to)}"
        f"<br/><b>Payment:</b> {escape(pay_terms)}<br/><b>Delivery:</b> {escape(deliv_terms)}"
    )

    cust_tbl = Table(
        [[Paragraph(bill_html, s_small), Paragraph(ship_html, s_small)]],
        colWidths=[90 * mm, 90 * mm],
    )
    cust_tbl.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(cust_tbl)

    if revision.get("is_partial"):
        story.append(Spacer(1, 3 * mm))
        partial_notice = Table(
            [
                [
                    Paragraph(
                        "<b>Partial Quotation Notice:</b> Certain requested RFQ items are excluded "
                        "pending buyer clarification (see Excluded Items section below).",
                        s_small,
                    )
                ]
            ],
            colWidths=[180 * mm],
        )
        partial_notice.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FEF3C7")),
                    ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#F59E0B")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(partial_notice)

    story.append(Spacer(1, 5 * mm))

    # Line items table (repeating header across pages, customer-safe fields ONLY)
    col_widths = [9 * mm, 28 * mm, 55 * mm, 16 * mm, 11 * mm, 21 * mm, 12 * mm, 28 * mm]
    table_rows: list[list[Any]] = [
        [
            Paragraph("#", s_th),
            Paragraph("SKU", s_th),
            Paragraph("Item Description", s_th),
            Paragraph("Qty", s_th_right),
            Paragraph("Unit", s_th),
            Paragraph("Unit Price", s_th_right),
            Paragraph("Disc %", s_th_right),
            Paragraph("Line Total", s_th_right),
        ]
    ]

    for line in revision.get("lines", []):
        desc_text = escape(str(line.get("description") or ""))
        if line.get("lead_time_note"):
            desc_text += f"<br/><font color='#64748B' size='7'>Lead time: {escape(str(line['lead_time_note']))}</font>"
        disc_val = to_decimal(line.get("discount_pct") or "0.00")
        disc_str = f"{disc_val:.2f}%" if disc_val > Decimal(0) else "—"

        table_rows.append(
            [
                Paragraph(str(line.get("line_no", "")), s_cell),
                Paragraph(escape(str(line.get("sku") or "")), s_cell_mono),
                Paragraph(desc_text, s_cell),
                Paragraph(escape(str(line.get("quoted_qty") or "0")), s_cell_right),
                Paragraph(escape(str(line.get("selling_unit") or "pcs")), s_cell),
                Paragraph(_money_cell(line.get("unit_price"), currency), s_cell_right),
                Paragraph(disc_str, s_cell_right),
                Paragraph(_money_cell(line.get("net_amount"), currency), s_cell_right),
            ]
        )

    lines_tbl = Table(table_rows, colWidths=col_widths, repeatRows=1, splitByRow=True)
    lines_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(lines_tbl)
    story.append(Spacer(1, 5 * mm))

    # Totals summary + Bank & Terms kept cleanly together so totals never orphan
    totals = revision.get("totals") or {}
    summary_rows: list[list[Any]] = [
        [Paragraph("Gross Subtotal", s_cell), Paragraph(_money_cell(totals.get("gross_subtotal"), currency), s_cell_right)],
        [Paragraph("Discount", s_cell), Paragraph(_money_cell(totals.get("discount_total"), currency), s_cell_right)],
        [Paragraph("Net Subtotal (Taxable)", s_cell), Paragraph(_money_cell(totals.get("net_subtotal"), currency), s_cell_right)],
    ]
    for tb in totals.get("tax_breakdown") or []:
        label = f"{escape(str(tb.get('name', 'Tax')))} @ {escape(str(tb.get('rate_pct', '0.00')))}%"
        summary_rows.append(
            [Paragraph(label, s_cell), Paragraph(_money_cell(tb.get("amount"), currency), s_cell_right)]
        )
    for ch in revision.get("charges") or []:
        summary_rows.append(
            [
                Paragraph(escape(str(ch.get("label", "Charge"))), s_cell),
                Paragraph(_money_cell(ch.get("amount"), currency), s_cell_right),
            ]
        )
    summary_rows.append(
        [
            Paragraph("<b>GRAND TOTAL</b>", s_section),
            Paragraph(f"<b>{_money_cell(totals.get('grand_total'), currency)}</b>", ParagraphStyle("QGrand", parent=s_section, alignment=TA_RIGHT)),
        ]
    )

    totals_tbl = Table(summary_rows, colWidths=[50 * mm, 32 * mm])
    totals_tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F1F5F9")),
                ("LINEABOVE", (0, -1), (-1, -1), 1.0, colors.HexColor("#0F172A")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )

    bank_html = ""
    if workspace.get("bank_details"):
        bank_html = f"<b>Bank Details for Remittance:</b><br/>{escape(str(workspace['bank_details']))}<br/><br/>"
    terms = revision.get("customer_terms") or workspace.get("standard_terms") or []
    terms_html = "<b>Terms &amp; Conditions:</b><br/>" + "<br/>".join(
        f"• {escape(str(t))}" for t in terms[:10]
    )
    left_summary = Paragraph(bank_html + terms_html, s_small)

    footer_grid = Table([[left_summary, totals_tbl]], colWidths=[96 * mm, 84 * mm])
    footer_grid.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(KeepTogether([footer_grid]))

    # Excluded lines table (if partial)
    excluded = revision.get("excluded_lines") or []
    if excluded:
        story.append(Spacer(1, 5 * mm))
        excl_rows: list[list[Any]] = [
            [
                Paragraph("Line #", s_th),
                Paragraph("Excluded Item", s_th),
                Paragraph("Reason", s_th),
            ]
        ]
        for ex in excluded:
            excl_rows.append(
                [
                    Paragraph(str(ex.get("line_no", "")), s_cell),
                    Paragraph(escape(str(ex.get("description", ""))), s_cell),
                    Paragraph(escape(str(ex.get("reason", ""))), s_cell),
                ]
            )
        excl_tbl = Table(excl_rows, colWidths=[18 * mm, 92 * mm, 70 * mm], repeatRows=1)
        excl_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#475569")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(KeepTogether([Paragraph("Excluded RFQ Items", s_section), Spacer(1, 2 * mm), excl_tbl]))

    footer_left = f"{supplier_name}  •  {quote_number} (Rev v{version})"
    doc.build(
        story,
        canvasmaker=lambda *args, **kwargs: _NumberedWatermarkCanvas(
            *args,
            watermark_text=watermark_text,
            footer_left=footer_left,
            **kwargs,
        ),
    )
    return buf.getvalue()
