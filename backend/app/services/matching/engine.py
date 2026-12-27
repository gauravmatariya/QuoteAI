"""Hybrid industrial RFQ-to-SKU matching engine with mandatory constraint gates and abstention."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer

from backend.app.models.schemas import (
    AttributeComparison,
    AttributeStatus,
    ExtractedLineDraft,
    ExtractedLineFields,
    MatchCandidate,
    MatchState,
    ProductFamily,
)
from backend.app.services.matching.constraints import (
    ConstraintEvaluation,
    NormalizedProductSpecs,
    evaluate_constraints,
    extract_product_specs,
)
from backend.app.services.matching.normalizer import normalize_code, normalize_text

MODEL_VERSION = "hybrid-matcher-v1.0.0"
PARSER_VERSION = "industrial-spec-parser-v1.0.0"

_MIN_HYBRID_SCORE = 0.34
_EXACT_HYBRID_SCORE = 0.84
_MIN_AMBIGUITY_MARGIN = 0.08
_MAX_INDEX_CACHE = 8

_CONFLICT_REASON_CODES = frozenset(
    {
        "GRADE_MISMATCH",
        "PROPERTY_CLASS_MISMATCH",
        "MATERIAL_MISMATCH",
        "DIAMETER_MISMATCH",
        "LENGTH_MISMATCH",
        "PITCH_MISMATCH",
        "HEAD_STYLE_MISMATCH",
        "FINISH_MISMATCH",
        "STANDARD_MISMATCH",
        "BEARING_SERIES_MISMATCH",
        "BEARING_SEAL_MISMATCH",
        "BEARING_CLEARANCE_MISMATCH",
        "THREAD_SYSTEM_MISMATCH",
        "THREAD_SIZE_MISMATCH",
        "LEADING_ZERO_SKU_MISMATCH",
        "INVALID_UNIT_CONVERSION",
    }
)

_CHANNEL_PRIORITY = {
    "exact_sku": 0,
    "exact_mpn": 1,
    "customer_alias": 2,
    "hybrid_tfidf_rapidfuzz": 3,
}


@dataclass
class _CatalogIndex:
    signature: str
    products: list[dict[str, Any]]
    product_specs: list[NormalizedProductSpecs]
    doc_texts: list[str]
    vectorizer: TfidfVectorizer | None
    matrix: Any
    sku_lookup: dict[str, list[int]]
    mpn_lookup: dict[str, list[int]]
    brands: set[str]


_INDEX_CACHE: dict[str, _CatalogIndex] = {}


def _product_doc_text(product: dict[str, Any]) -> str:
    dims = product.get("dimensions") or {}
    attrs = product.get("attributes") or {}
    specs = extract_product_specs(product)
    dim_tokens = []
    d_mm = dims.get("diameter_mm") or specs.diameter_mm
    l_mm = dims.get("length_mm") or specs.length_mm
    if d_mm is not None:
        dim_tokens.append(f"M{d_mm} {d_mm}mm")
    if l_mm is not None:
        dim_tokens.append(f"{l_mm}mm")
    if d_mm is not None and l_mm is not None:
        dim_tokens.append(f"M{d_mm}x{l_mm}")
    if dims.get("pitch_mm") is not None:
        dim_tokens.append(f"pitch {dims['pitch_mm']}mm")
    if dims.get("nominal_size") is not None:
        dim_tokens.append(str(dims["nominal_size"]))

    attr_tokens = [f"{k} {v}" for k, v in attrs.items() if v is not None]
    parts = [
        str(product.get("sku") or ""),
        str(product.get("mpn") or ""),
        str(product.get("brand") or ""),
        str(product.get("name") or ""),
        str(product.get("description") or ""),
        str(product.get("family") or ""),
        str(product.get("standard") or ""),
        str(product.get("material") or ""),
        str(product.get("grade") or ""),
        str(product.get("thread") or ""),
        str(product.get("finish") or ""),
        str(product.get("head_style") or ""),
        " ".join(dim_tokens),
        " ".join(attr_tokens),
    ]
    return normalize_text(" ".join(p for p in parts if p))


def _catalog_signature(products: list[dict[str, Any]]) -> str:
    h = hashlib.sha256()
    for p in products:
        row = f"{p.get('_id', '')}|{p.get('sku', '')}|{p.get('mpn', '')}|{p.get('name', '')}|{p.get('updated_at', '')}|"
        h.update(row.encode("utf-8"))
    return h.hexdigest()


def _build_catalog_index(products: list[dict[str, Any]]) -> _CatalogIndex:
    sig = _catalog_signature(products)
    cached = _INDEX_CACHE.get(sig)
    if cached is not None and len(cached.products) == len(products):
        return cached

    doc_texts = [_product_doc_text(p) for p in products]
    product_specs = [extract_product_specs(p) for p in products]
    sku_lookup: dict[str, list[int]] = {}
    mpn_lookup: dict[str, list[int]] = {}
    brands: set[str] = set()

    for idx, (p, sp) in enumerate(zip(products, product_specs)):
        if sp.sku_norm:
            sku_lookup.setdefault(sp.sku_norm, []).append(idx)
        if sp.mpn_norm:
            mpn_lookup.setdefault(sp.mpn_norm, []).append(idx)
        if sp.brand_norm:
            brands.add(sp.brand_norm)

    vectorizer: TfidfVectorizer | None = None
    matrix: Any = None
    if doc_texts and any(doc_texts):
        vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(3, 5),
            lowercase=True,
            sublinear_tf=True,
            min_df=1,
        )
        matrix = vectorizer.fit_transform(doc_texts)

    index = _CatalogIndex(
        signature=sig,
        products=products,
        product_specs=product_specs,
        doc_texts=doc_texts,
        vectorizer=vectorizer,
        matrix=matrix,
        sku_lookup=sku_lookup,
        mpn_lookup=mpn_lookup,
        brands=brands,
    )
    if len(_INDEX_CACHE) >= _MAX_INDEX_CACHE:
        _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
    _INDEX_CACHE[sig] = index
    return index


def _build_query_text(line: ExtractedLineFields, raw_text: str) -> str:
    tokens = [raw_text]
    if line.part_code:
        tokens.append(line.part_code)
    if line.diameter_mm and line.length_mm:
        tokens.append(f"M{line.diameter_mm}x{line.length_mm} {line.diameter_mm}mm {line.length_mm}mm")
    elif line.diameter_mm:
        tokens.append(f"M{line.diameter_mm} {line.diameter_mm}mm")
    elif line.length_mm:
        tokens.append(f"{line.length_mm}mm")
    if line.grade:
        tokens.append(line.grade)
    if line.material:
        tokens.append(line.material)
    if line.standard:
        tokens.append(line.standard)
    if line.head_style:
        tokens.append(line.head_style)
    if line.finish:
        tokens.append(line.finish)
    if line.thread_system:
        tokens.append(line.thread_system)
    if line.thread_size:
        tokens.append(line.thread_size)
    if line.bearing_seal:
        tokens.append(line.bearing_seal)
    if line.bearing_clearance:
        tokens.append(line.bearing_clearance)
    return normalize_text(" ".join(tokens))


def _detect_requested_brand(raw_text: str, known_brands: set[str]) -> str | None:
    low = normalize_text(raw_text)
    for brand in sorted(known_brands, key=len, reverse=True):
        if len(brand) < 2:
            continue
        if re.search(rf"\b{re.escape(brand)}\b", low):
            return brand
    return None


def _extract_raw_code_tokens(raw_text: str) -> set[str]:
    tokens = set()
    for tok in re.split(r"[\s,;()\[\]{}|]+", raw_text.strip()):
        cleaned = normalize_code(tok.strip(".,;:"))
        if cleaned:
            tokens.add(cleaned)
    return tokens


def _match_approved_aliases(
    *,
    line: ExtractedLineFields,
    raw_text: str,
    customer_aliases: list[dict[str, Any]],
    products: list[dict[str, Any]],
) -> dict[int, str]:
    """Return mapping of product_index -> matched alias text for APPROVED aliases only."""
    q_norm = normalize_text(raw_text)
    desc_norm = normalize_text(line.description)
    code_norm = normalize_code(line.part_code)

    by_pid = {str(p.get("_id")): idx for idx, p in enumerate(products) if p.get("_id") is not None}
    by_sku = {normalize_code(p.get("sku")): idx for idx, p in enumerate(products) if p.get("sku")}

    matched: dict[int, str] = {}
    for alias in customer_aliases:
        if not alias.get("approved", False):
            continue
        a_raw = str(alias.get("alias_text") or alias.get("alias_normalized") or "").strip()
        if not a_raw:
            continue
        a_norm = normalize_text(a_raw)
        a_code = normalize_code(a_raw)
        is_hit = (
            a_norm == q_norm
            or a_norm == desc_norm
            or (code_norm is not None and a_code == code_norm)
            or (len(a_norm) >= 4 and re.search(rf"(?<!\w){re.escape(a_norm)}(?!\w)", q_norm) is not None)
        )
        if not is_hit:
            continue
        target_idx: int | None = None
        if alias.get("product_id") and str(alias["product_id"]) in by_pid:
            target_idx = by_pid[str(alias["product_id"])]
        elif alias.get("sku") and normalize_code(alias["sku"]) in by_sku:
            target_idx = by_sku[normalize_code(alias["sku"])]
        if target_idx is not None and target_idx not in matched:
            matched[target_idx] = a_raw
    return matched


def _score_single_candidate(
    *,
    idx: int,
    product: dict[str, Any],
    specs: NormalizedProductSpecs,
    doc_text: str,
    tfidf_sim: float,
    q_norm: str,
    line: ExtractedLineFields,
    raw_text: str,
    raw_tokens: set[str],
    req_brand: str | None,
    alias_hits: dict[int, str],
) -> tuple[MatchCandidate, ConstraintEvaluation, bool, bool]:
    code_norm = normalize_code(line.part_code)

    is_exact_sku = bool(
        specs.sku_norm
        and (
            (code_norm is not None and specs.sku_norm == code_norm)
            or (code_norm is None and specs.sku_norm in raw_tokens)
        )
    )
    is_exact_mpn = bool(
        specs.mpn_norm
        and (
            (code_norm is not None and specs.mpn_norm == code_norm)
            or (code_norm is None and specs.mpn_norm in raw_tokens)
        )
    )
    is_alias = idx in alias_hits

    if is_exact_sku:
        channel = "exact_sku"
    elif is_exact_mpn:
        channel = "exact_mpn"
    elif is_alias:
        channel = "customer_alias"
    else:
        channel = "hybrid_tfidf_rapidfuzz"

    ev = evaluate_constraints(
        line=line,
        raw_text=raw_text,
        product=product,
        exact_code_match=(is_exact_sku or is_exact_mpn or is_alias),
        precomputed_specs=specs,
    )

    # Guard leading-zero numeric SKU distinction ("00128" != "128")
    is_lz_conflict = False
    if (
        code_norm
        and specs.sku_norm
        and code_norm.isdigit()
        and specs.sku_norm.isdigit()
        and code_norm != specs.sku_norm
        and code_norm.lstrip("0") == specs.sku_norm.lstrip("0")
    ):
        is_lz_conflict = True
        ev.blocked = True
        ev.reason_codes.append("LEADING_ZERO_SKU_MISMATCH")
        ev.block_reasons.append(
            f"Leading-zero SKU mismatch: requested '{code_norm}' != candidate '{specs.sku_norm}'."
        )
        ev.attribute_comparisons.append(
            AttributeComparison(
                attribute="sku",
                requested_value=code_norm,
                candidate_value=specs.sku_norm,
                status=AttributeStatus.DIFFERENT,
                note="Exact leading-zero preservation enforces distinct SKUs.",
            )
        )

    # Explicit brand verification
    brand_bonus = 0.0
    brand_penalty = 0.0
    if req_brand is not None:
        if specs.brand_norm == req_brand:
            brand_bonus = 0.06
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="brand",
                    requested_value=req_brand,
                    candidate_value=product.get("brand"),
                    status=AttributeStatus.EXACT,
                )
            )
            if "BRAND_MATCH" not in ev.reason_codes:
                ev.reason_codes.append("BRAND_MATCH")
        elif specs.brand_norm is not None:
            brand_penalty = 0.25
            ev.attribute_comparisons.append(
                AttributeComparison(
                    attribute="brand",
                    requested_value=req_brand,
                    candidate_value=product.get("brand"),
                    status=AttributeStatus.DIFFERENT,
                    note="Requested brand does not match candidate brand.",
                )
            )
            if "brand" not in ev.missing_fields:
                ev.missing_fields.append("brand")
            if "BRAND_MISMATCH" not in ev.reason_codes:
                ev.reason_codes.append("BRAND_MISMATCH")

    # RapidFuzz lexical similarity
    rf_token = fuzz.token_set_ratio(q_norm, doc_text) / 100.0
    rf_wratio = fuzz.WRatio(q_norm, doc_text) / 100.0
    rf_score = 0.55 * rf_token + 0.45 * rf_wratio

    # Structured attribute ratio
    attr_score = (
        ev.matched_attribute_count / ev.total_requested_attributes
        if ev.total_requested_attributes > 0
        else 0.0
    )

    lexical_coherent = (
        (tfidf_sim >= 0.14 and rf_score >= 0.40)
        or (ev.matched_attribute_count >= 2 and tfidf_sim >= 0.10)
    )

    if channel == "exact_sku":
        exact_code_val = 0.96
        alias_val = 0.0
        raw_score = exact_code_val + min(0.04, brand_bonus + 0.02 * attr_score) - brand_penalty
        if "EXACT_SKU_MATCH" not in ev.reason_codes:
            ev.reason_codes.insert(0, "EXACT_SKU_MATCH")
    elif channel == "exact_mpn":
        exact_code_val = 0.93
        alias_val = 0.0
        raw_score = exact_code_val + min(0.06, brand_bonus + 0.03 * attr_score) - brand_penalty
        if "EXACT_MPN_MATCH" not in ev.reason_codes:
            ev.reason_codes.insert(0, "EXACT_MPN_MATCH")
    elif channel == "customer_alias":
        exact_code_val = 0.0
        alias_val = 0.90
        raw_score = alias_val + 0.05 * attr_score + 0.04 * rf_score + brand_bonus - brand_penalty
        if "CUSTOMER_ALIAS_MATCH" not in ev.reason_codes:
            ev.reason_codes.insert(0, "CUSTOMER_ALIAS_MATCH")
    else:
        exact_code_val = 0.0
        alias_val = 0.0
        spec_bonus = (
            0.04
            if (ev.total_requested_attributes >= 3 and attr_score == 1.0 and not ev.missing_fields)
            else 0.0
        )
        raw_score = (
            0.30 * tfidf_sim
            + 0.30 * rf_score
            + 0.40 * attr_score
            + brand_bonus
            + spec_bonus
            - brand_penalty
        )
        if not lexical_coherent:
            raw_score = min(raw_score, 0.25)
        if ev.total_requested_attributes > 0 and attr_score >= 0.99:
            ev.reason_codes.append("HYBRID_SPEC_MATCH")

    score = float(max(0.0, min(1.0, round(raw_score, 4))))
    contributions = {
        "exact_code": round(exact_code_val, 4),
        "alias": round(alias_val, 4),
        "tfidf_char_ngram": round(tfidf_sim, 4),
        "rapidfuzz": round(rf_score, 4),
        "attribute_match": round(attr_score, 4),
        "brand_adjustment": round(brand_bonus - brand_penalty, 4),
    }

    cand = MatchCandidate(
        product_id=str(product.get("_id", product.get("sku", ""))),
        sku=str(product.get("sku", "")),
        mpn=product.get("mpn"),
        brand=product.get("brand"),
        name=str(product.get("name", "")),
        family=ProductFamily(str(product.get("family", "fastener")).lower()),
        rank=1,
        score=score,
        match_channel=channel,
        blocked=ev.blocked,
        block_reasons=ev.block_reasons,
        missing_fields=ev.missing_fields,
        reason_codes=ev.reason_codes,
        attribute_comparisons=ev.attribute_comparisons,
        unit_conversion_note=ev.unit_conversion_note,
        converted_pieces=ev.converted_pieces,
        feature_contributions=contributions,
    )
    was_code_or_alias = is_exact_sku or is_exact_mpn or is_alias or is_lz_conflict
    return cand, ev, was_code_or_alias, lexical_coherent


def _match_with_index(
    *,
    line: ExtractedLineFields,
    raw_text: str,
    index: _CatalogIndex,
    customer_aliases: list[dict[str, Any]],
    ocr_requires_confirmation: bool = False,
) -> dict[str, Any]:
    q_norm = _build_query_text(line, raw_text)
    if not index.products or not q_norm:
        return {
            "match_state": MatchState.NO_MATCH.value,
            "candidates": [],
            "missing_fields": [],
            "conflicts": [],
            "feature_meta": {
                "model_version": MODEL_VERSION,
                "parser_version": PARSER_VERSION,
                "query_normalized": q_norm,
                "top_score": 0.0,
                "score_margin": 0.0,
                "ocr_requires_confirmation": ocr_requires_confirmation,
            },
        }

    # 1. Vectorized TF-IDF similarities across entire catalog
    if index.vectorizer is not None and index.matrix is not None:
        q_vec = index.vectorizer.transform([q_norm])
        sims = np.asarray((index.matrix @ q_vec.T).toarray()).ravel()
    else:
        sims = np.zeros(len(index.products), dtype=float)

    # 2. Candidate retrieval pool: exact SKU/MPN + approved aliases + top 40 TF-IDF + leading-zero siblings
    pool_indices: set[int] = set()
    code_norm = normalize_code(line.part_code)
    raw_tokens = _extract_raw_code_tokens(raw_text)

    for tok in ([code_norm] if code_norm else []) + list(raw_tokens):
        for i in index.sku_lookup.get(tok, []):
            pool_indices.add(i)
        for i in index.mpn_lookup.get(tok, []):
            pool_indices.add(i)
        if tok.isdigit():
            stripped = tok.lstrip("0")
            for sku_k, idx_list in index.sku_lookup.items():
                if sku_k.isdigit() and sku_k.lstrip("0") == stripped:
                    pool_indices.update(idx_list)

    alias_hits = _match_approved_aliases(
        line=line,
        raw_text=raw_text,
        customer_aliases=customer_aliases,
        products=index.products,
    )
    pool_indices.update(alias_hits.keys())

    top_k = min(20, len(index.products))
    if top_k > 0:
        top_tfidf = np.argpartition(-sims, top_k - 1)[:top_k]
        pool_indices.update(int(i) for i in top_tfidf)

    # Also ensure candidates matching key extracted dimensions / thread size / bearing base stay in pool
    if line.diameter_mm is not None or line.thread_size is not None or line.bearing_seal is not None:
        added_attr = 0
        for idx, sp in enumerate(index.product_specs):
            hit = (
                (line.diameter_mm is not None and sp.diameter_mm == str(line.diameter_mm))
                or (line.thread_size is not None and sp.thread_size == line.thread_size)
                or (sp.bearing_base is not None and sp.bearing_base in raw_text.upper())
            )
            if hit:
                pool_indices.add(idx)
                added_attr += 1
                if added_attr >= 80:
                    break

    req_brand = _detect_requested_brand(raw_text, index.brands)

    compatible: list[tuple[MatchCandidate, ConstraintEvaluation]] = []
    blocked: list[tuple[MatchCandidate, ConstraintEvaluation, bool]] = []

    for idx in sorted(pool_indices):
        cand, ev, was_code_or_alias, lexical_coherent = _score_single_candidate(
            idx=idx,
            product=index.products[idx],
            specs=index.product_specs[idx],
            doc_text=index.doc_texts[idx],
            tfidf_sim=float(sims[idx]),
            q_norm=q_norm,
            line=line,
            raw_text=raw_text,
            raw_tokens=raw_tokens,
            req_brand=req_brand,
            alias_hits=alias_hits,
        )
        if ev.blocked:
            blocked.append((cand, ev, was_code_or_alias))
        else:
            if (cand.score >= _MIN_HYBRID_SCORE and lexical_coherent) or was_code_or_alias:
                compatible.append((cand, ev))

    compatible.sort(
        key=lambda item: (
            -item[0].score,
            _CHANNEL_PRIORITY.get(item[0].match_channel, 9),
            item[0].sku,
        )
    )
    blocked.sort(
        key=lambda item: (
            0 if (item[2] and "LEADING_ZERO_SKU_MISMATCH" not in item[0].reason_codes) else 1,
            0 if ("ITEM_TYPE_MISMATCH" not in item[0].reason_codes and "FAMILY_MISMATCH" not in item[0].reason_codes) else 1,
            -item[0].score,
            item[0].sku,
        )
    )

    top_compatible = compatible[:3]
    relevant_blocked = [
        item for item in blocked if item[2] or item[0].score >= 0.35
    ][:3]

    # Build final ranked MatchCandidate list (top 3 compatible + blocked)
    final_candidates: list[MatchCandidate] = []
    rank_counter = 1
    for cand, _ in top_compatible:
        final_candidates.append(cand.model_copy(update={"rank": rank_counter}))
        rank_counter += 1
    for cand, _, _ in relevant_blocked:
        final_candidates.append(cand.model_copy(update={"rank": rank_counter}))
        rank_counter += 1

    # Collect summary missing_fields & conflicts
    top_missing = list(top_compatible[0][0].missing_fields) if top_compatible else []
    conflicts: list[str] = []
    for cand, _, _ in relevant_blocked:
        for msg in cand.block_reasons:
            if msg not in conflicts:
                conflicts.append(msg)

    has_exact_compatible_code = any(
        c.match_channel in {"exact_sku", "exact_mpn", "customer_alias"} for c, _ in top_compatible
    )
    # Only treat a blocked code/alias as overriding conflict when NO exact code/alias succeeded cleanly
    was_code_or_alias_blocked = (not has_exact_compatible_code) and any(
        was_code for _, _, was_code in relevant_blocked
    )

    # Check if multiple compatible candidates disagree on pitch when buyer omitted pitch & standard
    pitch_ambiguous = False
    if (
        len(top_compatible) > 1
        and line.pitch_mm is None
        and line.standard is None
        and not has_exact_compatible_code
    ):
        pitches = {
            comp.candidate_value
            for cand, _ in top_compatible
            for comp in cand.attribute_comparisons
            if comp.attribute == "pitch_mm" and comp.candidate_value
        }
        if len(pitches) > 1:
            pitch_ambiguous = True
            if "pitch_mm" not in top_missing:
                top_missing.append("pitch_mm")

    # Check if there is a close same-family/type spec conflict (vs exotic out-of-catalog size/alloy)
    _CORE_SIZE_MATCH_CODES = {"DIAMETER_MATCH", "LENGTH_MATCH", "DIAMETER_CONVERTED", "LENGTH_CONVERTED"}
    has_spec_conflict = was_code_or_alias_blocked or any(
        (
            set(cand.reason_codes) & _CONFLICT_REASON_CODES
            and "ITEM_TYPE_MISMATCH" not in cand.reason_codes
            and "FAMILY_MISMATCH" not in cand.reason_codes
            and (
                bool(set(cand.reason_codes) & _CORE_SIZE_MATCH_CODES)
                or any(
                    comp.attribute in {"thread_size", "bearing_series", "diameter_mm", "length_mm"}
                    and comp.status in {AttributeStatus.EXACT, AttributeStatus.CONVERTED}
                    for comp in cand.attribute_comparisons
                )
            )
        )
        for cand, _, _ in relevant_blocked
    )

    top_score = top_compatible[0][0].score if top_compatible else 0.0
    second_score = top_compatible[1][0].score if len(top_compatible) > 1 else 0.0
    score_margin = round(top_score - second_score, 4) if top_compatible else 0.0

    # Abstention State Machine
    grade_choices = re.search(
        r"\b(?:ss|aisi)\s*-?\s*(304L?|316L?)\s*(?:or|/|vs\.?)\s*(?:(?:ss|aisi)\s*-?\s*)?(304L?|316L?)\b",
        raw_text, re.IGNORECASE,
    )
    if grade_choices and grade_choices[1].upper() != grade_choices[2].upper():
        match_state = MatchState.CONFLICT
        conflicts.append("Multiple steel grades requested. Confirm one grade with the buyer.")
    elif was_code_or_alias_blocked:
        # Buyer explicitly requested a part code / approved alias whose specs conflicted!
        match_state = MatchState.CONFLICT
    elif not top_compatible:
        match_state = MatchState.CONFLICT if has_spec_conflict else MatchState.NO_MATCH
    else:
        top_cand = top_compatible[0][0]
        is_ambiguous = (len(top_compatible) > 1 and score_margin < _MIN_AMBIGUITY_MARGIN) or pitch_ambiguous
        has_blocking_missing = len(top_missing) > 0
        is_exact_channel = top_cand.match_channel in {"exact_sku", "exact_mpn", "customer_alias"}
        confident_hybrid = (
            top_cand.score >= _EXACT_HYBRID_SCORE
            and top_compatible[0][1].total_requested_attributes >= 2
            and top_compatible[0][1].matched_attribute_count == top_compatible[0][1].total_requested_attributes
        )

        if (
            not ocr_requires_confirmation
            and not is_ambiguous
            and not has_blocking_missing
            and (is_exact_channel or confident_hybrid)
        ):
            match_state = MatchState.EXACT_CANDIDATE
        else:
            match_state = MatchState.NEEDS_CONFIRMATION

    return {
        "match_state": match_state.value,
        "candidates": [c.model_dump(mode="json") for c in final_candidates],
        "missing_fields": top_missing,
        "conflicts": conflicts,
        "feature_meta": {
            "model_version": MODEL_VERSION,
            "parser_version": PARSER_VERSION,
            "query_normalized": q_norm,
            "top_score": top_score,
            "score_margin": score_margin,
            "ocr_requires_confirmation": ocr_requires_confirmation,
            "converted_pieces": top_compatible[0][0].converted_pieces if top_compatible else None,
            "unit_conversion_note": top_compatible[0][0].unit_conversion_note if top_compatible else None,
        },
    }


def match_single_line(
    line: ExtractedLineFields | dict[str, Any],
    raw_text: str,
    products: list[dict[str, Any]],
    customer_aliases: list[dict[str, Any]],
    ocr_requires_confirmation: bool = False,
) -> dict[str, Any]:
    """Match a single extracted RFQ line against catalog products and approved customer aliases."""
    parsed_line = (
        line if isinstance(line, ExtractedLineFields) else ExtractedLineFields.model_validate(line)
    )
    index = _build_catalog_index(products)
    return _match_with_index(
        line=parsed_line,
        raw_text=raw_text,
        index=index,
        customer_aliases=customer_aliases,
        ocr_requires_confirmation=ocr_requires_confirmation,
    )


def match_rfq_lines(
    lines: Sequence[dict[str, Any] | ExtractedLineDraft],
    products: list[dict[str, Any]],
    customer_aliases: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Batch-match extracted RFQ lines reusing a single TF-IDF catalog index."""
    index = _build_catalog_index(products)
    results: list[dict[str, Any]] = []
    for item in lines:
        if isinstance(item, ExtractedLineDraft):
            parsed_line = item.extracted
            raw_text = item.raw_text
            ocr_flag = item.requires_ocr_confirmation
        else:
            raw_ext = item.get("extracted") or {}
            parsed_line = (
                raw_ext
                if isinstance(raw_ext, ExtractedLineFields)
                else ExtractedLineFields.model_validate(raw_ext)
            )
            raw_text = str(item.get("raw_text") or parsed_line.description or "")
            ocr_flag = bool(item.get("requires_ocr_confirmation", False))
        results.append(
            _match_with_index(
                line=parsed_line,
                raw_text=raw_text,
                index=index,
                customer_aliases=customer_aliases,
                ocr_requires_confirmation=ocr_flag,
            )
        )
    return results
