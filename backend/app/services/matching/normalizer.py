"""Deterministic industrial spec normalization, Decimal unit conversion, and alias canonicalization."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from backend.app.core.decimals import fmt_qty_str, to_decimal

LENGTH_TO_MM_FACTORS: dict[str, Decimal] = {
    "mm": Decimal(1),
    "cm": Decimal(10),
    "m": Decimal(1000),
    "in": Decimal("25.4"),
    "inch": Decimal("25.4"),
    "inches": Decimal("25.4"),
    '"': Decimal("25.4"),
}

UNIT_ALIASES: dict[str, str] = {
    "pc": "pcs",
    "pcs": "pcs",
    "piece": "pcs",
    "pieces": "pcs",
    "no": "pcs",
    "nos": "pcs",
    "nr": "pcs",
    "ea": "pcs",
    "each": "pcs",
    "unit": "pcs",
    "units": "pcs",
    "u": "pcs",
    "box": "box",
    "boxes": "box",
    "bx": "box",
    "pack": "pack",
    "packs": "pack",
    "pkt": "pack",
    "pkts": "pack",
    "packet": "pack",
    "packets": "pack",
    "pkg": "pack",
    "carton": "carton",
    "cartons": "carton",
    "ctn": "carton",
    "ctns": "carton",
    "set": "set",
    "sets": "set",
    "pair": "pair",
    "pairs": "pair",
    "pr": "pair",
    "roll": "roll",
    "rolls": "roll",
    "bag": "bag",
    "bags": "bag",
    "kg": "kg",
    "kgs": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "g": "g",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "m": "m",
    "mtr": "m",
    "mtrs": "m",
    "meter": "m",
    "meters": "m",
    "metre": "m",
    "metres": "m",
    "cm": "cm",
    "cms": "cm",
    "centimeter": "cm",
    "centimeters": "cm",
    "mm": "mm",
    "millimeter": "mm",
    "millimeters": "mm",
    "in": "in",
    "inch": "in",
    "inches": "in",
}

_UNICODE_FRACTIONS = {
    "\u00bd": "1/2",
    "\u00bc": "1/4",
    "\u00be": "3/4",
    "\u215b": "1/8",
    "\u215c": "3/8",
    "\u215d": "5/8",
    "\u215e": "7/8",
}

_GRADE_MAP: dict[str, str] = {
    "304": "304",
    "SS304": "304",
    "SS-304": "304",
    "AISI304": "304",
    "AISI-304": "304",
    "A2": "304",
    "A2-50": "304",
    "A2-70": "304",
    "A2-80": "304",
    "304L": "304L",
    "SS304L": "304L",
    "316": "316",
    "SS316": "316",
    "SS-316": "316",
    "AISI316": "316",
    "AISI-316": "316",
    "A4": "316",
    "A4-50": "316",
    "A4-70": "316",
    "A4-80": "316",
    "316L": "316L",
    "SS316L": "316L",
    "SS-316L": "316L",
    "AISI316L": "316L",
    "4.8": "4.8",
    "5.8": "5.8",
    "8.8": "8.8",
    "10.9": "10.9",
    "12.9": "12.9",
    "B7": "B7",
    "A193-B7": "B7",
    "B8": "B8",
    "B8M": "B8M",
    "2H": "2H",
    "GR8": "8.8",
    "GRADE8.8": "8.8",
    "GRADE10.9": "10.9",
    "GRADE12.9": "12.9",
}

_HEAD_STYLE_MAP: dict[str, str] = {
    "hex": "hex",
    "hexagonal": "hex",
    "hex head": "hex",
    "hex_head": "hex",
    "hex-head": "hex",
    "socket": "socket_cap",
    "socket cap": "socket_cap",
    "socket_cap": "socket_cap",
    "socket head": "socket_cap",
    "socket head cap": "socket_cap",
    "shcs": "socket_cap",
    "allen": "socket_cap",
    "allen cap": "socket_cap",
    "cap head": "socket_cap",
    "countersunk": "countersunk",
    "csk": "countersunk",
    "flat head": "countersunk",
    "flat_head": "countersunk",
    "fhcs": "countersunk",
    "button": "button",
    "button head": "button",
    "button_head": "button",
    "bhcs": "button",
    "pan": "pan",
    "pan head": "pan",
    "pan_head": "pan",
    "flange": "flange",
    "hex flange": "flange",
    "flange head": "flange",
    "carriage": "carriage",
    "cup square": "carriage",
    "grub": "set_screw",
    "set screw": "set_screw",
    "set_screw": "set_screw",
}

_FINISH_MAP: dict[str, str] = {
    "plain": "plain",
    "self colour": "plain",
    "self color": "plain",
    "uncoated": "plain",
    "natural": "plain",
    "mill": "plain",
    "bright": "plain",
    "zp": "zinc_plated",
    "zinc": "zinc_plated",
    "zinc plated": "zinc_plated",
    "zinc_plated": "zinc_plated",
    "zinc-plated": "zinc_plated",
    "electro galvanized": "zinc_plated",
    "electro-galvanized": "zinc_plated",
    "clear zinc": "zinc_plated",
    "yellow zinc": "zinc_plated",
    "white zinc": "zinc_plated",
    "blue zinc": "zinc_plated",
    "hdg": "hot_dip_galvanized",
    "hot dip galvanized": "hot_dip_galvanized",
    "hot_dip_galvanized": "hot_dip_galvanized",
    "hot-dip galvanized": "hot_dip_galvanized",
    "galvanized": "hot_dip_galvanized",
    "black": "black_oxide",
    "black oxide": "black_oxide",
    "black_oxide": "black_oxide",
    "blackened": "black_oxide",
    "phosphate": "black_oxide",
    "passivated": "passivated",
    "nickel": "nickel_plated",
    "nickel plated": "nickel_plated",
    "nickel_plated": "nickel_plated",
    "chrome": "chrome_plated",
    "chrome plated": "chrome_plated",
    "chrome_plated": "chrome_plated",
    "ptfe": "ptfe_coated",
    "ptfe coated": "ptfe_coated",
    "ptfe_coated": "ptfe_coated",
    "xylan": "ptfe_coated",
}

_EQUIVALENT_STANDARD_GROUPS: list[frozenset[str]] = [
    frozenset({"DIN 933", "ISO 4017"}),
    frozenset({"DIN 931", "ISO 4014"}),
    frozenset({"DIN 912", "ISO 4762"}),
    frozenset({"DIN 934", "ISO 4032"}),
    frozenset({"DIN 125", "ISO 7089"}),
    frozenset({"DIN 127"}),
    frozenset({"DIN 7991", "ISO 10642"}),
    frozenset({"DIN 985", "ISO 10511"}),
    frozenset({"DIN 6921", "ISO 4162"}),
    frozenset({"DIN 7985", "ISO 7045"}),
    frozenset({"DIN 965", "ISO 7046"}),
    frozenset({"DIN 975", "DIN 976"}),
]

COARSE_THREAD_STANDARDS: frozenset[str] = frozenset(
    {
        "DIN 933",
        "ISO 4017",
        "DIN 931",
        "ISO 4014",
        "DIN 912",
        "ISO 4762",
        "DIN 934",
        "ISO 4032",
        "DIN 7991",
        "ISO 10642",
        "DIN 985",
        "ISO 10511",
        "DIN 6921",
        "ISO 4162",
        "IS 1364",
    }
)

METRIC_COARSE_PITCH_MM: dict[str, Decimal] = {
    "3": Decimal("0.5"),
    "4": Decimal("0.7"),
    "5": Decimal("0.8"),
    "6": Decimal(1),
    "8": Decimal("1.25"),
    "10": Decimal("1.5"),
    "12": Decimal("1.75"),
    "14": Decimal(2),
    "16": Decimal(2),
    "18": Decimal("2.5"),
    "20": Decimal("2.5"),
    "22": Decimal("2.5"),
    "24": Decimal(3),
    "27": Decimal(3),
    "30": Decimal("3.5"),
}

_SEAL_MAP: dict[str, str] = {
    "2RS": "2RS",
    "2RS1": "2RS",
    "2RS2": "2RS",
    "2RSH": "2RS",
    "2RSR": "2RS",
    "DDU": "2RS",
    "LLU": "2RS",
    "2RZ": "2RS",
    "2NSE": "2RS",
    "RS": "RS",
    "RS1": "RS",
    "RSH": "RS",
    "RSR": "RS",
    "ZZ": "ZZ",
    "2Z": "ZZ",
    "Z": "Z",
    "OPEN": "OPEN",
    "NO SEAL": "OPEN",
    "UNSEALED": "OPEN",
}

_DECIMAL_PIPE_TO_FRACTION = {
    "0.125": '1/8"',
    "0.25": '1/4"',
    "0.375": '3/8"',
    "0.5": '1/2"',
    "0.75": '3/4"',
    "1": '1"',
    "1.25": '1-1/4"',
    "1.5": '1-1/2"',
    "2": '2"',
    "2.5": '2-1/2"',
    "3": '3"',
    "4": '4"',
}

# Physical dimension families used to detect incompatible unit conversion entries
_COUNT_UNITS = frozenset({"pcs", "box", "pack", "carton", "set", "pair", "roll", "bag"})
_LENGTH_UNITS = frozenset({"mm", "cm", "m", "in"})
_MASS_UNITS = frozenset({"g", "kg"})


def normalize_unicode_symbols(text: str) -> str:
    """Normalize multiplication signs, dashes, quotes, and Unicode fractions without stripping zeros."""
    if not text:
        return ""
    out = text
    for k, v in _UNICODE_FRACTIONS.items():
        out = out.replace(k, v)
    out = re.sub(r"[\u00d7\u2715\u2716\u2217]", "x", out)
    out = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]", "-", out)
    out = out.replace("\u2033", '"').replace("\u201d", '"').replace("\u201c", '"')
    out = out.replace("\u2032", "'").replace("\u2019", "'").replace("\u2018", "'")
    out = re.sub(r"[\u00d8\u00f8\u2300]", " dia ", out)
    return out


def normalize_code(code: str | None) -> str | None:
    """Normalize SKU/MPN preserving leading zeros, decimals, slashes, and hyphens."""
    if code is None:
        return None
    cleaned = normalize_unicode_symbols(str(code)).strip()
    if not cleaned:
        return None
    cleaned = re.sub(r"\s*([-/.])\s*", r"\1", cleaned)
    cleaned = re.sub(r"\s+", "-", cleaned)
    return cleaned.upper()


def normalize_text(text: str | None) -> str:
    """Normalize free text for lexical/TF-IDF matching while keeping leading zeros and decimals."""
    if not text:
        return ""
    s = normalize_unicode_symbols(text).lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_unit(unit: str | None) -> str | None:
    """Map unit synonyms to canonical unit identifier."""
    if unit is None:
        return None
    cleaned = normalize_unicode_symbols(str(unit)).strip().lower().rstrip(".")
    if not cleaned:
        return None
    if cleaned in UNIT_ALIASES:
        return UNIT_ALIASES[cleaned]
    return cleaned


def unit_dimension_group(unit: str | None) -> str | None:
    u = normalize_unit(unit)
    if u is None:
        return None
    if u in _COUNT_UNITS:
        return "count"
    if u in _LENGTH_UNITS:
        return "length"
    if u in _MASS_UNITS:
        return "mass"
    return None


def validate_unit_conversions_compat(
    selling_unit: str,
    unit_conversions: dict[str, Any],
) -> list[str]:
    """Return error messages for incompatible or invalid unit conversion definitions."""
    errors: list[str] = []
    sell_norm = normalize_unit(selling_unit) or selling_unit.strip().lower()
    sell_dim = unit_dimension_group(sell_norm)

    for raw_unit, raw_factor in unit_conversions.items():
        u_norm = normalize_unit(str(raw_unit))
        if not u_norm:
            errors.append("Empty unit name in unit_conversions.")
            continue
        try:
            factor = to_decimal(raw_factor, field_name=f"unit_conversions[{raw_unit}]")
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if factor <= 0:
            errors.append(f"Unit conversion factor for '{raw_unit}' must be > 0.")
            continue

        if u_norm == sell_norm and factor != Decimal(1):
            errors.append(
                f"Incompatible self-conversion: '{raw_unit}' matches selling_unit '{selling_unit}' "
                f"but factor is {fmt_qty_str(factor)} instead of 1."
            )
            continue

        u_dim = unit_dimension_group(u_norm)
        if sell_dim and u_dim and sell_dim != u_dim:
            errors.append(
                f"Incompatible unit dimensions: cannot statically convert {u_dim} unit "
                f"'{raw_unit}' to {sell_dim} selling_unit '{selling_unit}'."
            )
            continue

        # Check exact metric length scale consistency when both are length units
        if sell_dim == "length" and u_dim == "length":
            sell_mm = LENGTH_TO_MM_FACTORS.get(sell_norm)
            u_mm = LENGTH_TO_MM_FACTORS.get(u_norm)
            if sell_mm and u_mm:
                expected = u_mm / sell_mm
                if factor != expected:
                    errors.append(
                        f"Incompatible length conversion for '{raw_unit}' -> '{selling_unit}': "
                        f"got {fmt_qty_str(factor)}, expected {fmt_qty_str(expected)}."
                    )
    return errors


def normalize_grade(grade: str | None) -> str | None:
    """Canonicalize steel/material grade while preserving 304 vs 316 vs 316L vs 8.8 vs 10.9."""
    if grade is None:
        return None
    s = normalize_unicode_symbols(str(grade)).strip().upper()
    if not s:
        return None
    compact = re.sub(r"\s+", "", s)
    if compact in _GRADE_MAP:
        return _GRADE_MAP[compact]
    # Try stripping SS/AISI prefix
    stripped = re.sub(r"^(?:SS|AISI|GRADE|GR)[-_\s]*", "", compact)
    if stripped in _GRADE_MAP:
        return _GRADE_MAP[stripped]
    return re.sub(r"\s+", " ", s)


def extract_property_class(grade: str | None) -> str | None:
    """Extract stainless property class (e.g. '70' or '80' from 'A4-80') if explicitly present."""
    if not grade:
        return None
    m = re.search(r"\bA[24]-?(50|70|80)\b", grade.upper())
    return m.group(1) if m else None


def normalize_material(material: str | None) -> str | None:
    if material is None:
        return None
    s = normalize_text(material)
    if not s:
        return None
    if any(tok in s for tok in ("stainless", "inox", "304", "316", "a2", "a4")) or s == "ss":
        return "stainless steel"
    if any(tok in s for tok in ("chrome steel", "52100", "gcr15", "bearing steel")):
        return "chrome steel"
    if any(tok in s for tok in ("alloy steel", "b7", "b8", "4140", "scm435")):
        return "alloy steel"
    if any(tok in s for tok in ("carbon steel", "mild steel", "high tensile")) or s in (
        "cs",
        "ms",
        "ht",
        "steel",
    ):
        return "carbon steel"
    if "brass" in s:
        return "brass"
    if "bronze" in s:
        return "bronze"
    if "copper" in s:
        return "copper"
    if "aluminium" in s or "aluminum" in s:
        return "aluminium"
    if "nylon" in s or "polyamide" in s:
        return "nylon"
    if "ptfe" in s or "teflon" in s:
        return "ptfe"
    return s


def normalize_head_style(value: str | None) -> str | None:
    if value is None:
        return None
    s = normalize_text(value)
    if not s:
        return None
    return _HEAD_STYLE_MAP.get(s, s)


def normalize_finish(value: str | None) -> str | None:
    if value is None:
        return None
    s = normalize_text(value)
    if not s:
        return None
    return _FINISH_MAP.get(s, s)


def normalize_standard(value: str | None) -> str | None:
    if value is None:
        return None
    s = normalize_unicode_symbols(str(value)).strip().upper()
    if not s:
        return None
    s = re.sub(r"^(DIN|ISO|IS|ASTM|ASME|ANSI|BS)\s*[-:]?\s*(\d+)", r"\1 \2", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def standards_compatible(std_a: str | None, std_b: str | None) -> bool:
    """Return True if two normalized standards are identical or known metric equivalents."""
    a = normalize_standard(std_a)
    b = normalize_standard(std_b)
    if a is None or b is None:
        return True
    if a == b:
        return True
    for group in _EQUIVALENT_STANDARD_GROUPS:
        if a in group and b in group:
            return True
    return False


def normalize_thread_system(value: str | None) -> str | None:
    if value is None:
        return None
    s = normalize_unicode_symbols(str(value)).strip().upper()
    if not s:
        return None
    if s in ("BSPP", "G") or s.startswith("BSPP"):
        return "BSPP"
    if s in ("BSPT", "R", "RC", "RP") or s.startswith("BSPT"):
        return "BSPT"
    if "BSP" in s:
        return "BSP"
    if "NPTF" in s:
        return "NPTF"
    if "NPT" in s:
        return "NPT"
    if "METRIC" in s or s == "M":
        return "METRIC"
    if "UNC" in s:
        return "UNC"
    if "UNF" in s:
        return "UNF"
    return s


def thread_systems_compatible(sys_a: str | None, sys_b: str | None) -> tuple[bool, bool]:
    """Return (compatible, exact_match) for two thread systems without silent cross-system substitution."""
    a = normalize_thread_system(sys_a)
    b = normalize_thread_system(sys_b)
    if a is None or b is None:
        return True, False
    if a == b:
        return True, True
    # Generic BSP can match BSPP/BSPT only as non-exact (requires confirmation if ambiguous),
    # whereas BSPP vs BSPT or BSP vs NPT or BSP vs METRIC are strictly incompatible!
    if {a, b} in ({"BSP", "BSPP"}, {"BSP", "BSPT"}):
        return True, False
    if {a, b} == {"NPT", "NPTF"}:
        return True, False
    return False, False


def normalize_thread_size(value: str | None) -> str | None:
    """Canonicalize nominal thread/pipe size WITHOUT converting nominal pipe sizes to mm."""
    if value is None:
        return None
    s = normalize_unicode_symbols(str(value)).strip()
    if not s:
        return None
    # Strip thread system prefixes like G1/2, R1/2, BSP 1/2"
    s_clean = re.sub(r"^(?:BSPP|BSPT|BSP|NPTF|NPT|G|R|RC)\s*", "", s, flags=re.IGNORECASE).strip()
    s_clean = re.sub(r"\s*(?:BSPP|BSPT|BSP|NPTF|NPT)$", "", s_clean, flags=re.IGNORECASE).strip()
    s_clean = re.sub(r"\s*(?:inch|inches|in)\b", '"', s_clean, flags=re.IGNORECASE).strip()
    s_clean = re.sub(r"\s+", "", s_clean)
    dn_m = re.fullmatch(r"DN\s*(\d+)", s_clean, flags=re.IGNORECASE)
    if dn_m:
        return f"DN{dn_m.group(1)}"
    # Metric thread e.g. M20x1.5 or M16
    m_metric = re.fullmatch(r"M(\d+(?:\.\d+)?)(?:X(\d+(?:\.\d+)?))?", s_clean, flags=re.IGNORECASE)
    if m_metric:
        d = fmt_qty_str(to_decimal(m_metric.group(1)))
        if m_metric.group(2):
            p = fmt_qty_str(to_decimal(m_metric.group(2)))
            return f"M{d}x{p}"
        return f"M{d}"
    # Fractional pipe size e.g. 1/2, 1/2", 1-1/2"
    stripped_q = s_clean.rstrip('"')
    if stripped_q in _DECIMAL_PIPE_TO_FRACTION:
        return _DECIMAL_PIPE_TO_FRACTION[stripped_q]
    if re.fullmatch(r"(?:\d+-)?\d+/\d+|\d+", stripped_q):
        return f'{stripped_q}"'
    return s_clean.upper()


def normalize_bearing_seal(value: str | None) -> str | None:
    if value is None:
        return None
    s = normalize_unicode_symbols(str(value)).strip().upper()
    if not s:
        return None
    return _SEAL_MAP.get(s, s)


def normalize_bearing_clearance(value: str | None) -> str | None:
    if value is None:
        return None
    s = normalize_unicode_symbols(str(value)).strip().upper()
    if not s:
        return None
    if s in ("NORMAL", "NORMAL CLEARANCE", "STANDARD", "STD"):
        return "CN"
    return s


def convert_length_to_mm(value: Decimal | str | int, unit: str) -> tuple[Decimal, str]:
    """Convert an exact linear dimension value to millimetres using exact Decimal arithmetic."""
    val_dec = to_decimal(value, field_name="length")
    u_norm = normalize_unit(unit) or unit.strip().lower()
    factor = LENGTH_TO_MM_FACTORS.get(u_norm)
    if factor is None:
        raise ValueError(f"Unsupported length unit for mm conversion: {unit!r}")
    mm_val = (val_dec * factor).normalize()
    if mm_val == 0:
        mm_val = Decimal(0)
    note = (
        f"Exact {u_norm} value"
        if u_norm == "mm"
        else f"Converted {fmt_qty_str(val_dec)} {u_norm} x {fmt_qty_str(factor)} = {fmt_qty_str(mm_val)} mm"
    )
    return mm_val, note


def convert_requested_unit_to_pieces(
    qty: Decimal | str | int | None,
    requested_unit: str | None,
    product: dict[str, Any],
) -> tuple[Decimal | None, str, str | None]:
    """Convert requested qty/unit to selling_unit ONLY via explicit product.unit_conversions."""
    selling_unit = normalize_unit(str(product.get("selling_unit", "pcs"))) or "pcs"
    req_unit = normalize_unit(requested_unit)

    if qty is None:
        return None, "missing_qty", None
    qty_dec = to_decimal(qty, field_name="qty")

    if req_unit is None or req_unit == selling_unit:
        return qty_dec, "exact", f"{fmt_qty_str(qty_dec)} {selling_unit}"

    raw_convs = product.get("unit_conversions") or {}
    norm_convs: dict[str, Decimal] = {}
    for k, v in raw_convs.items():
        k_norm = normalize_unit(str(k))
        if k_norm:
            try:
                norm_convs[k_norm] = to_decimal(v, field_name=f"unit_conversions[{k}]")
            except ValueError:
                continue

    if req_unit in norm_convs:
        factor = norm_convs[req_unit]
        if factor <= 0:
            return None, "invalid_unit_conversion", f"Invalid non-positive factor for '{req_unit}'"
        converted = qty_dec * factor
        return (
            converted,
            "converted",
            f"Converted {fmt_qty_str(qty_dec)} {req_unit} x {fmt_qty_str(factor)} = {fmt_qty_str(converted)} {selling_unit}",
        )

    # Also allow exact standard metric-to-metric conversion ONLY when selling_unit itself is a length unit
    req_dim = unit_dimension_group(req_unit)
    sell_dim = unit_dimension_group(selling_unit)
    if req_dim == "length" and sell_dim == "length":
        req_mm = LENGTH_TO_MM_FACTORS.get(req_unit)
        sell_mm = LENGTH_TO_MM_FACTORS.get(selling_unit)
        if req_mm and sell_mm:
            converted = (qty_dec * req_mm) / sell_mm
            return (
                converted,
                "converted",
                f"Converted {fmt_qty_str(qty_dec)} {req_unit} = {fmt_qty_str(converted)} {selling_unit}",
            )

    return (
        None,
        "missing_unit_conversion",
        f"SKU {product.get('sku')} lacks explicit unit_conversions['{req_unit}'] (selling_unit={selling_unit})",
    )


def decimals_equal(a: str | Decimal | None, b: str | Decimal | None) -> bool:
    """Compare two numeric strings/Decimals by exact value, ignoring trailing zero differences."""
    if a is None or b is None:
        return False
    try:
        return to_decimal(a) == to_decimal(b)
    except ValueError:
        return False
