"""Multi-format RFQ extraction (.eml, text, CSV, XLSX, text-first PDF + OCR fallback) and spec parser."""

from __future__ import annotations

import csv
import email.parser
import html as html_lib
import io
import re
from decimal import Decimal
from email import policy
from email.message import MIMEPart
from functools import lru_cache
from pathlib import Path
from typing import Any

import openpyxl
import pdfplumber
import pypdf
import pypdfium2 as pdfium
from PIL import Image, ImageOps

from backend.app.core.decimals import fmt_qty_str, to_decimal
from backend.app.core.errors import QuoteAIError
from backend.app.models.schemas import (
    ExtractedLineDraft,
    ExtractedLineFields,
    ExtractionMethod,
    SourceKind,
    SourceLocation,
)
from backend.app.services.matching.normalizer import (
    convert_length_to_mm,
    normalize_bearing_clearance,
    normalize_bearing_seal,
    normalize_code,
    normalize_finish,
    normalize_grade,
    normalize_head_style,
    normalize_material,
    normalize_standard,
    normalize_thread_size,
    normalize_thread_system,
    normalize_unicode_symbols,
    normalize_unit,
)

OCR_CONFIDENCE_THRESHOLD = Decimal("0.78")

_UNIT_WORDS_REGEX = (
    r"pcs|pc|pieces|piece|nos|no|nr|ea|each|units|unit|boxes|box|bx|"
    r"packs|pack|pkts|pkt|packets|packet|pkg|cartons|carton|ctns|ctn|"
    r"sets|set|pairs|pair|rolls|roll|bags|bag|kgs|kg|gms|gm|g|mtrs|mtr|meters|meter|metres|metre|m"
)

_LABELED_CODE_RE = re.compile(
    r"(?:^|[\s,;(|])(?:SKU|MPN|P/N|PN|PART\s*(?:NO|NUMBER|CODE|#)|ITEM\s*(?:NO|CODE)|CODE)"
    r"\s*[:#=\-]?\s*([A-Za-z0-9][A-Za-z0-9._/\-]{1,48})",
    re.IGNORECASE,
)

# Leading-zero standalone numeric SKU e.g. 00128 (must have >=2 chars starting with 0, not decimal 0.5, not part of hyphenated code, not unit-attached)
_LEADING_ZERO_CODE_RE = re.compile(
    rf"(?<![\w.\-/])(0\d{{2,15}})(?![\w.\-/]|\s*(?:mm|cm|m|kg|g|in|inch|%|{_UNIT_WORDS_REGEX})\b)",
    re.IGNORECASE,
)

# Hyphenated / structured MPN e.g. KF-M8X40-316, KF-DIN912-M10X50-12.9, BR-6205-2RS-C3
_HYPHEN_MPN_RE = re.compile(
    r"(?<![A-Za-z0-9\-])([A-Za-z]{1,6}(?:-[A-Za-z0-9./]{1,16}){1,5})(?![A-Za-z0-9\-])"
)

# Standard bearing series code e.g. 6205, 6205-2RS, 6205-2RS-C3, 6205ZZ, 6308-2Z/C3
_BEARING_CODE_RE = re.compile(
    r"\b((?:6[02389]\d{2}|7[23]\d{2}|3[023]\d{2}|22\d{2}|NU\d{3,4}|NJ\d{3,4})"
    r"(?:\s*[-/]?\s*(?:2RS1?|2RSH|2RSR|DDU|LLU|2RZ|2Z|ZZ|RS1?|Z|OPEN))?"
    r"(?:\s*[-/]?\s*(?:C[2345N]))?)\b",
    re.IGNORECASE,
)

_NON_MPN_PREFIXES = frozenset(
    {
        "DIN",
        "ISO",
        "ASTM",
        "ASME",
        "ANSI",
        "SS",
        "AISI",
        "GRADE",
        "A2",
        "A4",
        "BSP",
        "BSPT",
        "BSPP",
        "NPT",
        "NPTF",
    }
)

_STANDARD_RE = re.compile(
    r"\b((?:DIN|ISO|IS|ASTM|ASME|ANSI|BS)\s*[-]?\s*[A-Z]?\d+(?:\.\d+)*)\b",
    re.IGNORECASE,
)

_GRADE_RE = re.compile(
    rf"\b(SS\s*-?\s*316L|SS\s*-?\s*316|SS\s*-?\s*304L|SS\s*-?\s*304|"
    rf"AISI\s*-?\s*316L?|AISI\s*-?\s*304L?|316L|304L|A4(?:-\d{{2}})?|A2(?:-\d{{2}})?|"
    rf"A193[-\s]*B7|B8M|B8|B7|12\.9|10\.9|8\.8|5\.8|4\.8)\b|"
    rf"(?<!Qty[:\s])\b(316|304)\b(?!\s*(?:{_UNIT_WORDS_REGEX}|mm|cm|m|kg|%|inr|rs|usd)\b)",
    re.IGNORECASE,
)

_COUNT_UNIT_LOOKAHEAD = (
    r"pcs|pc|pieces|piece|nos|no|nr|ea|each|units|unit|boxes|box|bx|"
    r"packs|pack|pkts|pkt|packets|packet|pkg|cartons|carton|ctns|ctn|"
    r"sets|set|pairs|pair|rolls|roll|bags|bag|kgs|kg"
)

_METRIC_SPEC_RE = re.compile(
    rf"\bM\s*(\d+(?:\.\d+)?)\s*"
    rf"(?:x\s*(?!\d[\d,]*(?:\.\d+)?\s*(?:{_COUNT_UNIT_LOOKAHEAD})\b)(\d+(?:\.\d+)?|\?+|_+))?"
    rf"(?:\s*x\s*(?!\d[\d,]*(?:\.\d+)?\s*(?:{_COUNT_UNIT_LOOKAHEAD})\b)(\d+(?:\.\d+)?|\?+|_+))?"
    rf"\s*(mm|cm|m)?\b",
    re.IGNORECASE,
)

_EXPLICIT_QTY_RE = re.compile(
    rf"(?:\bQty\b|\bQuantity\b|\bQ\b)\s*[:=\-]?\s*(\d[\d,]*(?:\.\d+)?)\s*({_UNIT_WORDS_REGEX})?\b",
    re.IGNORECASE,
)

_NUM_UNIT_QTY_RE = re.compile(
    rf"(?<![\w./-])(\d[\d,]*(?:\.\d+)?)\s*({_UNIT_WORDS_REGEX})\b",
    re.IGNORECASE,
)

_LEADING_NUM_X_RE = re.compile(r"^\s*(\d[\d,]*)\s*[x]\s+(?=M\d|\w)", re.IGNORECASE)

_ILLEGIBLE_RE = re.compile(
    r"(\?\?+|\[\s*illegible\s*\]|\billegible\b|\bunreadable\b|\u25a1|\ufffd|_{3,}|#{3,}|\*{3,})",
    re.IGNORECASE,
)

# Digit/letter visual OCR confusion in industrial codes (e.g. M8x4O, SS3l6, SS3I6, 00l28)
_OCR_AMBIGUOUS_GLYPH_RE = re.compile(
    r"(?:\bM\d+\s*x\s*\d*[OlI]\d*\b|\bSS\s*3[lI]6\b|\bSS\s*3[Ol]4\b|\b0\d*[OlI]\d*\b|\b\d+[OlI]\d+\b)",
    re.IGNORECASE,
)

_THREAD_SYSTEM_AND_SIZE_RE = re.compile(
    r"\b(?:(BSPP|BSPT|BSP|NPTF|NPT)\s*(\d+-\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)\s*(?:\"|inch|inches|in)?|"
    r"(\d+-\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)\s*(?:\"|inch|inches|in)?\s*(BSPP|BSPT|BSP|NPTF|NPT)|"
    r"(G|RC|R)\s*(\d+-\d+/\d+|\d+/\d+))\b",
    re.IGNORECASE,
)

_BEARING_SEAL_RE = re.compile(
    r"(?:^|[\s\-/])(2RS1|2RSH|2RSR|2RS|DDU|LLU|2RZ|2Z|ZZ|RS1|RS|Z|OPEN|NO\s+SEAL|UNSEALED)(?=$|[\s\-/,;])",
    re.IGNORECASE,
)

_BEARING_CLEARANCE_RE = re.compile(
    r"(?:^|[\s\-/])(C2|CN|C3|C4|C5|NORMAL\s+CLEARANCE)(?=$|[\s\-/,;])",
    re.IGNORECASE,
)

_BOILERPLATE_LINE_RE = re.compile(
    r"^(?:hi|hello|dear\s+|regards|best\s+regards|thanks|thank\s+you|warm\s+regards|"
    r"sincerely|sent\s+from|disclaimer|confidential|tel:|phone:|mobile:|fax:|"
    r"email:|from:|to:|cc:|subject:|date:|please\s+quote|kindly\s+quote|"
    r"request\s+for\s+quotation|rfq\b|delivery\s+to|payment\s+terms|ship\s+to|bill\s+to|"
    r"---+|===+|___+)\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _get_rapidocr() -> Any:
    """Load RapidOCR ONNX runtime lazily once per process."""
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def _strip_span(text: str, start: int, end: int) -> str:
    return text[:start] + (" " * (end - start)) + text[end:]


def _mask_token(text: str, token: str) -> str:
    if not token:
        return text
    pattern = re.compile(re.escape(token), re.IGNORECASE)
    return pattern.sub(" " * len(token), text, count=1)


def _extract_part_code(raw_text: str, norm: str) -> tuple[str | None, bool]:
    """Extract part code while preserving leading zeros and distinguishing bearings/hyphens."""
    # 1. Explicit label match against raw_text (preserving exact case/leading zeros)
    raw_sym = normalize_unicode_symbols(raw_text)
    m = _LABELED_CODE_RE.search(raw_sym)
    if m:
        candidate = m.group(1).strip(".,;:()[]{}")
        if candidate and "?" not in candidate and "_" not in candidate:
            code_norm = normalize_code(candidate)
            is_brg = bool(_BEARING_CODE_RE.search(candidate))
            return code_norm, is_brg

    # 2. Leading-zero numeric SKU token (e.g. "00128")
    m_lz = _LEADING_ZERO_CODE_RE.search(raw_sym)
    if m_lz:
        return m_lz.group(1), False

    # 3. Hyphenated structured MPN (exclude DIN-933 / SS-316 / A4-80 / 1-1/2)
    for m_h in _HYPHEN_MPN_RE.finditer(raw_sym):
        tok = m_h.group(1).rstrip("./")
        upper = tok.upper()
        prefix = upper.split("-", 1)[0]
        if prefix in _NON_MPN_PREFIXES:
            continue
        if re.fullmatch(r"\d+-\d+", upper):
            continue
        if re.search(r"\d", upper) and re.search(r"[A-Z]", upper):
            return normalize_code(tok), bool(_BEARING_CODE_RE.search(tok))

    # 4. Bearing designation (e.g. 6205-2RS-C3, 6205ZZ, 6205)
    m_b = _BEARING_CODE_RE.search(norm)
    if m_b:
        tok = m_b.group(1)
        has_bearing_context = (
            "bearing" in norm
            or "-" in tok
            or "/" in tok
            or bool(re.search(r"(?:2RS|ZZ|2Z|RS|Z|C[2345N]|DDU|LLU)", tok, re.IGNORECASE))
        )
        if has_bearing_context:
            return normalize_code(tok), True

    return None, False


def _detect_head_style(norm: str) -> str | None:
    for kw in (
        "socket head cap",
        "socket cap",
        "allen cap",
        "cap head",
        "shcs",
        "countersunk",
        "flat head",
        "fhcs",
        "csk",
        "button head",
        "bhcs",
        "hex flange",
        "flange head",
        "pan head",
        "set screw",
        "grub",
        "carriage",
        "hex head",
        "hexagonal",
        "hex",
    ):
        if re.search(rf"\b{re.escape(kw)}\b", norm):
            return normalize_head_style(kw)
    return None


def _detect_finish(norm: str) -> str | None:
    for kw in (
        "hot dip galvanized",
        "hot-dip galvanized",
        "electro galvanized",
        "electro-galvanized",
        "zinc plated",
        "zinc-plated",
        "clear zinc",
        "yellow zinc",
        "white zinc",
        "blue zinc",
        "black oxide",
        "nickel plated",
        "chrome plated",
        "ptfe coated",
        "passivated",
        "self colour",
        "self color",
        "uncoated",
        "plain",
        "galvanized",
        "hdg",
        "zp",
        "xylan",
        "ptfe",
    ):
        if re.search(rf"\b{re.escape(kw)}\b", norm):
            return normalize_finish(kw)
    return None


def _detect_material(norm: str, grade: str | None) -> str | None:
    for kw in (
        "stainless steel",
        "chrome steel",
        "alloy steel",
        "carbon steel",
        "mild steel",
        "high tensile",
        "brass",
        "bronze",
        "copper",
        "aluminium",
        "aluminum",
        "nylon",
        "ptfe",
        "gcr15",
        "52100",
        "inox",
    ):
        if re.search(rf"\b{re.escape(kw)}\b", norm):
            return normalize_material(kw)
    if re.search(r"\bSS\b", norm, re.IGNORECASE):
        return "stainless steel"
    if re.search(r"\b(?:CS|MS)\b", norm, re.IGNORECASE):
        return "carbon steel"
    if grade in ("304", "304L", "316", "316L"):
        return "stainless steel"
    if grade in ("4.8", "5.8", "8.8", "10.9", "12.9"):
        return "carbon steel"
    if grade in ("B7",):
        return "alloy steel"
    if grade in ("B8", "B8M"):
        return "stainless steel"
    return None


def _is_likely_pitch(num_str: str, unit: str | None, text_norm: str) -> bool:
    if unit and unit.lower() in ("cm", "m"):
        return False
    val = to_decimal(num_str)
    if "." in num_str and val <= Decimal(4):
        return True
    if any(w in text_norm for w in ("nut", "fitting", "nipple", "elbow", "tee", "coupling", "bushing")):
        return val <= Decimal(4)
    return False


def parse_line_text(raw_text: str) -> ExtractedLineFields:
    """Parse industrial specifications from raw RFQ line text while preserving exact codes."""
    raw_clean = (raw_text or "").strip()
    norm = normalize_unicode_symbols(raw_clean)
    norm_lower = norm.lower()

    part_code, is_bearing_code = _extract_part_code(raw_clean, norm_lower)

    # Mask part_code from description scanning so MPN tokens don't shadow conflicting description specs
    scan_text = _mask_token(norm, part_code) if part_code else norm
    scan_lower = scan_text.lower()

    notes_list: list[str] = []
    if _ILLEGIBLE_RE.search(raw_clean):
        notes_list.append("Contains illegible or placeholder markers")

    # 1. Standard
    standard: str | None = None
    m_std = _STANDARD_RE.search(scan_text)
    if m_std:
        standard = normalize_standard(m_std.group(1))
        scan_text = _strip_span(scan_text, m_std.start(), m_std.end())
        scan_lower = scan_text.lower()

    # 2. Fitting thread system & nominal pipe size (extract BEFORE fastener dimensions)
    thread_system: str | None = None
    thread_size: str | None = None
    m_th = _THREAD_SYSTEM_AND_SIZE_RE.search(scan_text)
    if m_th:
        if m_th.group(1):
            thread_system = normalize_thread_system(m_th.group(1))
            thread_size = normalize_thread_size(m_th.group(2))
        elif m_th.group(4):
            thread_system = normalize_thread_system(m_th.group(4))
            thread_size = normalize_thread_size(m_th.group(3))
        elif m_th.group(5):
            thread_system = normalize_thread_system(m_th.group(5))
            thread_size = normalize_thread_size(m_th.group(6))
        scan_text = _strip_span(scan_text, m_th.start(), m_th.end())
        scan_lower = scan_text.lower()
    else:
        m_ts = re.search(r"\b(BSPP|BSPT|BSP|NPTF|NPT|UNC|UNF)\b", scan_text, re.IGNORECASE)
        if m_ts:
            thread_system = normalize_thread_system(m_ts.group(1))
        is_fitting_ctx = any(
            w in norm_lower
            for w in (
                "elbow",
                "tee",
                "nipple",
                "coupling",
                "bushing",
                "reducer",
                "adapter",
                "union",
                "fitting",
                "valve",
                "plug",
                "ferrule",
            )
        )
        if is_fitting_ctx and not thread_system and re.search(r"\bmetric\b", scan_lower):
            thread_system = "METRIC"
        if is_fitting_ctx and not thread_size:
            m_dn = re.search(r"\b(DN\s*\d+)\b", scan_text, re.IGNORECASE)
            if m_dn:
                thread_size = normalize_thread_size(m_dn.group(1))
            else:
                m_frac = re.search(r'(\d+-\d+/\d+|\d+/\d+)\s*(?:"|inch|inches|in)?', scan_text, re.IGNORECASE)
                if m_frac:
                    thread_size = normalize_thread_size(m_frac.group(1))

    # 3. Grade & Material
    grade: str | None = None
    m_gr = _GRADE_RE.search(scan_text)
    if m_gr:
        raw_gr = m_gr.group(1) or m_gr.group(2)
        grade = normalize_grade(raw_gr)
    material = _detect_material(norm_lower, grade)

    # 4. Fastener metric dimensions (diameter_mm, length_mm, pitch_mm, dimensions_raw)
    diameter_mm: str | None = None
    length_mm: str | None = None
    pitch_mm: str | None = None
    raw_dim_parts: list[str] = []

    m_dim = _METRIC_SPEC_RE.search(scan_text)
    if m_dim:
        raw_dim_parts.append(m_dim.group(0).strip())
        d_str, p2, p3, u_str = m_dim.group(1), m_dim.group(2), m_dim.group(3), m_dim.group(4)
        diameter_mm = fmt_qty_str(to_decimal(d_str))

        if p2 and p3:
            p2_ok = not ("?" in p2 or "_" in p2)
            p3_ok = not ("?" in p3 or "_" in p3)
            if p2_ok and p3_ok:
                d2, d3 = to_decimal(p2), to_decimal(p3)
                if d2 > Decimal(6) and d3 <= Decimal(4) and not u_str:
                    length_mm = fmt_qty_str(d2)
                    pitch_mm = fmt_qty_str(d3)
                else:
                    pitch_mm = fmt_qty_str(d2)
                    mm_len, _ = convert_length_to_mm(d3, u_str or "mm")
                    length_mm = fmt_qty_str(mm_len)
            elif p2_ok and "?" in p3:
                pitch_mm = fmt_qty_str(to_decimal(p2))
        elif p2 and "?" not in p2 and "_" not in p2:
            if _is_likely_pitch(p2, u_str, scan_lower):
                pitch_mm = fmt_qty_str(to_decimal(p2))
            else:
                mm_len, _ = convert_length_to_mm(p2, u_str or "mm")
                length_mm = fmt_qty_str(mm_len)
                if thread_system == "METRIC" and not thread_size:
                    thread_size = f"M{diameter_mm}x{length_mm}"
        scan_text = _strip_span(scan_text, m_dim.start(), m_dim.end())
        scan_lower = scan_text.lower()

    # Check explicit Diameter / Length / Pitch overrides if not yet extracted
    if diameter_mm is None and thread_system in (None, "METRIC"):
        m_d = re.search(r"\b(?:dia(?:meter)?|od|d)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(mm|cm|m|in|inch)?\b", scan_lower)
        if m_d:
            raw_dim_parts.append(m_d.group(0).strip())
            mm_d, _ = convert_length_to_mm(m_d.group(1), m_d.group(2) or "mm")
            diameter_mm = fmt_qty_str(mm_d)
            scan_text = _strip_span(scan_text, m_d.start(), m_d.end())
            scan_lower = scan_text.lower()

    if length_mm is None:
        m_l = re.search(
            r"\b(?:length|len|l)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(mm|cm|m|in|inch)?\b|"
            r"\b(\d+(?:\.\d+)?)\s*(mm|cm|m)\s*(?:long|length)\b",
            scan_lower,
        )
        if m_l:
            raw_dim_parts.append(m_l.group(0).strip())
            val = m_l.group(1) or m_l.group(3)
            unit_l = m_l.group(2) or m_l.group(4) or "mm"
            mm_l, _ = convert_length_to_mm(val, unit_l)
            length_mm = fmt_qty_str(mm_l)
            scan_text = _strip_span(scan_text, m_l.start(), m_l.end())
            scan_lower = scan_text.lower()

    if length_mm is None and diameter_mm is None and not thread_system and not is_bearing_code:
        m_pair = re.search(r"\b(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*(mm|cm|m)\b", scan_lower)
        if m_pair:
            raw_dim_parts.append(m_pair.group(0).strip())
            u_p = m_pair.group(3)
            d_val, _ = convert_length_to_mm(m_pair.group(1), u_p)
            l_val, _ = convert_length_to_mm(m_pair.group(2), u_p)
            diameter_mm = fmt_qty_str(d_val)
            length_mm = fmt_qty_str(l_val)
            scan_text = _strip_span(scan_text, m_pair.start(), m_pair.end())
            scan_lower = scan_text.lower()
        elif any(w in norm_lower for w in ("bracket", "hinge", "clamp", "plate", "strip", "bar")):
            m_single_len = re.search(r"\b(\d+(?:\.\d+)?)\s*(mm|cm|m)\b", scan_lower)
            if m_single_len:
                raw_dim_parts.append(m_single_len.group(0).strip())
                l_val, _ = convert_length_to_mm(m_single_len.group(1), m_single_len.group(2))
                length_mm = fmt_qty_str(l_val)
                scan_text = _strip_span(scan_text, m_single_len.start(), m_single_len.end())
                scan_lower = scan_text.lower()

    if pitch_mm is None:
        m_p = re.search(r"\b(?:pitch|p)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(?:mm)?\b", scan_lower)
        if m_p:
            pitch_mm = fmt_qty_str(to_decimal(m_p.group(1)))

    # Missing pitch stays missing unless explicitly provided!
    dimensions_raw = " ".join(raw_dim_parts) if raw_dim_parts else None

    # 5. Bearing seal & clearance (prefer explicit description outside part_code so conflicts trigger)
    bearing_seal: str | None = None
    bearing_clearance: str | None = None
    bearing_suffix: str | None = None

    m_seal = _BEARING_SEAL_RE.search(scan_text) or (_BEARING_SEAL_RE.search(norm) if is_bearing_code else None)
    if m_seal:
        bearing_seal = normalize_bearing_seal(m_seal.group(1))
    m_clr = _BEARING_CLEARANCE_RE.search(scan_text) or (_BEARING_CLEARANCE_RE.search(norm) if is_bearing_code else None)
    if m_clr:
        bearing_clearance = normalize_bearing_clearance(m_clr.group(1))
    if bearing_seal or bearing_clearance:
        parts = [p for p in (bearing_seal, bearing_clearance) if p]
        bearing_suffix = "-".join(parts)

    # 6. Head style & finish (skip head_style when line is a pipe fitting e.g. 'hex nipple'/'hex bushing')
    is_fitting_item = thread_system is not None or any(
        w in norm_lower
        for w in ("bushing", "nipple", "elbow", "tee", "coupling", "union", "reducer", "ferrule", "fitting")
    )
    head_style = None if is_fitting_item else _detect_head_style(scan_lower)
    finish = _detect_finish(scan_lower)

    # 7. Quantity & Unit
    qty: str | None = None
    unit: str | None = None

    # Ignore qty if explicit illegible qty marker is adjacent
    illegible_qty = bool(
        re.search(
            rf"(?:\bqty\b\s*[:=\-]?\s*(?:\?+|illegible|_{{2,}})|(?:\?+|illegible|_{{2,}})\s*(?:{_UNIT_WORDS_REGEX})\b)",
            scan_lower,
        )
    )
    if not illegible_qty:
        m_eq = _EXPLICIT_QTY_RE.search(scan_text)
        if m_eq:
            qty = fmt_qty_str(to_decimal(m_eq.group(1)))
            unit = normalize_unit(m_eq.group(2)) if m_eq.group(2) else None
        else:
            qty_scan = re.sub(
                rf"\d[\d,]*(?:\.\d+)?\s*(?:pcs?|pieces?|nos|no|ea|units?)\s*(?:/|per)\s*(?:{_UNIT_WORDS_REGEX})\b",
                " ",
                scan_text,
                flags=re.IGNORECASE,
            )
            matches = list(_NUM_UNIT_QTY_RE.finditer(qty_scan))
            if matches:
                # Prefer non-dimension count units (pcs/box/pack/etc.) over mm/m if both appear
                chosen = matches[-1]
                for cand_m in reversed(matches):
                    u_cand = normalize_unit(cand_m.group(2))
                    if u_cand not in ("mm", "cm", "m"):
                        chosen = cand_m
                        break
                qty = fmt_qty_str(to_decimal(chosen.group(1)))
                unit = normalize_unit(chosen.group(2))
            else:
                m_lx = _LEADING_NUM_X_RE.match(scan_text)
                if m_lx:
                    qty = fmt_qty_str(to_decimal(m_lx.group(1)))

    return ExtractedLineFields(
        part_code=part_code,
        description=raw_clean,
        qty=qty,
        unit=unit,
        material=material,
        grade=grade,
        standard=standard,
        dimensions_raw=dimensions_raw,
        diameter_mm=diameter_mm,
        length_mm=length_mm,
        pitch_mm=pitch_mm,
        thread_system=thread_system,
        thread_size=thread_size,
        head_style=head_style,
        finish=finish,
        bearing_suffix=bearing_suffix,
        bearing_seal=bearing_seal,
        bearing_clearance=bearing_clearance,
        notes="; ".join(notes_list) if notes_list else None,
    )


def _strip_html_and_tracking(html_text: str) -> tuple[str, int]:
    """Strip HTML tags, scripts, styles, and remote tracking URLs without making network requests."""
    url_matches = re.findall(r"https?://[^\s\"'<>]+", html_text, flags=re.IGNORECASE)
    cleaned = re.sub(r"<script\b[^>]*>.*?</script>", " ", html_text, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<style\b[^>]*>.*?</style>", " ", cleaned, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<img\b[^>]*>", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</(?:tr|p|div|li|h[1-6])>|<br\s*/?>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<(?:td|th)\b[^>]*>", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    cleaned = re.sub(r"https?://\S+", "", cleaned, flags=re.IGNORECASE)
    return cleaned, len(url_matches)


def _strip_urls_from_text(text: str) -> tuple[str, int]:
    urls = re.findall(r"https?://\S+", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"https?://\S+", "", text, flags=re.IGNORECASE)
    return cleaned, len(urls)


def _is_rfq_candidate_line(line: str) -> bool:
    s = line.strip()
    if len(s) < 3:
        return False
    if _BOILERPLATE_LINE_RE.match(s):
        return False
    # Ignore pure phone/email contact lines
    if re.fullmatch(r"[\w.+-]+@[\w-]+\.[\w.-]+", s):
        return False
    if re.fullmatch(r"[+\d\s\-().]{7,20}", s):
        return False
    # Keep numbered / bulleted lines or lines with digits, codes, specs, or industrial keywords
    if re.match(r"^(?:\d+[.)]|\*|-)\s+", s):
        return True
    if re.search(r"\d", s):
        return True
    low = s.lower()
    return any(
        kw in low
        for kw in (
            "bolt",
            "nut",
            "screw",
            "washer",
            "bearing",
            "elbow",
            "tee",
            "fitting",
            "nipple",
            "valve",
            "clamp",
            "bracket",
            "stainless",
            "brass",
            "steel",
            "illegible",
        )
    )


def _clean_item_prefix(line: str) -> str:
    return re.sub(r"^(?:\d+[.)]\s*|[-*•]\s+)", "", line.strip()).strip()


def _extract_text_lines(
    raw_text: str,
    *,
    method: ExtractionMethod,
    page: int | None = None,
    start_line_no: int = 1,
) -> tuple[list[ExtractedLineDraft], int]:
    cleaned_text, url_count = _strip_urls_from_text(raw_text)
    drafts: list[ExtractedLineDraft] = []
    line_no = start_line_no
    for row_idx, raw_line in enumerate(cleaned_text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not _is_rfq_candidate_line(stripped):
            continue
        item_text = _clean_item_prefix(stripped)
        if not item_text:
            continue
        fields = parse_line_text(item_text)
        warnings: list[str] = []
        if _ILLEGIBLE_RE.search(item_text):
            warnings.append("Line contains illegible tokens; verify before quoting.")
        drafts.append(
            ExtractedLineDraft(
                line_no=line_no,
                raw_text=item_text,
                source_location=SourceLocation(page=page, row=row_idx),
                extraction_method=method,
                ocr_confidence=None,
                requires_ocr_confirmation=False,
                extracted=fields,
                warnings=warnings,
            )
        )
        line_no += 1
    return drafts, url_count


def _build_structured_row_text(row_map: dict[str, str]) -> str:
    ordered_keys = (
        "part_code",
        "sku",
        "mpn",
        "description",
        "item",
        "name",
        "dimensions",
        "dimensions_raw",
        "grade",
        "material",
        "standard",
        "thread",
        "head_style",
        "finish",
        "qty",
        "quantity",
        "unit",
        "uom",
        "notes",
    )
    seen_vals: list[str] = []
    used_keys: set[str] = set()
    for k in ordered_keys:
        for mk, mv in row_map.items():
            if mk.lower() == k and mv:
                used_keys.add(mk)
                if k in ("sku", "mpn", "part_code"):
                    seen_vals.append(f"SKU {mv}")
                elif k in ("qty", "quantity"):
                    seen_vals.append(f"Qty {mv}")
                else:
                    seen_vals.append(mv)
    for mk, mv in row_map.items():
        if mk not in used_keys and mv:
            seen_vals.append(mv)
    return " | ".join(seen_vals)


_HEADER_COL_SYNONYMS: dict[str, str] = {
    "sku": "part_code",
    "part_code": "part_code",
    "partcode": "part_code",
    "part_no": "part_code",
    "part_number": "part_code",
    "item_code": "part_code",
    "mpn": "part_code",
    "code": "part_code",
    "description": "description",
    "desc": "description",
    "item": "description",
    "item_description": "description",
    "product": "description",
    "name": "description",
    "spec": "description",
    "specification": "description",
    "qty": "qty",
    "quantity": "qty",
    "req_qty": "qty",
    "order_qty": "qty",
    "unit": "unit",
    "uom": "unit",
    "material": "material",
    "grade": "grade",
    "standard": "standard",
    "dimensions": "dimensions_raw",
    "size": "dimensions_raw",
    "thread": "thread_raw",
    "head_style": "head_style",
    "finish": "finish",
    "notes": "notes",
    "remarks": "notes",
}


def _map_tabular_header(header_cells: list[str]) -> dict[int, str] | None:
    mapped: dict[int, str] = {}
    for idx, cell in enumerate(header_cells):
        norm_h = re.sub(r"[^a-z0-9]+", "_", cell.strip().lower()).strip("_")
        if norm_h in _HEADER_COL_SYNONYMS:
            mapped[idx] = _HEADER_COL_SYNONYMS[norm_h]
    if "description" in mapped.values() or "part_code" in mapped.values():
        return mapped
    if len(mapped) >= 2:
        return mapped
    return None


def _fields_from_mapped_row(
    cells: list[str],
    col_map: dict[int, str] | None,
) -> tuple[str, ExtractedLineFields]:
    if not col_map:
        raw_text = " ".join(c for c in cells if c).strip()
        return raw_text, parse_line_text(raw_text)

    row_dict: dict[str, str] = {}
    extra_parts: list[str] = []
    for idx, val in enumerate(cells):
        v = val.strip()
        if not v:
            continue
        if idx in col_map:
            field = col_map[idx]
            if field in row_dict:
                row_dict[field] = f"{row_dict[field]} {v}"
            else:
                row_dict[field] = v
        else:
            extra_parts.append(v)

    combined_text = _build_structured_row_text(row_dict)
    if extra_parts:
        combined_text = f"{combined_text} | {' '.join(extra_parts)}" if combined_text else " ".join(extra_parts)
    parsed = parse_line_text(combined_text)

    # Explicit structured columns take precedence when valid (preserving leading zeros!)
    if row_dict.get("part_code"):
        parsed.part_code = normalize_code(row_dict["part_code"])
    if row_dict.get("description"):
        parsed.description = row_dict["description"]
    if row_dict.get("qty"):
        try:
            parsed.qty = fmt_qty_str(to_decimal(row_dict["qty"]))
        except ValueError:
            parsed.qty = None
    if row_dict.get("unit"):
        parsed.unit = normalize_unit(row_dict["unit"])
    if row_dict.get("material"):
        parsed.material = normalize_material(row_dict["material"])
    if row_dict.get("grade"):
        parsed.grade = normalize_grade(row_dict["grade"])
    if row_dict.get("standard"):
        parsed.standard = normalize_standard(row_dict["standard"])
    if row_dict.get("head_style"):
        parsed.head_style = normalize_head_style(row_dict["head_style"])
    if row_dict.get("finish"):
        parsed.finish = normalize_finish(row_dict["finish"])
    if row_dict.get("notes"):
        parsed.notes = row_dict["notes"]
    return combined_text, parsed


def _extract_csv(content: bytes) -> tuple[list[ExtractedLineDraft], dict[str, Any]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1", errors="replace")

    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel

    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        return [], {"row_count": 0}

    col_map = _map_tabular_header(rows[0])
    start_idx = 1 if col_map is not None else 0
    drafts: list[ExtractedLineDraft] = []
    line_no = 1
    for r_idx, row in enumerate(rows[start_idx:], start=start_idx + 1):
        cells = [str(c or "").strip() for c in row]
        if not any(cells):
            continue
        raw_text, parsed = _fields_from_mapped_row(cells, col_map)
        if not raw_text:
            continue
        drafts.append(
            ExtractedLineDraft(
                line_no=line_no,
                raw_text=raw_text,
                source_location=SourceLocation(row=r_idx),
                extraction_method=ExtractionMethod.CSV,
                extracted=parsed,
            )
        )
        line_no += 1
    return drafts, {"row_count": len(rows), "has_header": col_map is not None}


def _cell_to_preserving_str(cell: Any) -> str:
    val = cell.value
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, int):
        fmt = str(getattr(cell, "number_format", "") or "")
        if re.fullmatch(r"0+", fmt):
            return str(val).zfill(len(fmt))
        return str(val)
    if isinstance(val, float):
        return fmt_qty_str(to_decimal(str(val)))
    return str(val).strip()


def _extract_xlsx(content: bytes) -> tuple[list[ExtractedLineDraft], dict[str, Any]]:
    wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    drafts: list[ExtractedLineDraft] = []
    line_no = 1
    sheets_meta: list[str] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            sheets_meta.append(sheet_name)
            rows_raw: list[tuple[int, list[str]]] = []
            for r_idx, row in enumerate(ws.iter_rows(values_only=False), start=1):
                cells = [_cell_to_preserving_str(c) for c in row]
                if any(cells):
                    rows_raw.append((r_idx, cells))
            if not rows_raw:
                continue

            header_pos = None
            col_map = None
            for idx, (_, cells) in enumerate(rows_raw[:10]):
                maybe_map = _map_tabular_header(cells)
                if maybe_map is not None:
                    header_pos = idx
                    col_map = maybe_map
                    break

            data_rows = rows_raw[header_pos + 1 :] if header_pos is not None else rows_raw
            for r_idx, cells in data_rows:
                raw_text, parsed = _fields_from_mapped_row(cells, col_map)
                if not raw_text:
                    continue
                drafts.append(
                    ExtractedLineDraft(
                        line_no=line_no,
                        raw_text=raw_text,
                        source_location=SourceLocation(sheet=sheet_name, row=r_idx),
                        extraction_method=ExtractionMethod.XLSX,
                        extracted=parsed,
                    )
                )
                line_no += 1
    finally:
        wb.close()
    return drafts, {"sheets": sheets_meta}


def _ocr_pil_image(
    img: Image.Image,
    *,
    page: int | None = None,
    start_line_no: int = 1,
) -> tuple[list[ExtractedLineDraft], dict[str, Any]]:
    import numpy as np

    transposed = ImageOps.exif_transpose(img)
    exif_rotated = transposed.size != img.size or (
        img.getexif().get(274, 1) not in (1, None)
    )
    rgb = transposed.convert("RGB")
    if min(rgb.size) < 300:
        rgb = rgb.resize((rgb.width * 2, rgb.height * 2), Image.Resampling.BICUBIC)

    ocr = _get_rapidocr()
    raw_res, _ = ocr(np.array(rgb))
    if not raw_res:
        return [], {
            "exif_transposed": exif_rotated,
            "ocr_box_count": 0,
            "avg_confidence": "0.00",
        }

    # Normalize detections: (x0, y0, x1, y1, y_mid, height, text, conf)
    boxes: list[tuple[float, float, float, float, float, float, str, Decimal]] = []
    for item in raw_res:
        poly, text, conf = item[0], str(item[1] or "").strip(), item[2]
        if not text:
            continue
        xs = [float(p[0]) for p in poly]
        ys = [float(p[1]) for p in poly]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        conf_dec = to_decimal(str(round(float(conf), 4)))
        boxes.append((x0, y0, x1, y1, (y0 + y1) / 2.0, max(1.0, y1 - y0), text, conf_dec))

    if not boxes:
        return [], {"exif_transposed": exif_rotated, "ocr_box_count": 0, "avg_confidence": "0.00"}

    # Sort top-to-bottom and cluster into logical horizontal lines
    boxes.sort(key=lambda b: (b[4], b[0]))
    heights = sorted(b[5] for b in boxes)
    median_h = heights[len(heights) // 2]
    y_tol = max(8.0, median_h * 0.65)

    lines_grouped: list[list[tuple[float, float, float, float, float, float, str, Decimal]]] = []
    for box in boxes:
        if not lines_grouped:
            lines_grouped.append([box])
            continue
        last_line = lines_grouped[-1]
        mean_y = sum(b[4] for b in last_line) / len(last_line)
        if abs(box[4] - mean_y) <= y_tol:
            last_line.append(box)
        else:
            lines_grouped.append([box])

    drafts: list[ExtractedLineDraft] = []
    line_no = start_line_no
    all_confs: list[Decimal] = []

    for row_idx, grp in enumerate(lines_grouped, start=1):
        grp.sort(key=lambda b: b[0])
        joined = " ".join(b[6] for b in grp).strip()
        if not _is_rfq_candidate_line(joined):
            continue
        item_text = _clean_item_prefix(joined)
        if not item_text:
            continue

        min_conf = min(b[7] for b in grp)
        mean_conf = sum((b[7] for b in grp), Decimal(0)) / Decimal(len(grp))
        line_conf = min(min_conf, mean_conf).quantize(Decimal("0.01"))
        all_confs.append(line_conf)

        x0 = min(b[0] for b in grp)
        y0 = min(b[1] for b in grp)
        x1 = max(b[2] for b in grp)
        y1 = max(b[3] for b in grp)

        parsed = parse_line_text(item_text)
        warnings: list[str] = []
        requires_conf = False

        if line_conf < OCR_CONFIDENCE_THRESHOLD:
            requires_conf = True
            warnings.append(
                f"OCR confidence {line_conf} is below threshold {OCR_CONFIDENCE_THRESHOLD}."
            )
        if _ILLEGIBLE_RE.search(item_text):
            requires_conf = True
            warnings.append("OCR detected illegible characters or placeholders.")
        if _OCR_AMBIGUOUS_GLYPH_RE.search(item_text):
            requires_conf = True
            warnings.append("OCR detected visually ambiguous digit/letter glyphs (0/O or 1/l/I).")
        if parsed.qty is None and line_conf < Decimal("0.88"):
            requires_conf = True
            warnings.append("Quantity could not be reliably extracted from OCR line.")

        drafts.append(
            ExtractedLineDraft(
                line_no=line_no,
                raw_text=item_text,
                source_location=SourceLocation(page=page, row=row_idx, bbox=[x0, y0, x1, y1]),
                extraction_method=ExtractionMethod.OCR,
                ocr_confidence=str(line_conf),
                requires_ocr_confirmation=requires_conf,
                extracted=parsed,
                warnings=warnings,
            )
        )
        line_no += 1

    avg_conf = (
        (sum(all_confs, Decimal(0)) / Decimal(len(all_confs))).quantize(Decimal("0.01"))
        if all_confs
        else Decimal("0.00")
    )
    return drafts, {
        "exif_transposed": exif_rotated,
        "ocr_box_count": len(boxes),
        "avg_confidence": str(avg_conf),
    }


def _needs_pdf_ocr(page_text: str, tables: list[Any]) -> bool:
    if tables and any(any(str(c or "").strip() for c in row) for tbl in tables for row in tbl):
        return False
    cid_count = len(re.findall(r"\(cid:\d+\)", page_text))
    alnum = re.findall(r"[A-Za-z0-9]", page_text)
    if len(alnum) < 12:
        return True
    return bool(cid_count > 3 and cid_count * 5 > len(alnum))


def _bbox_overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


def _extract_pdf(content: bytes) -> tuple[list[ExtractedLineDraft], dict[str, Any]]:
    try:
        reader = pypdf.PdfReader(io.BytesIO(content))
        pypdf_pages = len(reader.pages)
    except Exception as exc:
        raise QuoteAIError(400, "INVALID_PDF", f"Failed to parse PDF: {exc}") from exc

    drafts: list[ExtractedLineDraft] = []
    line_no = 1
    pages_ocr: list[int] = []
    pages_text: list[int] = []
    pdfium_doc: pdfium.PdfDocument | None = None

    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            page_count = max(len(pdf.pages), pypdf_pages)
            for page_idx, page in enumerate(pdf.pages, start=1):
                raw_page_text = page.extract_text() or ""
                found_tables = page.find_tables()
                table_bboxes: list[tuple[float, float, float, float]] = [
                    (float(t.bbox[0]), float(t.bbox[1]), float(t.bbox[2]), float(t.bbox[3]))
                    for t in found_tables
                ]
                extracted_tables = [t.extract() for t in found_tables]

                if _needs_pdf_ocr(raw_page_text, extracted_tables):
                    if pdfium_doc is None:
                        pdfium_doc = pdfium.PdfDocument(content)
                    pil_img = pdfium_doc[page_idx - 1].render(scale=2.0).to_pil()
                    ocr_drafts, _ = _ocr_pil_image(pil_img, page=page_idx, start_line_no=line_no)
                    drafts.extend(ocr_drafts)
                    line_no += len(ocr_drafts)
                    pages_ocr.append(page_idx)
                    continue

                pages_text.append(page_idx)
                # 1. Table rows first
                for t_idx, tbl in enumerate(extracted_tables):
                    if not tbl:
                        continue
                    cleaned_rows = [[str(c or "").replace("\n", " ").strip() for c in r] for r in tbl]
                    cleaned_rows = [r for r in cleaned_rows if any(r)]
                    if not cleaned_rows:
                        continue
                    col_map = _map_tabular_header(cleaned_rows[0])
                    data_rows = cleaned_rows[1:] if col_map is not None else cleaned_rows
                    t_bbox = list(table_bboxes[t_idx]) if t_idx < len(table_bboxes) else None
                    for r_offset, cells in enumerate(data_rows, start=1):
                        raw_text, parsed = _fields_from_mapped_row(cells, col_map)
                        if not raw_text or not _is_rfq_candidate_line(raw_text):
                            continue
                        drafts.append(
                            ExtractedLineDraft(
                                line_no=line_no,
                                raw_text=raw_text,
                                source_location=SourceLocation(page=page_idx, row=r_offset, bbox=t_bbox),
                                extraction_method=ExtractionMethod.PDF_TABLE,
                                extracted=parsed,
                            )
                        )
                        line_no += 1

                # 2. Non-table text words grouped by y-coordinate with real bboxes
                words = page.extract_words(keep_blank_chars=False, use_text_flow=True) or []
                non_table_words = [
                    w
                    for w in words
                    if not any(
                        _bbox_overlaps((w["x0"], w["top"], w["x1"], w["bottom"]), tb)
                        for tb in table_bboxes
                    )
                ]
                non_table_words.sort(key=lambda w: (round(float(w["top"]), 1), float(w["x0"])))
                word_lines: list[list[dict[str, Any]]] = []
                for w in non_table_words:
                    if not word_lines:
                        word_lines.append([w])
                        continue
                    prev_top = sum(float(pw["top"]) for pw in word_lines[-1]) / len(word_lines[-1])
                    if abs(float(w["top"]) - prev_top) <= 4.0:
                        word_lines[-1].append(w)
                    else:
                        word_lines.append([w])

                for w_row_idx, w_grp in enumerate(word_lines, start=1):
                    w_grp.sort(key=lambda w: float(w["x0"]))
                    text_line = " ".join(str(w["text"]) for w in w_grp).strip()
                    text_line, _ = _strip_urls_from_text(text_line)
                    if not _is_rfq_candidate_line(text_line):
                        continue
                    item_text = _clean_item_prefix(text_line)
                    if not item_text:
                        continue
                    bbox = [
                        float(min(w["x0"] for w in w_grp)),
                        float(min(w["top"] for w in w_grp)),
                        float(max(w["x1"] for w in w_grp)),
                        float(max(w["bottom"] for w in w_grp)),
                    ]
                    drafts.append(
                        ExtractedLineDraft(
                            line_no=line_no,
                            raw_text=item_text,
                            source_location=SourceLocation(page=page_idx, row=w_row_idx, bbox=bbox),
                            extraction_method=ExtractionMethod.PDF_TEXT,
                            extracted=parse_line_text(item_text),
                        )
                    )
                    line_no += 1
    finally:
        if pdfium_doc is not None:
            pdfium_doc.close()

    return drafts, {
        "page_count": page_count,
        "pages_text": pages_text,
        "pages_ocr": pages_ocr,
        "extraction_strategy": "hybrid_ocr_fallback" if pages_ocr else "text_first",
    }


def _extract_eml(content: bytes) -> tuple[list[ExtractedLineDraft], dict[str, Any]]:
    msg = email.parser.BytesParser(policy=policy.default).parsebytes(content)
    subject = str(msg.get("Subject", "") or "")
    sender = str(msg.get("From", "") or "")
    date_hdr = str(msg.get("Date", "") or "")

    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachment_drafts: list[ExtractedLineDraft] = []
    attachments_processed: list[str] = []
    stripped_urls = 0

    def _walk(part: MIMEPart) -> None:
        nonlocal stripped_urls
        if part.is_multipart():
            for child in part.iter_parts():
                _walk(child)
            return

        disp = str(part.get_content_disposition() or "").lower()
        fname = part.get_filename()
        ctype = str(part.get_content_type() or "").lower()

        if disp == "attachment" or fname:
            att_name = fname or "attachment"
            ext = Path(att_name).suffix.lower()
            payload = part.get_payload(decode=True)
            if isinstance(payload, (bytes, bytearray)) and payload:
                kind_map = {
                    ".csv": SourceKind.CSV,
                    ".xlsx": SourceKind.XLSX,
                    ".pdf": SourceKind.PDF,
                    ".png": SourceKind.IMAGE,
                    ".jpg": SourceKind.IMAGE,
                    ".jpeg": SourceKind.IMAGE,
                    ".txt": SourceKind.TEXT,
                }
                if ext in kind_map:
                    sub_drafts, _ = extract_document(
                        bytes(payload), att_name, kind_map[ext], content_type=ctype
                    )
                    attachment_drafts.extend(sub_drafts)
                    attachments_processed.append(att_name)
            return

        payload_raw = part.get_payload(decode=True)
        if isinstance(payload_raw, (bytes, bytearray)):
            charset = part.get_content_charset() or "utf-8"
            decoded = bytes(payload_raw).decode(charset, errors="replace")
        else:
            decoded = str(part.get_payload() or "")

        if ctype == "text/plain":
            plain_parts.append(decoded)
        elif ctype == "text/html":
            cleaned_html, url_cnt = _strip_html_and_tracking(decoded)
            stripped_urls += url_cnt
            html_parts.append(cleaned_html)

    _walk(msg)

    body_text = "\n".join(plain_parts) if plain_parts else "\n".join(html_parts)
    if html_parts and plain_parts:
        # Also count tracking pixels in unused HTML part for security telemetry
        _, html_urls = _strip_html_and_tracking("\n".join(html_parts))
        stripped_urls += html_urls

    drafts, text_urls = _extract_text_lines(body_text, method=ExtractionMethod.EMAIL, start_line_no=1)
    stripped_urls += text_urls

    next_no = len(drafts) + 1
    for att_draft in attachment_drafts:
        att_draft.line_no = next_no
        drafts.append(att_draft)
        next_no += 1

    return drafts, {
        "subject": subject,
        "from": sender,
        "date": date_hdr,
        "stripped_urls_count": stripped_urls,
        "attachments_processed": attachments_processed,
    }


def extract_document(
    content: bytes,
    filename: str,
    source_kind: SourceKind,
    content_type: str | None = None,
) -> tuple[list[ExtractedLineDraft], dict[str, Any]]:
    """Extract structured line drafts and metadata from an RFQ document without DB mutation."""
    if not content:
        raise QuoteAIError(400, "EMPTY_DOCUMENT", f"Document '{filename}' is empty.")

    if source_kind == SourceKind.TEXT:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("latin-1", errors="replace")
        drafts, url_count = _extract_text_lines(text, method=ExtractionMethod.EMAIL)
        return drafts, {"filename": filename, "stripped_urls_count": url_count}

    if source_kind == SourceKind.EML:
        drafts, meta = _extract_eml(content)
        meta["filename"] = filename
        return drafts, meta

    if source_kind == SourceKind.CSV:
        drafts, meta = _extract_csv(content)
        meta["filename"] = filename
        return drafts, meta

    if source_kind == SourceKind.XLSX:
        drafts, meta = _extract_xlsx(content)
        meta["filename"] = filename
        return drafts, meta

    if source_kind == SourceKind.PDF:
        drafts, meta = _extract_pdf(content)
        meta["filename"] = filename
        return drafts, meta

    if source_kind == SourceKind.IMAGE:
        try:
            with Image.open(io.BytesIO(content)) as img:
                drafts, meta = _ocr_pil_image(img, page=1)
        except Exception as exc:
            raise QuoteAIError(400, "INVALID_IMAGE", f"Failed to decode image '{filename}': {exc}") from exc
        meta["filename"] = filename
        meta["page_count"] = 1
        return drafts, meta

    raise QuoteAIError(400, "UNSUPPORTED_SOURCE_KIND", f"Unsupported source kind: {source_kind}")
