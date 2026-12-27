"""Branded A4 quotation PDF generator using ReportLab and embedded DejaVuSans fonts."""

from backend.app.services.pdf.generator import generate_quote_pdf, register_quoteai_fonts

__all__ = ["generate_quote_pdf", "register_quoteai_fonts"]
