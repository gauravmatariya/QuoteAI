"""Mandatory attribute constraint gates evaluated BEFORE candidate scoring."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from backend.app.core.decimals import fmt_qty_str, to_decimal
from backend.app.models.schemas import AttributeComparison, AttributeStatus, ExtractedLineFields
from backend.app.services.matching.normalizer import (
    COARSE_THREAD_STANDARDS,
    METRIC_COARSE_PITCH_MM,
    convert_length_to_mm,
    convert_requested_unit_to_pieces,
    decimals_equal,
    extract_property_class,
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
    standards_compatible,
    thread_systems_compatible,
)

_BEARING_SERIES_RE = re.compile(
    r"\b((?:6[02389]\d{2}|7[23]\d{2}|3[023]\d{2}|22\d{2}|NU\d{3,4}|NJ\d{3,4}))\b",
    re.IGNORECASE,
)

_ITEM_KIND_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("nut", re.compile(r"\b(?:hex\s+nut|nyloc\s+nut|lock\s+nut|flange\s+nut|nut|nuts)\b", re.IGNORECASE)),
    ("washer", re.compile(r"\b(?:flat\s+washer|spring\s+washer|lock\s+washer|washer|washers)\b", re.IGNORECASE)),
    ("stud", re.compile(r"\b(?:stud\s+bolt|studding|threaded\s+rod|stud|studs)\b", re.IGNORECASE)),
    ("anchor", re.compile(r"\b(?:wedge\s+anchor|sleeve\s+anchor|anchor\s+bolt|anchors?)\b", re.IGNORECASE)),
    ("rivet", re.compile(r"\b(?:blind\s+rivet|pop\s+rivet|rivets?)\b", re.IGNORECASE)),
    ("bolt_screw", re.compile(r"\b(?:bolts?|screws?|shcs|bhcs|fhcs|hhcs|cap\s+screw)\b", re.IGNORECASE)),
    ("bearing", re.compile(r"\b(?:ball\s+bearing|roller\s+bearing|bearings?)\b", re.IGNORECASE)),
    ("elbow", re.compile(r"\b(?:elbows?|90\s*deg\s*elbow|45\s*deg\s*elbow)\b", re.IGNORECASE)),
    ("tee", re.compile(r"\b(?:equal\s+tee|reducing\s+tee|tees?)\b", re.IGNORECASE)),
    ("nipple", re.compile(r"\b(?:hex\s+nipple|barrel\s+nipple|nipples?)\b", re.IGNORECASE)),
    ("coupling", re.compile(r"\b(?:couplings?|socket\s+coupling)\b", re.IGNORECASE)),
    ("bushing", re.compile(r"\b(?:hex\s+bushing|reducing\s+bushing|bushings?)\b", re.IGNORECASE)),
    ("reducer", re.compile(r"\b(?:reducers?)\b", re.IGNORECASE)),
    ("union", re.compile(r"\b(?:unions?|pipe\s+union)\b", re.IGNORECASE)),
    ("plug", re.compile(r"\b(?:hex\s+plug|pipe\s+plug|plugs?)\b", re.IGNORECASE)),
    ("clamp", re.compile(r"\b(?:pipe\s+clamp|hose\s+clamp|u-bolt|clamps?)\b", re.IGNORECASE)),
    ("bracket", re.compile(r"\b(?:mounting\s+bracket|l-bracket|brackets?)\b", re.IGNORECASE)),
    ("hinge", re.compile(r"\b(?:hinges?)\b", re.IGNORECASE)),
    ("valve", re.compile(r"\b(?:ball\s+valve|gate\s+valve|check\s+valve|valves?)\b", re.IGNORECASE)),
    ("pump", re.compile(r"\b(?:pumps?)\b", re.IGNORECASE)),
    ("cylinder", re.compile(r"\b(?:pneumatic\s+cylinder|hydraulic\s+cylinder|cylinders?)\b", re.IGNORECASE)),
    ("belt", re.compile(r"\b(?:v-belt|timing\s+belt|belts?)\b", re.IGNORECASE)),
    ("electrode", re.compile(r"\b(?:welding\s+electrode|electrodes?)\b", re.IGNORECASE)),
    ("gasket", re.compile(r"\b(?:gaskets?)\b", re.IGNORECASE)),
    ("fuse", re.compile(r"\b(?:cartridge\s+fuse|fuses?)\b", re.IGNORECASE)),
    ("mount", re.compile(r"\b(?:anti-vibration\s+mount|vibration\s+mount|mounts?)\b", re.IGNORECASE)),
    ("hose", re.compile(r"\b(?:hydraulic\s+hose|hoses?)\b", re.IGNORECASE)),
    ("pipe", re.compile(r"\b(?:seamless\s+pipe|pipes?)\b", re.IGNORECASE)),
    ("gear", re.compile(r"\b(?:worm\s+gear|spur\s+gear|gears?)\b", re.IGNORECASE)),
    ("oring", re.compile(r"\b(?:o-rings?|orings?)\b", re.IGNORECASE)),
    ("transmitter", re.compile(r"\b(?:pressure\s+transmitter|transmitters?)\b", re.IGNORECASE)),
    ("thermocouple", re.compile(r"\b(?:thermocouples?)\b", re.IGNORECASE)),
    ("chain", re.compile(r"\b(?:roller\s+chain|chains?)\b", re.IGNORECASE)),
    ("seal", re.compile(r"\b(?:shaft\s+seal|mechanical\s+seal)\b", re.IGNORECASE)),
    ("extrusion", re.compile(r"\b(?:extrusion|t-slot)\b", re.IGNORECASE)),
    ("tie", re.compile(r"\b(?:cable\s+ties?)\b", re.IGNORECASE)),
    ("lug", re.compile(r"\b(?:cable\s+lugs?|lugs?)\b", re.IGNORECASE)),
    ("actuator", re.compile(r"\b(?:actuators?|solenoid)\b", re.IGNORECASE)),
]


def extract_item_kind(text: str | None) -> str | None:
    if not text:
        return None
    norm = normalize_unicode_symbols(text)
    for kind, pat in _ITEM_KIND_PATTERNS:
        if pat.search(norm):
            return kind
    return None


@dataclass
class NormalizedProductSpecs:
    family: str
    sku_norm: str | None
    mpn_norm: str | None
    brand_norm: str | None
    grade: str | None
    property_class: str | None
    material: str | None
    standard: str | None
    diameter_mm: str | None
    length_mm: str | None
    pitch_mm: str | None
    head_style: str | None
    finish: str | None
    thread_system: str | None
    thread_size: str | None
    bearing_base: str | None
    bearing_seal: str | None
    bearing_clearance: str | None
    length_converted_from: str | None = None


@dataclass
class ConstraintEvaluation:
    blocked: bool = False
    block_reasons: list[str] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)
    reason_codes: list[str] = field(default_factory=list)
    attribute_comparisons: list[AttributeComparison] = field(default_factory=list)
    matched_attribute_count: int = 0
    total_requested_attributes: int = 0
    converted_pieces: str | None = None
    unit_conversion_note: str | None = None


def _as_decimal_str(val: Any) -> str | None:
    if val is None or val == "":
        return None
    try:
        return fmt_qty_str(to_decimal(val))
    except ValueError:
        return None


def _extract_bearing_base(text: str | None) -> str | None:
    if not text:
        return None
    norm = normalize_unicode_symbols(text)
    cleaned = re.sub(
        r"\b(?:DIN|ISO|IS|ASTM|ASME|ANSI|BS)\s*[-]?\s*[A-Z]?\d+(?:\.\d+)*\b",
        " ",
        norm,
        flags=re.IGNORECASE,
    )
    m = _BEARING_SERIES_RE.search(cleaned)
    return m.group(1).upper() if m else None


def extract_product_specs(product: dict[str, Any]) -> NormalizedProductSpecs:
    """Extract normalized specs from a catalog product document without inventing pipe->mm."""
    family = str(product.get("family", "fastener")).lower()
    dims = product.get("dimensions") or {}
    attrs = product.get("attributes") or {}

    sku_norm = normalize_code(product.get("sku"))
    mpn_norm = normalize_code(product.get("mpn"))
    brand_raw = product.get("brand")
    brand_norm = str(brand_raw).strip().lower() if brand_raw else None

    grade_raw = product.get("grade") or attrs.get("grade")
    grade = normalize_grade(str(grade_raw)) if grade_raw else None
    prop_cls = extract_property_class(str(grade_raw) if grade_raw else None) or (
        str(attrs["property_class"]) if attrs.get("property_class") else None
    )

    mat_raw = product.get("material") or attrs.get("material")
    material = normalize_material(str(mat_raw)) if mat_raw else None
    if material is None and grade in ("304", "304L", "316", "316L"):
        material = "stainless steel"
    elif material is None and grade in ("4.8", "5.8", "8.8", "10.9", "12.9"):
        material = "carbon steel"

    standard = normalize_standard(product.get("standard") or attrs.get("standard"))
    head_style = normalize_head_style(product.get("head_style") or attrs.get("head_style"))
    finish = normalize_finish(product.get("finish") or attrs.get("finish"))

    # Never equate nominal pipe size in fittings to measured mm diameter!
    diameter_mm = _as_decimal_str(dims.get("diameter_mm"))
    length_mm = _as_decimal_str(dims.get("length_mm"))
    length_converted_from: str | None = None
    if length_mm is None and dims.get("length_cm") not in (None, ""):
        try:
            cm_val = to_decimal(dims["length_cm"], field_name="dimensions.length_cm")
            mm_val, _ = convert_length_to_mm(cm_val, "cm")
            length_mm = fmt_qty_str(mm_val)
            length_converted_from = f"{fmt_qty_str(cm_val)} cm"
        except ValueError:
            pass
    if length_mm is None and isinstance(dims.get("length"), str):
        m_dim_len = re.fullmatch(
            r"\s*(\d+(?:\.\d+)?)\s*(mm|cm|m|in|inch|inches)\s*",
            normalize_unicode_symbols(dims["length"]),
            re.IGNORECASE,
        )
        if m_dim_len:
            mm_val, _ = convert_length_to_mm(m_dim_len.group(1), m_dim_len.group(2))
            length_mm = fmt_qty_str(mm_val)
            if m_dim_len.group(2).lower() != "mm":
                length_converted_from = f"{m_dim_len.group(1)} {m_dim_len.group(2).lower()}"
    if length_mm is None and family == "fastener":
        prod_txt = normalize_unicode_symbols(
            f"{product.get('name', '')} {product.get('description', '')}"
        )
        m_prod_cm = re.search(r"\bM\s*\d+(?:\.\d+)?\s*x\s*(\d+(?:\.\d+)?)\s*(cm)\b", prod_txt, re.IGNORECASE)
        if m_prod_cm:
            mm_val, _ = convert_length_to_mm(m_prod_cm.group(1), m_prod_cm.group(2))
            length_mm = fmt_qty_str(mm_val)
            length_converted_from = f"{m_prod_cm.group(1)} cm"
    elif length_mm is not None and dims.get("length_unit") and str(dims.get("length_unit")).lower() != "mm":
        length_converted_from = str(dims.get("length_raw") or dims.get("length_unit"))
    pitch_mm = _as_decimal_str(dims.get("pitch_mm"))

    # Thread system & nominal size
    raw_thread = str(product.get("thread") or "")
    thread_system = normalize_thread_system(attrs.get("thread_system"))
    thread_size = normalize_thread_size(
        attrs.get("thread_size") or attrs.get("nominal_size") or dims.get("nominal_size")
    )
    if raw_thread:
        if not thread_system:
            m_sys = re.search(r"\b(BSPP|BSPT|BSP|NPTF|NPT|METRIC|UNC|UNF)\b", raw_thread, re.IGNORECASE)
            if m_sys:
                thread_system = normalize_thread_system(m_sys.group(1))
        if not thread_size:
            thread_size = normalize_thread_size(raw_thread)

    # Bearing series, seal, clearance
    bearing_base: str | None = None
    bearing_seal: str | None = None
    bearing_clearance: str | None = None
    if family == "bearing":
        combined_b = " ".join(
            str(x)
            for x in (
                product.get("mpn") or "",
                product.get("name") or "",
                product.get("description") or "",
            )
        )
        bearing_base = (
            str(attrs.get("bearing_series")).upper()
            if attrs.get("bearing_series")
            else _extract_bearing_base(combined_b)
        )
        seal_raw = attrs.get("seal") or attrs.get("bearing_seal")
        if not seal_raw:
            m_s = re.search(
                r"(?:^|[\s\-/])(2RS1|2RSH|2RSR|2RS|DDU|LLU|2RZ|2Z|ZZ|RS1|RS|Z|OPEN)(?=$|[\s\-/,])",
                combined_b,
                re.IGNORECASE,
            )
            if m_s:
                seal_raw = m_s.group(1)
            else:
                seal_raw = "OPEN"
        bearing_seal = normalize_bearing_seal(str(seal_raw))

        clr_raw = attrs.get("clearance") or attrs.get("bearing_clearance")
        if not clr_raw:
            m_c = re.search(r"(?:^|[\s\-/])(C2|CN|C3|C4|C5)(?=$|[\s\-/,])", combined_b, re.IGNORECASE)
            clr_raw = m_c.group(1) if m_c else "CN"
        bearing_clearance = normalize_bearing_clearance(str(clr_raw))

    return NormalizedProductSpecs(
        family=family,
        sku_norm=sku_norm,
        mpn_norm=mpn_norm,
        brand_norm=brand_norm,
        grade=grade,
        property_class=prop_cls,
        material=material,
        standard=standard,
        diameter_mm=diameter_mm,
        length_mm=length_mm,
        pitch_mm=pitch_mm,
        head_style=head_style,
        finish=finish,
        thread_system=thread_system,
        thread_size=thread_size,
        bearing_base=bearing_base,
        bearing_seal=bearing_seal,
        bearing_clearance=bearing_clearance,
        length_converted_from=length_converted_from,
    )


_HARDWARE_FAMILY_RE = re.compile(
    r"\b(?:pipe\s+clamp|hose\s+clamp|u-bolt|brackets?|hinges?|clamps?|bushing\s+sleeves?|shaft\s+collars?|dowel\s+pins?|spacer\s+bush(?:es)?)\b",
    re.IGNORECASE,
)
_FITTING_FAMILY_RE = re.compile(
    r"\b(?:elbows?|tees?|nipples?|couplings?|reducers?|unions?|fittings?|ferrules?|flanges?(?!\s*(?:nuts?|bolts?|screws?|studs?))|(?:hex\s+|reducing\s+|pipe\s+)?bushings?(?!\s+sleeve))\b",
    re.IGNORECASE,
)
_FASTENER_FAMILY_RE = re.compile(
    r"\b(?:bolts?|screws?|nuts?|washers?|studs?|studding|fasteners?)\b",
    re.IGNORECASE,
)


def _infer_requested_family(line: ExtractedLineFields, raw_text: str) -> str | None:
    low = normalize_unicode_symbols(raw_text).lower()
    if _HARDWARE_FAMILY_RE.search(low):
        return "hardware"
    if line.bearing_seal or line.bearing_clearance or _extract_bearing_base(raw_text) or re.search(
        r"\bbearings?\b", low
    ):
        return "bearing"
    if line.thread_system in ("BSP", "BSPP", "BSPT", "NPT", "NPTF") or _FITTING_FAMILY_RE.search(low):
        return "fitting"
    if line.head_style or line.pitch_mm or _FASTENER_FAMILY_RE.search(low):
        return "fastener"
    return None


def _requested_length_display(line: ExtractedLineFields) -> str | None:
    if not line.length_mm:
        return None
    raw_dims = (line.dimensions_raw or "").lower()
    if any(u in raw_dims for u in ("cm", "inch", "in", " m")):
        return line.dimensions_raw
    return f"{line.length_mm} mm"


def _length_was_converted(line: ExtractedLineFields) -> bool:
    raw_dims = normalize_unicode_symbols(line.dimensions_raw or "").lower()
    return bool(re.search(r"\b\d+(?:\.\d+)?\s*(?:cm|m|in|inch|inches)\b", raw_dims))


def _diameter_was_converted(line: ExtractedLineFields) -> bool:
    raw_dims = normalize_unicode_symbols(line.dimensions_raw or "").lower()
    return bool(re.search(r"\b(?:dia(?:meter)?|od|d)\s*[:=]?\s*\d+(?:\.\d+)?\s*(?:cm|m|in|inch)\b", raw_dims))


def evaluate_constraints(
    *,
    line: ExtractedLineFields,
    raw_text: str,
    product: dict[str, Any],
    exact_code_match: bool = False,
    precomputed_specs: NormalizedProductSpecs | None = None,
) -> ConstraintEvaluation:
    """Evaluate mandatory industrial attribute constraint gates before scoring."""
    ev = ConstraintEvaluation()
    specs = precomputed_specs or extract_product_specs(product)

    def _block(code: str, msg: str) -> None:
        ev.blocked = True
        if code not in ev.reason_codes:
            ev.reason_codes.append(code)
        if msg not in ev.block_reasons:
            ev.block_reasons.append(msg)

    def _missing(field_name: str) -> None:
        if field_name not in ev.missing_fields:
            ev.missing_fields.append(field_name)

    def _reason(code: str) -> None:
        if code not in ev.reason_codes:
            ev.reason_codes.append(code)

    # 1. Active status gate
    if product.get("active", True) is False:
        _block("PRODUCT_INACTIVE", f"SKU {product.get('sku')} is inactive.")

    # 2. Family compatibility gate
    req_family = _infer_requested_family(line, raw_text)
    if req_family and req_family != specs.family:
        ev.attribute_comparisons.append(
            AttributeComparison(
                attribute="family",
                requested_value=req_family,
                candidate_value=specs.family,
                status=AttributeStatus.DIFFERENT,
                note=f"Requested {req_family} cannot match {specs.family}",
            )
        )
        _block("FAMILY_MISMATCH", f"Requested product family '{req_family}' != candidate '{specs.family}'.")

    _OUT_OF_CATALOG_KINDS = frozenset(
    {
        "valve",
        "pump",
        "cylinder",
        "belt",
        "electrode",
        "gasket",
        "fuse",
        "mount",
        "hose",
        "pipe",
        "gear",
        "oring",
        "transmitter",
        "thermocouple",
        "chain",
        "seal",
        "extrusion",
        "tie",
        "lug",
        "actuator",
    }
)
    req_kind = extract_item_kind(raw_text)
    cand_kind = extract_item_kind(f"{product.get('name', '')} {product.get('description', '')}")
    if req_kind and cand_kind and req_kind != cand_kind:
        ev.attribute_comparisons.append(
            AttributeComparison(
                attribute="item_type",
                requested_value=req_kind,
                candidate_value=cand_kind,
                status=AttributeStatus.DIFFERENT,
                note=f"Item type '{req_kind}' does not match '{cand_kind}'.",
            )
        )
        _block("ITEM_TYPE_MISMATCH", f"Requested item type '{req_kind}' != candidate '{cand_kind}'.")
    elif req_kind in _OUT_OF_CATALOG_KINDS and cand_kind != req_kind:
        _block("ITEM_TYPE_MISMATCH", f"Requested item type '{req_kind}' not present on candidate.")

    # 3. Grade gate (304 vs 316, 8.8 vs 10.9, property class A4-70 vs A4-80)
    req_grade = normalize_grade(line.grade)
    req_prop_cls = extract_property_class(raw_text)
    if req_grade is not None:
        ev.total_requested_attributes += 1
        if specs.grade is None:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="grade",
                    requested_value=req_grade,
                    candidate_value=None,
                    status=AttributeStatus.MISSING,
                    note="Candidate SKU lacks steel/material grade specification.",
                )
            )
            _missing("grade")
        elif req_grade != specs.grade:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="grade",
                    requested_value=req_grade,
                    candidate_value=specs.grade,
                    status=AttributeStatus.DIFFERENT,
                    note=f"Grade conflict: requested {req_grade}, candidate is {specs.grade}",
                )
            )
            _block("GRADE_MISMATCH", f"Requested grade '{req_grade}' conflicts with candidate grade '{specs.grade}'.")
        elif req_prop_cls and specs.property_class and req_prop_cls != specs.property_class:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="grade",
                    requested_value=f"{req_grade}-{req_prop_cls}",
                    candidate_value=f"{specs.grade}-{specs.property_class}",
                    status=AttributeStatus.DIFFERENT,
                    note="Stainless property class conflict",
                )
            )
            _block(
                "PROPERTY_CLASS_MISMATCH",
                f"Requested property class '{req_prop_cls}' != candidate '{specs.property_class}'.",
            )
        else:
            ev.matched_attribute_count += 1
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="grade",
                    requested_value=req_grade,
                    candidate_value=specs.grade,
                    status=AttributeStatus.EXACT,
                )
            )
            _reason("GRADE_MATCH")
    elif not exact_code_match and specs.family == "fastener" and specs.grade is not None:
        # Buyer omitted grade on a fastener query without an exact SKU/MPN
        ev.attribute_comparisons.append(
            AttributeComparison(
                attribute="grade",
                requested_value=None,
                candidate_value=specs.grade,
                status=AttributeStatus.MISSING,
                note="Buyer did not specify grade (e.g. 304 vs 316 vs 8.8).",
            )
        )
        _missing("grade")

    # 4. Material gate
    req_mat = normalize_material(line.material)
    if req_mat is not None:
        ev.total_requested_attributes += 1
        if specs.material is None:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="material",
                    requested_value=req_mat,
                    candidate_value=None,
                    status=AttributeStatus.MISSING,
                )
            )
            _missing("material")
        elif req_mat != specs.material:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="material",
                    requested_value=req_mat,
                    candidate_value=specs.material,
                    status=AttributeStatus.DIFFERENT,
                )
            )
            _block("MATERIAL_MISMATCH", f"Requested material '{req_mat}' != candidate '{specs.material}'.")
        else:
            ev.matched_attribute_count += 1
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="material",
                    requested_value=req_mat,
                    candidate_value=specs.material,
                    status=AttributeStatus.EXACT,
                )
            )

    # 5. Diameter gate
    if line.diameter_mm is not None:
        ev.total_requested_attributes += 1
        if specs.diameter_mm is None:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="diameter_mm",
                    requested_value=f"{line.diameter_mm} mm",
                    candidate_value=None,
                    status=AttributeStatus.MISSING,
                )
            )
            _missing("diameter_mm")
        elif not decimals_equal(line.diameter_mm, specs.diameter_mm):
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="diameter_mm",
                    requested_value=f"{line.diameter_mm} mm",
                    candidate_value=f"{specs.diameter_mm} mm",
                    status=AttributeStatus.DIFFERENT,
                )
            )
            _block(
                "DIAMETER_MISMATCH",
                f"Requested diameter {line.diameter_mm} mm != candidate {specs.diameter_mm} mm.",
            )
        else:
            ev.matched_attribute_count += 1
            conv = _diameter_was_converted(line)
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="diameter_mm",
                    requested_value=line.dimensions_raw if conv else f"{line.diameter_mm} mm",
                    candidate_value=f"{specs.diameter_mm} mm",
                    status=AttributeStatus.CONVERTED if conv else AttributeStatus.EXACT,
                    note="Converted linear diameter to mm using exact Decimal factor" if conv else None,
                )
            )
            _reason("DIAMETER_CONVERTED" if conv else "DIAMETER_MATCH")

    # 6. Length gate (blocks exact MPN if explicit description length conflicts!)
    if line.length_mm is not None:
        ev.total_requested_attributes += 1
        if specs.length_mm is None:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="length_mm",
                    requested_value=_requested_length_display(line),
                    candidate_value=None,
                    status=AttributeStatus.MISSING,
                )
            )
            _missing("length_mm")
        elif not decimals_equal(line.length_mm, specs.length_mm):
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="length_mm",
                    requested_value=_requested_length_display(line),
                    candidate_value=f"{specs.length_mm} mm",
                    status=AttributeStatus.DIFFERENT,
                    note=f"Length conflict: requested {line.length_mm} mm, candidate is {specs.length_mm} mm",
                )
            )
            _block(
                "LENGTH_MISMATCH",
                f"Requested length {line.length_mm} mm conflicts with candidate {specs.length_mm} mm.",
            )
        else:
            ev.matched_attribute_count += 1
            conv = _length_was_converted(line) or (specs.length_converted_from is not None)
            cand_disp = (
                f"{specs.length_converted_from} ({specs.length_mm} mm)"
                if specs.length_converted_from
                else f"{specs.length_mm} mm"
            )
            conv_note = (
                f"Exact Decimal conversion ({specs.length_converted_from} -> {specs.length_mm} mm)"
                if specs.length_converted_from
                else f"Exact Decimal conversion to {specs.length_mm} mm"
            )
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="length_mm",
                    requested_value=_requested_length_display(line),
                    candidate_value=cand_disp,
                    status=AttributeStatus.CONVERTED if conv else AttributeStatus.EXACT,
                    note=conv_note if conv else None,
                )
            )
            _reason("LENGTH_CONVERTED" if conv else "LENGTH_MATCH")
    elif (
        not exact_code_match
        and specs.family == "fastener"
        and specs.length_mm is not None
        and not any(w in raw_text.lower() for w in ("nut", "washer"))
    ):
        ev.attribute_comparisons.append(
            AttributeComparison(
                attribute="length_mm",
                requested_value=None,
                candidate_value=f"{specs.length_mm} mm",
                status=AttributeStatus.MISSING,
                note="Bolt/screw length not specified in request.",
            )
        )
        _missing("length_mm")

    # 7. Pitch gate (missing pitch stays missing unless standard uniquely determines coarse pitch)
    req_std = normalize_standard(line.standard)
    if line.pitch_mm is not None:
        ev.total_requested_attributes += 1
        if specs.pitch_mm is None:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="pitch_mm",
                    requested_value=f"{line.pitch_mm} mm",
                    candidate_value=None,
                    status=AttributeStatus.MISSING,
                )
            )
            _missing("pitch_mm")
        elif not decimals_equal(line.pitch_mm, specs.pitch_mm):
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="pitch_mm",
                    requested_value=f"{line.pitch_mm} mm",
                    candidate_value=f"{specs.pitch_mm} mm",
                    status=AttributeStatus.DIFFERENT,
                )
            )
            _block("PITCH_MISMATCH", f"Requested pitch {line.pitch_mm} mm != candidate {specs.pitch_mm} mm.")
        else:
            ev.matched_attribute_count += 1
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="pitch_mm",
                    requested_value=f"{line.pitch_mm} mm",
                    candidate_value=f"{specs.pitch_mm} mm",
                    status=AttributeStatus.EXACT,
                )
            )
    elif specs.family == "fastener" and specs.pitch_mm is not None:
        coarse_pitch: Decimal | None = (
            METRIC_COARSE_PITCH_MM.get(specs.diameter_mm) if specs.diameter_mm else None
        )
        std_determines_coarse = (
            req_std in COARSE_THREAD_STANDARDS
            and coarse_pitch is not None
            and decimals_equal(specs.pitch_mm, coarse_pitch)
        )
        if std_determines_coarse:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="pitch_mm",
                    requested_value=f"{specs.pitch_mm} mm (via {req_std})",
                    candidate_value=f"{specs.pitch_mm} mm",
                    status=AttributeStatus.EXACT,
                    note=f"{req_std} specifies standard coarse pitch {specs.pitch_mm} mm.",
                )
            )
        else:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="pitch_mm",
                    requested_value=None,
                    candidate_value=f"{specs.pitch_mm} mm",
                    status=AttributeStatus.MISSING,
                    note="Pitch omitted by buyer; missing pitch is not assumed unless standard determines it.",
                )
            )
            # Fine pitch MUST trigger confirmation if buyer didn't request fine pitch
            if not exact_code_match and (
                coarse_pitch is None or not decimals_equal(specs.pitch_mm, coarse_pitch)
            ):
                _missing("pitch_mm")

    # 8. Head style, Finish, Standard
    req_head = normalize_head_style(line.head_style)
    if req_head is not None:
        ev.total_requested_attributes += 1
        if specs.head_style is None:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="head_style",
                    requested_value=req_head,
                    candidate_value=None,
                    status=AttributeStatus.MISSING,
                )
            )
            _missing("head_style")
        elif req_head != specs.head_style:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="head_style",
                    requested_value=req_head,
                    candidate_value=specs.head_style,
                    status=AttributeStatus.DIFFERENT,
                )
            )
            _block("HEAD_STYLE_MISMATCH", f"Requested head style '{req_head}' != candidate '{specs.head_style}'.")
        else:
            ev.matched_attribute_count += 1
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="head_style",
                    requested_value=req_head,
                    candidate_value=specs.head_style,
                    status=AttributeStatus.EXACT,
                )
            )

    req_fin = normalize_finish(line.finish)
    if req_fin is not None:
        ev.total_requested_attributes += 1
        if specs.finish is None:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="finish",
                    requested_value=req_fin,
                    candidate_value=None,
                    status=AttributeStatus.MISSING,
                )
            )
            _missing("finish")
        elif req_fin != specs.finish:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="finish",
                    requested_value=req_fin,
                    candidate_value=specs.finish,
                    status=AttributeStatus.DIFFERENT,
                )
            )
            _block("FINISH_MISMATCH", f"Requested finish '{req_fin}' != candidate '{specs.finish}'.")
        else:
            ev.matched_attribute_count += 1
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="finish",
                    requested_value=req_fin,
                    candidate_value=specs.finish,
                    status=AttributeStatus.EXACT,
                )
            )

    if req_std is not None:
        ev.total_requested_attributes += 1
        if specs.standard is None:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="standard",
                    requested_value=req_std,
                    candidate_value=None,
                    status=AttributeStatus.MISSING,
                )
            )
            _missing("standard")
        elif not standards_compatible(req_std, specs.standard):
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="standard",
                    requested_value=req_std,
                    candidate_value=specs.standard,
                    status=AttributeStatus.DIFFERENT,
                )
            )
            _block("STANDARD_MISMATCH", f"Requested standard '{req_std}' != candidate '{specs.standard}'.")
        else:
            ev.matched_attribute_count += 1
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="standard",
                    requested_value=req_std,
                    candidate_value=specs.standard,
                    status=AttributeStatus.EXACT,
                    note="Standard equivalent" if req_std != specs.standard else None,
                )
            )

    # 9. Bearing gates (series, seal, clearance)
    if specs.family == "bearing" or req_family == "bearing":
        req_base = _extract_bearing_base(line.part_code or raw_text)
        if req_base and specs.bearing_base:
            ev.total_requested_attributes += 1
            if req_base != specs.bearing_base:
                ev.attribute_comparisons.append(
                    AttributeComparison(
                        attribute="bearing_series",
                        requested_value=req_base,
                        candidate_value=specs.bearing_base,
                        status=AttributeStatus.DIFFERENT,
                    )
                )
                _block(
                    "BEARING_SERIES_MISMATCH",
                    f"Requested bearing series '{req_base}' != candidate '{specs.bearing_base}'.",
                )
            else:
                ev.matched_attribute_count += 1
                ev.attribute_comparisons.append(
                    AttributeComparison(
                        attribute="bearing_series",
                        requested_value=req_base,
                        candidate_value=specs.bearing_base,
                        status=AttributeStatus.EXACT,
                    )
                )

        req_seal = normalize_bearing_seal(line.bearing_seal)
        if req_seal is not None:
            ev.total_requested_attributes += 1
            if specs.bearing_seal is None:
                _missing("bearing_seal")
            elif req_seal != specs.bearing_seal:
                ev.attribute_comparisons.append(
                    AttributeComparison(
                        attribute="bearing_seal",
                        requested_value=req_seal,
                        candidate_value=specs.bearing_seal,
                        status=AttributeStatus.DIFFERENT,
                    )
                )
                _block(
                    "BEARING_SEAL_MISMATCH",
                    f"Bearing seal conflict: requested '{req_seal}', candidate is '{specs.bearing_seal}'.",
                )
            else:
                ev.matched_attribute_count += 1
                ev.attribute_comparisons.append(
                    AttributeComparison(
                        attribute="bearing_seal",
                        requested_value=req_seal,
                        candidate_value=specs.bearing_seal,
                        status=AttributeStatus.EXACT,
                    )
                )
        elif specs.bearing_seal is not None and (
            not exact_code_match
            or normalize_code(line.part_code) == specs.bearing_base
        ):
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="bearing_seal",
                    requested_value=None,
                    candidate_value=specs.bearing_seal,
                    status=AttributeStatus.MISSING,
                    note="Bearing seal/shield (2RS vs ZZ vs OPEN) omitted in request.",
                )
            )
            _missing("bearing_seal")

        req_clr = normalize_bearing_clearance(line.bearing_clearance)
        if req_clr is not None:
            ev.total_requested_attributes += 1
            if specs.bearing_clearance is None:
                _missing("bearing_clearance")
            elif req_clr != specs.bearing_clearance:
                ev.attribute_comparisons.append(
                    AttributeComparison(
                        attribute="bearing_clearance",
                        requested_value=req_clr,
                        candidate_value=specs.bearing_clearance,
                        status=AttributeStatus.DIFFERENT,
                    )
                )
                _block(
                    "BEARING_CLEARANCE_MISMATCH",
                    f"Bearing clearance conflict: requested '{req_clr}', candidate is '{specs.bearing_clearance}'.",
                )
            else:
                ev.matched_attribute_count += 1
                ev.attribute_comparisons.append(
                    AttributeComparison(
                        attribute="bearing_clearance",
                        requested_value=req_clr,
                        candidate_value=specs.bearing_clearance,
                        status=AttributeStatus.EXACT,
                    )
                )
        elif not exact_code_match and specs.bearing_clearance not in (None, "CN"):
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="bearing_clearance",
                    requested_value=None,
                    candidate_value=specs.bearing_clearance,
                    status=AttributeStatus.MISSING,
                    note="Non-normal clearance (e.g. C3) requires confirmation when omitted.",
                )
            )
            _missing("bearing_clearance")

    # 10. Fitting thread system & nominal size gates (NO silent BSP<->NPT<->Metric substitution)
    req_tsys = normalize_thread_system(line.thread_system)
    if req_tsys is not None:
        ev.total_requested_attributes += 1
        if specs.thread_system is None:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="thread_system",
                    requested_value=req_tsys,
                    candidate_value=None,
                    status=AttributeStatus.MISSING,
                )
            )
            _missing("thread_system")
        else:
            compat, exact_ts = thread_systems_compatible(req_tsys, specs.thread_system)
            if not compat:
                ev.attribute_comparisons.append(
                    AttributeComparison(
                        attribute="thread_system",
                        requested_value=req_tsys,
                        candidate_value=specs.thread_system,
                        status=AttributeStatus.DIFFERENT,
                        note="Incompatible thread standard; no silent substitution allowed.",
                    )
                )
                _block(
                    "THREAD_SYSTEM_MISMATCH",
                    f"Incompatible thread standard: requested '{req_tsys}' vs candidate '{specs.thread_system}'.",
                )
            elif not exact_ts:
                ev.attribute_comparisons.append(
                    AttributeComparison(
                        attribute="thread_system",
                        requested_value=req_tsys,
                        candidate_value=specs.thread_system,
                        status=AttributeStatus.MISSING,
                        note="Generic BSP requested while candidate specifies BSPP/BSPT subtype.",
                    )
                )
                _missing("thread_system")
            else:
                ev.matched_attribute_count += 1
                ev.attribute_comparisons.append(
                    AttributeComparison(
                        attribute="thread_system",
                        requested_value=req_tsys,
                        candidate_value=specs.thread_system,
                        status=AttributeStatus.EXACT,
                    )
                )

    req_tsize = normalize_thread_size(line.thread_size)
    if req_tsize is not None:
        ev.total_requested_attributes += 1
        if specs.thread_size is None:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="thread_size",
                    requested_value=req_tsize,
                    candidate_value=None,
                    status=AttributeStatus.MISSING,
                )
            )
            _missing("thread_size")
        elif req_tsize != specs.thread_size:
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="thread_size",
                    requested_value=req_tsize,
                    candidate_value=specs.thread_size,
                    status=AttributeStatus.DIFFERENT,
                )
            )
            _block(
                "THREAD_SIZE_MISMATCH",
                f"Requested nominal thread size '{req_tsize}' != candidate '{specs.thread_size}'.",
            )
        else:
            ev.matched_attribute_count += 1
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="thread_size",
                    requested_value=req_tsize,
                    candidate_value=specs.thread_size,
                    status=AttributeStatus.EXACT,
                )
            )

    # 11. Unit conversion gate (box -> pieces ONLY via explicit product.unit_conversions)
    pieces, conv_status, unit_conv_note = convert_requested_unit_to_pieces(
        line.qty, line.unit, product
    )
    if conv_status == "converted" and pieces is not None:
        ev.converted_pieces = fmt_qty_str(pieces)
        ev.unit_conversion_note = unit_conv_note
        ev.attribute_comparisons.append(
            AttributeComparison(
                attribute="unit_conversion",
                requested_value=f"{line.qty} {line.unit}",
                candidate_value=f"{ev.converted_pieces} {product.get('selling_unit', 'pcs')}",
                status=AttributeStatus.CONVERTED,
                note=unit_conv_note,
            )
        )
        _reason("UNIT_CONVERTED")
    elif conv_status == "exact" and pieces is not None:
        ev.converted_pieces = fmt_qty_str(pieces)
        ev.unit_conversion_note = unit_conv_note
    elif conv_status == "missing_unit_conversion":
        ev.converted_pieces = None
        ev.unit_conversion_note = unit_conv_note
        ev.attribute_comparisons.append(
            AttributeComparison(
                attribute="unit_conversion",
                requested_value=f"{line.qty} {line.unit}",
                candidate_value=f"selling_unit={product.get('selling_unit', 'pcs')}",
                status=AttributeStatus.MISSING,
                note=unit_conv_note,
            )
        )
        _missing(f"unit_conversion:{line.unit}")
        _reason("MISSING_UNIT_CONVERSION")
    elif conv_status == "invalid_unit_conversion":
        _block("INVALID_UNIT_CONVERSION", unit_conv_note or "Invalid unit conversion.")

    return ev
