"""Deterministic Decimal commercial pricing engine, tier resolver, stock & margin policy."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, TypedDict

from pymongo import DESCENDING
from pymongo.asynchronous.database import AsyncDatabase


class _NormTaxComp(TypedDict):
    name: str
    rate_pct: str
    rate_dec: Decimal

from backend.app.core.decimals import fmt_money_str, fmt_qty_str, money_round, to_decimal
from backend.app.models.schemas import ApprovalPolicy

BLOCKING_FLAG_CODES = {
    "MISSING_PRICE",
    "EXPIRED_PRICE",
    "CURRENCY_MISMATCH",
    "CONFLICTING_PRICES",
    "UNIT_CONVERSION_MISSING",
    "QTY_CHANGE_UNCONFIRMED",
    "MOQ_PACK_VIOLATION",
    "PRODUCT_INACTIVE",
    "INVALID_QUANTITY",
}

_PIECE_UNIT_SYNONYMS = {"pc", "pcs", "piece", "pieces", "ea", "each", "no", "nos", "unit", "units"}
_BOX_UNIT_SYNONYMS = {"box", "boxes", "bx"}
_PACK_UNIT_SYNONYMS = {"pack", "packs", "pkt", "pkts", "pk"}
_CARTON_UNIT_SYNONYMS = {"carton", "cartons", "ctn", "ctns"}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _as_aware_utc(dt: datetime | str | None) -> datetime | None:
    if dt is None:
        return None
    if isinstance(dt, str):
        parsed = datetime.fromisoformat(dt)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _canonical_unit(unit: str | None) -> str:
    return (unit or "pcs").strip().lower()


def _unit_matches(a: str, b: str) -> bool:
    ca, cb = _canonical_unit(a), _canonical_unit(b)
    if ca == cb:
        return True
    if ca in _PIECE_UNIT_SYNONYMS and cb in _PIECE_UNIT_SYNONYMS:
        return True
    if ca in _BOX_UNIT_SYNONYMS and cb in _BOX_UNIT_SYNONYMS:
        return True
    if ca in _PACK_UNIT_SYNONYMS and cb in _PACK_UNIT_SYNONYMS:
        return True
    return bool(ca in _CARTON_UNIT_SYNONYMS and cb in _CARTON_UNIT_SYNONYMS)


def convert_quantity_to_selling_unit(
    qty: Decimal,
    requested_unit: str | None,
    product: dict[str, Any],
) -> tuple[Decimal | None, str | None]:
    """Convert requested quantity to product selling_unit using explicit Decimal unit_conversions."""
    selling_unit = str(product.get("selling_unit") or "pcs")
    req_unit = _canonical_unit(requested_unit or selling_unit)
    if _unit_matches(req_unit, selling_unit):
        return qty, None

    conversions: dict[str, Any] = product.get("unit_conversions") or {}
    for k, factor_raw in conversions.items():
        if _unit_matches(req_unit, str(k)):
            factor = to_decimal(factor_raw, field_name=f"unit_conversions[{k}]")
            if factor <= Decimal(0):
                return None, f"Invalid non-positive conversion factor for unit '{req_unit}'"
            converted = qty * factor
            return converted, f"Converted {fmt_qty_str(qty)} {req_unit} -> {fmt_qty_str(converted)} {selling_unit} (x{fmt_qty_str(factor)})"

    return None, f"No permitted unit conversion from '{req_unit}' to '{selling_unit}'"


def compute_moq_pack_suggestion(qty: Decimal, moq: Decimal, pack_multiple: Decimal) -> Decimal:
    """Compute smallest valid quantity >= max(qty, moq) that is an exact multiple of pack_multiple."""
    target = qty
    if moq > Decimal(0) and target < moq:
        target = moq
    if pack_multiple > Decimal(0):
        remainder = target % pack_multiple
        if remainder != Decimal(0):
            target = target + (pack_multiple - remainder)
    return target


def _rule_matches_product(rule: dict[str, Any], product: dict[str, Any]) -> bool:
    r_pid = rule.get("product_id")
    r_sku = rule.get("sku")
    if r_pid and str(r_pid) == str(product.get("_id")):
        return True
    return bool(r_sku is not None and str(r_sku) == str(product.get("sku")))


def _book_applies_to_customer(
    pb: dict[str, Any],
    kind: str,
    customer: dict[str, Any] | None,
) -> bool:
    if pb.get("kind") != kind:
        return False
    cust_id = str(customer["_id"]) if customer else None
    cust_pb_id = str(customer.get("price_book_id")) if customer and customer.get("price_book_id") else None
    if kind == "customer_agreement":
        return bool(cust_id and pb.get("customer_id") == cust_id)
    if kind == "price_book":
        pb_cust = pb.get("customer_id")
        if pb_cust and str(pb_cust) != cust_id:
            return False
        # If customer is explicitly assigned a price_book_id, prefer it unless book is customer-specific
        return not (cust_pb_id and str(pb.get("_id")) != cust_pb_id and pb_cust is None)
    return True


def resolve_unit_price(
    *,
    product: dict[str, Any],
    customer: dict[str, Any] | None,
    price_books: list[dict[str, Any]],
    quoted_qty: Decimal,
    quote_currency: str,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """
    Resolve unit price with precedence:
      1. Active customer_agreement
      2. Active applicable price_book
      3. Active standard price book or product.standard_price
    Returns dict with unit_price (Decimal|None), price_source, price_reference, blocked_reason, message.
    """
    now = _as_aware_utc(as_of) or _utcnow()
    target_ccy = quote_currency.strip().upper()

    if not product.get("active", True):
        return {
            "unit_price": None,
            "price_source": "blocked",
            "price_reference": None,
            "blocked_code": "PRODUCT_INACTIVE",
            "blocked_message": f"SKU {product.get('sku')} is inactive and cannot be quoted.",
        }

    for kind in ("customer_agreement", "price_book", "standard"):
        matching_books = [pb for pb in price_books if _book_applies_to_customer(pb, kind, customer)]
        if not matching_books:
            continue

        # Collect rules for this product across active vs expired/inactive windows
        in_window_candidates: list[tuple[Decimal, Decimal, str, str, str]] = []
        expired_hits: list[str] = []

        for pb in matching_books:
            if not pb.get("active", True):
                continue
            eff_from = _as_aware_utc(pb.get("effective_from"))
            eff_to = _as_aware_utc(pb.get("effective_to"))
            rules = [r for r in pb.get("rules", []) if _rule_matches_product(r, product)]
            if not rules:
                continue

            in_window = (eff_from is None or eff_from <= now) and (eff_to is None or now <= eff_to)
            if not in_window:
                expired_hits.append(str(pb.get("reference_code") or pb.get("name") or pb.get("_id")))
                continue

            # Select qualifying tiers in this book
            qualifying: list[tuple[Decimal, Decimal, str, str, str]] = []
            for r in rules:
                min_qty = to_decimal(r.get("min_qty", "0"), field_name="rule.min_qty")
                if min_qty <= quoted_qty:
                    u_price = to_decimal(r["unit_price"], field_name="rule.unit_price")
                    ccy = str(r.get("currency") or pb.get("currency") or target_ccy).strip().upper()
                    ref = str(pb.get("reference_code") or pb.get("name") or pb.get("_id"))
                    qualifying.append((min_qty, u_price, ccy, ref, str(pb.get("_id"))))

            if qualifying:
                max_min_qty = max(item[0] for item in qualifying)
                top_in_book = [item for item in qualifying if item[0] == max_min_qty]
                unique_prices = {(item[1], item[2]) for item in top_in_book}
                if len(unique_prices) > 1:
                    return {
                        "unit_price": None,
                        "price_source": kind,
                        "price_reference": top_in_book[0][3],
                        "blocked_code": "CONFLICTING_PRICES",
                        "blocked_message": (
                            f"Conflicting {kind} tier prices at min_qty {fmt_qty_str(max_min_qty)} "
                            f"for SKU {product.get('sku')}."
                        ),
                    }
                in_window_candidates.append(top_in_book[0])

        if in_window_candidates:
            highest_tier = max(c[0] for c in in_window_candidates)
            best_tier_candidates = [c for c in in_window_candidates if c[0] == highest_tier]
            distinct_price_ccy = {(c[1], c[2]) for c in best_tier_candidates}
            if len(distinct_price_ccy) > 1:
                refs = ", ".join(c[3] for c in best_tier_candidates)
                return {
                    "unit_price": None,
                    "price_source": kind,
                    "price_reference": refs,
                    "blocked_code": "CONFLICTING_PRICES",
                    "blocked_message": (
                        f"Conflicting {kind} prices across ({refs}) for SKU {product.get('sku')}."
                    ),
                }

            _, price, ccy, ref, _ = best_tier_candidates[0]
            if ccy != target_ccy:
                return {
                    "unit_price": None,
                    "price_source": kind,
                    "price_reference": ref,
                    "blocked_code": "CURRENCY_MISMATCH",
                    "blocked_message": (
                        f"Price in {ref} is {ccy} but quote currency is {target_ccy}."
                    ),
                }
            return {
                "unit_price": money_round(price),
                "price_source": kind,
                "price_reference": ref,
                "blocked_code": None,
                "blocked_message": None,
            }

        if expired_hits:
            return {
                "unit_price": None,
                "price_source": kind,
                "price_reference": ", ".join(expired_hits),
                "blocked_code": "EXPIRED_PRICE",
                "blocked_message": (
                    f"{kind.replace('_', ' ').title()} ({', '.join(expired_hits)}) for SKU "
                    f"{product.get('sku')} is expired or not yet effective."
                ),
            }

    # Tier 3 fallback: product.standard_price
    std_raw = product.get("standard_price")
    if std_raw is None or str(std_raw).strip() == "":
        return {
            "unit_price": None,
            "price_source": "missing",
            "price_reference": None,
            "blocked_code": "MISSING_PRICE",
            "blocked_message": f"No active price configured for SKU {product.get('sku')}.",
        }

    prod_ccy = str(product.get("currency") or target_ccy).strip().upper()
    if prod_ccy != target_ccy:
        return {
            "unit_price": None,
            "price_source": "standard_price",
            "price_reference": str(product.get("sku")),
            "blocked_code": "CURRENCY_MISMATCH",
            "blocked_message": (
                f"Product standard price for SKU {product.get('sku')} is {prod_ccy}, "
                f"expected {target_ccy}."
            ),
        }

    return {
        "unit_price": money_round(to_decimal(std_raw, field_name="product.standard_price")),
        "price_source": "standard_price",
        "price_reference": "Standard Catalogue Price",
        "blocked_code": None,
        "blocked_message": None,
    }


def _evaluate_stock(
    *,
    stock_snapshot: dict[str, Any] | None,
    quoted_qty: Decimal,
    stale_hours: int,
    as_of: datetime,
) -> dict[str, Any]:
    if not stock_snapshot:
        return {
            "stock_available": "0",
            "stock_shortage": fmt_qty_str(max(Decimal(0), quoted_qty)),
            "stock_location": None,
            "stock_captured_at": None,
            "stock_stale": True,
            "lead_time_days": None,
        }

    if stock_snapshot.get("available_to_promise") is not None:
        atp = to_decimal(stock_snapshot["available_to_promise"], field_name="available_to_promise")
    else:
        on_hand = to_decimal(stock_snapshot.get("on_hand", "0"), field_name="on_hand")
        reserved = to_decimal(stock_snapshot.get("reserved", "0"), field_name="reserved")
        atp = max(Decimal(0), on_hand - reserved)

    shortage = max(Decimal(0), quoted_qty - atp)
    captured = _as_aware_utc(stock_snapshot.get("captured_at"))
    is_stale = captured is None or (as_of - captured) > timedelta(hours=stale_hours)
    return {
        "stock_available": fmt_qty_str(atp),
        "stock_shortage": fmt_qty_str(shortage),
        "stock_location": stock_snapshot.get("location"),
        "stock_captured_at": captured.isoformat() if captured else None,
        "stock_stale": is_stale,
        "lead_time_days": stock_snapshot.get("lead_time_days"),
    }


def calculate_quote_pricing(
    *,
    line_inputs: list[dict[str, Any]],
    products_by_id: dict[str, dict[str, Any]],
    products_by_sku: dict[str, dict[str, Any]],
    customer: dict[str, Any] | None,
    price_books: list[dict[str, Any]],
    stock_by_product_id: dict[str, dict[str, Any]],
    quote_currency: str,
    tax_components: list[dict[str, Any]],
    charges: list[dict[str, Any]],
    approval_policy: ApprovalPolicy | dict[str, Any] | None = None,
    is_partial: bool = False,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """Compute exact Decimal quote lines, component taxes, charges, margins, and policy flags."""
    now = _as_aware_utc(as_of) or _utcnow()
    policy = (
        approval_policy
        if isinstance(approval_policy, ApprovalPolicy)
        else ApprovalPolicy(**(approval_policy or {}))
    )

    norm_tax_components: list[_NormTaxComp] = [
        {
            "name": str(tc["name"]),
            "rate_pct": fmt_money_str(to_decimal(tc["rate_pct"], field_name="tax.rate_pct")),
            "rate_dec": to_decimal(tc["rate_pct"], field_name="tax.rate_pct"),
        }
        for tc in tax_components
    ]

    priced_lines: list[dict[str, Any]] = []
    policy_flags: list[dict[str, Any]] = []
    seen_flag_keys: set[tuple[str, str]] = set()

    def _add_flag(code: str, severity: str, message: str) -> None:
        key = (code, message)
        if key not in seen_flag_keys:
            seen_flag_keys.add(key)
            policy_flags.append({"code": code, "severity": severity, "message": message})

    gross_subtotal = Decimal("0.00")
    discount_total = Decimal("0.00")
    net_subtotal = Decimal("0.00")
    tax_sums: dict[str, Decimal] = {tc["name"]: Decimal("0.00") for tc in norm_tax_components}
    tax_rates: dict[str, str] = {tc["name"]: tc["rate_pct"] for tc in norm_tax_components}

    total_known_cost = Decimal("0.00")
    all_lines_have_cost = len(line_inputs) > 0
    min_margin_threshold = to_decimal(policy.min_margin_pct, field_name="min_margin_pct")
    max_discount_threshold = to_decimal(policy.max_discount_pct, field_name="max_discount_pct")
    max_auto_total = to_decimal(policy.max_auto_quote_total, field_name="max_auto_quote_total")

    allocated: dict[str, Decimal] = {}
    for idx, item in enumerate(line_inputs, start=1):
        line_no = int(item.get("line_no") or idx)
        product = None
        if item.get("product_id") and str(item["product_id"]) in products_by_id:
            product = products_by_id[str(item["product_id"])]
        elif item.get("sku") and str(item["sku"]) in products_by_sku:
            product = products_by_sku[str(item["sku"])]

        sku = str(item.get("sku") or (product.get("sku") if product else ""))
        description = str(item.get("description") or (product.get("name") if product else sku))
        selling_unit = str(
            item.get("selling_unit") or (product.get("selling_unit") if product else "pcs")
        )

        req_qty_raw = to_decimal(item.get("requested_qty", "0"), field_name="requested_qty")
        quoted_qty_raw = to_decimal(
            item.get("quoted_qty", req_qty_raw), field_name="quoted_qty"
        )
        discount_pct = to_decimal(item.get("discount_pct", "0.00"), field_name="discount_pct")
        qty_change_confirmed = bool(item.get("qty_change_confirmed", False))

        if req_qty_raw <= Decimal(0) or quoted_qty_raw <= Decimal(0):
            _add_flag(
                "INVALID_QUANTITY",
                "blocking",
                f"Line {line_no} ({sku}): Quantity must be greater than zero.",
            )
        if discount_pct < Decimal(0) or discount_pct > Decimal(100):
            _add_flag(
                "INVALID_DISCOUNT",
                "blocking",
                f"Line {line_no} ({sku}): Discount must be between 0% and 100%.",
            )

        # Unit conversion when RFQ unit differs from selling unit
        req_unit_input = item.get("requested_unit")
        if product and req_unit_input and not _unit_matches(str(req_unit_input), selling_unit):
            converted, conv_err = convert_quantity_to_selling_unit(
                req_qty_raw, str(req_unit_input), product
            )
            if converted is None:
                _add_flag(
                    "UNIT_CONVERSION_MISSING",
                    "blocking",
                    f"Line {line_no} ({sku}): {conv_err}",
                )
            else:
                req_qty_raw = converted
                if item.get("quoted_qty") is None or (not qty_change_confirmed and quoted_qty_raw == to_decimal(item["requested_qty"])):
                    quoted_qty_raw = converted

        moq = to_decimal((product or {}).get("moq", "1"), field_name="moq")
        pack = to_decimal((product or {}).get("pack_multiple", "1"), field_name="pack_multiple")
        suggested_qty = compute_moq_pack_suggestion(quoted_qty_raw, moq, pack)
        moq_suggested_str: str | None = None

        if suggested_qty != quoted_qty_raw:
            moq_suggested_str = fmt_qty_str(suggested_qty)
            _add_flag(
                "MOQ_PACK_VIOLATION",
                "blocking",
                (
                    f"Line {line_no} ({sku}): Requested/quoted {fmt_qty_str(quoted_qty_raw)} "
                    f"{selling_unit} does not satisfy MOQ {fmt_qty_str(moq)} / pack multiple "
                    f"{fmt_qty_str(pack)}; suggested {moq_suggested_str} {selling_unit}."
                ),
            )
        elif quoted_qty_raw != req_qty_raw and not qty_change_confirmed:
            moq_suggested_str = fmt_qty_str(suggested_qty)
            _add_flag(
                "QTY_CHANGE_UNCONFIRMED",
                "blocking",
                (
                    f"Line {line_no} ({sku}): Quoted qty ({fmt_qty_str(quoted_qty_raw)}) differs "
                    f"from requested qty ({fmt_qty_str(req_qty_raw)}); explicit confirmation required."
                ),
            )

        # Price resolution (respect manual unit_price override if provided)
        override_price = item.get("unit_price")
        if override_price is not None and str(override_price).strip() != "":
            unit_price_dec: Decimal | None = money_round(
                to_decimal(override_price, field_name="unit_price")
            )
            if unit_price_dec is not None and unit_price_dec < Decimal(0):
                _add_flag(
                    "INVALID_PRICE",
                    "blocking",
                    f"Line {line_no} ({sku}): Unit price cannot be negative.",
                )
            price_source = "manual_override"
            price_reference = "Manual Override"
        elif product:
            resolved = resolve_unit_price(
                product=product,
                customer=customer,
                price_books=price_books,
                quoted_qty=quoted_qty_raw,
                quote_currency=quote_currency,
                as_of=now,
            )
            unit_price_dec = resolved["unit_price"]
            price_source = str(resolved["price_source"])
            price_reference = resolved["price_reference"]
            if resolved["blocked_code"]:
                _add_flag(
                    str(resolved["blocked_code"]),
                    "blocking",
                    f"Line {line_no} ({sku}): {resolved['blocked_message']}",
                )
        else:
            unit_price_dec = None
            price_source = "missing"
            price_reference = None
            _add_flag(
                "MISSING_PRICE",
                "blocking",
                f"Line {line_no} ({sku}): Product not found in catalog.",
            )

        effective_unit_price = unit_price_dec if unit_price_dec is not None else Decimal("0.00")
        gross = money_round(quoted_qty_raw * effective_unit_price)
        discount_amt = money_round(gross * discount_pct / Decimal(100))
        net = gross - discount_amt

        line_tax_components: list[dict[str, str]] = []
        line_tax_total = Decimal("0.00")
        for tc in norm_tax_components:
            comp_amt = money_round(net * tc["rate_dec"] / Decimal(100))
            line_tax_total += comp_amt
            tax_sums[tc["name"]] = tax_sums.get(tc["name"], Decimal("0.00")) + comp_amt
            line_tax_components.append(
                {
                    "name": tc["name"],
                    "rate_pct": tc["rate_pct"],
                    "amount": fmt_money_str(comp_amt),
                }
            )
        line_total = net + line_tax_total

        gross_subtotal += gross
        discount_total += discount_amt
        net_subtotal += net

        # Cost & margin
        cost_raw = product.get("cost") if product else item.get("unit_cost_snapshot")
        unit_cost_str: str | None = None
        margin_pct_str: str | None = None
        if cost_raw is not None and str(cost_raw).strip() != "":
            cost_dec = money_round(to_decimal(cost_raw, field_name="product.cost"))
            unit_cost_str = fmt_money_str(cost_dec)
            line_cost_total = money_round(quoted_qty_raw * cost_dec)
            total_known_cost += line_cost_total
            if net > Decimal("0.00"):
                margin_dec = money_round(Decimal(100) * (net - line_cost_total) / net)
                margin_pct_str = fmt_money_str(margin_dec)
                if margin_dec < min_margin_threshold:
                    _add_flag(
                        "LOW_MARGIN",
                        "approval_required",
                        (
                            f"Line {line_no} ({sku}): Margin is below minimum workspace "
                            "threshold; approver review required."
                        ),
                    )
            else:
                all_lines_have_cost = False
                _add_flag(
                    "ZERO_NET_AMOUNT",
                    "warning",
                    f"Line {line_no} ({sku}): Net amount is zero; margin cannot be computed.",
                )
        else:
            all_lines_have_cost = False
            _add_flag(
                "MISSING_COST",
                "warning",
                f"Line {line_no} ({sku}): Unit cost missing; margin requires review.",
            )

        if discount_pct > max_discount_threshold:
            _add_flag(
                "HIGH_DISCOUNT",
                "approval_required",
                (
                    f"Line {line_no} ({sku}): Discount {fmt_money_str(discount_pct)}% exceeds "
                    f"max auto-discount {fmt_money_str(max_discount_threshold)}%."
                ),
            )

        # Stock check
        snap = stock_by_product_id.get(str(product["_id"])) if product else None
        stock_info = _evaluate_stock(
            stock_snapshot=snap,
            quoted_qty=quoted_qty_raw,
            stale_hours=int(policy.stock_stale_hours),
            as_of=now,
        )
        # All lines for one product draw from the same available-to-promise snapshot.
        if product and snap:
            pid = str(product["_id"])
            used = allocated.get(pid, Decimal(0))
            available = max(Decimal(0), to_decimal(stock_info["stock_available"]) - used)
            stock_info["stock_available"] = fmt_qty_str(available)
            stock_info["stock_shortage"] = fmt_qty_str(max(Decimal(0), quoted_qty_raw - available))
            allocated[pid] = used + max(Decimal(0), quoted_qty_raw)
        if stock_info["stock_stale"] and policy.require_approval_on_stale_stock:
            _add_flag(
                "STALE_STOCK",
                "approval_required",
                f"Line {line_no} ({sku}): Stock snapshot is missing or older than {policy.stock_stale_hours}h.",
            )
        if to_decimal(stock_info["stock_shortage"]) > Decimal(0):
            _add_flag(
                "STOCK_SHORTAGE",
                "warning",
                (
                    f"Line {line_no} ({sku}): Available {stock_info['stock_available']} "
                    f"{selling_unit}; shortage {stock_info['stock_shortage']} {selling_unit}."
                ),
            )

        priced_lines.append(
            {
                "line_no": line_no,
                "rfq_line_id": item.get("rfq_line_id"),
                "product_id": str(product["_id"]) if product else item.get("product_id"),
                "sku": sku,
                "description": description,
                "requested_qty": fmt_qty_str(req_qty_raw),
                "quoted_qty": fmt_qty_str(quoted_qty_raw),
                "selling_unit": selling_unit,
                "moq": fmt_qty_str(moq),
                "pack_multiple": fmt_qty_str(pack),
                "unit_price": fmt_money_str(effective_unit_price),
                "price_source": price_source,
                "price_reference": price_reference,
                "gross_amount": fmt_money_str(gross),
                "discount_pct": fmt_money_str(discount_pct),
                "discount_amount": fmt_money_str(discount_amt),
                "net_amount": fmt_money_str(net),
                "tax_components": line_tax_components,
                "tax_amount": fmt_money_str(line_tax_total),
                "line_total": fmt_money_str(line_total),
                "unit_cost_snapshot": unit_cost_str,
                "margin_pct": margin_pct_str,
                "stock_available": stock_info["stock_available"],
                "stock_shortage": stock_info["stock_shortage"],
                "stock_location": stock_info["stock_location"],
                "stock_captured_at": stock_info["stock_captured_at"],
                "stock_stale": stock_info["stock_stale"],
                "lead_time_note": item.get("lead_time_note")
                or (
                    f"{stock_info['lead_time_days']} days lead time"
                    if stock_info["lead_time_days"] is not None
                    else None
                ),
                "moq_suggested_qty": moq_suggested_str,
                "qty_change_confirmed": qty_change_confirmed,
            }
        )

    # Quote-level charges + charge taxes
    priced_charges: list[dict[str, Any]] = []
    charges_total = Decimal("0.00")
    for ch in charges:
        ch_amt = money_round(to_decimal(ch.get("amount", "0.00"), field_name="charge.amount"))
        if ch_amt < Decimal(0):
            _add_flag("INVALID_CHARGE", "blocking", f"Charge '{ch.get('label')}' cannot be negative.")
        charges_total += ch_amt
        ch_tax_total = Decimal("0.00")
        if ch.get("taxable"):
            ch_tcs = ch.get("tax_components") or norm_tax_components
            for tc in ch_tcs:
                tc_name = str(tc["name"])
                tc_rate_dec = to_decimal(tc["rate_pct"], field_name="charge_tax.rate_pct")
                comp_amt = money_round(ch_amt * tc_rate_dec / Decimal(100))
                ch_tax_total += comp_amt
                tax_sums[tc_name] = tax_sums.get(tc_name, Decimal("0.00")) + comp_amt
                tax_rates.setdefault(tc_name, fmt_money_str(tc_rate_dec))
        priced_charges.append(
            {
                "label": str(ch.get("label", "Additional Charge")),
                "amount": fmt_money_str(ch_amt),
                "taxable": bool(ch.get("taxable", False)),
                "tax_amount": fmt_money_str(ch_tax_total),
            }
        )

    tax_breakdown = [
        {
            "name": name,
            "rate_pct": tax_rates.get(name, "0.00"),
            "amount": fmt_money_str(amt),
        }
        for name, amt in tax_sums.items()
    ]
    tax_total = sum(tax_sums.values(), Decimal("0.00"))
    grand_total = net_subtotal + tax_total + charges_total

    if grand_total > max_auto_total:
        _add_flag(
            "HIGH_QUOTE_TOTAL",
            "approval_required",
            f"Grand total {fmt_money_str(grand_total)} exceeds auto-quote cap {fmt_money_str(max_auto_total)}.",
        )

    if is_partial:
        _add_flag(
            "PARTIAL_QUOTE",
            "approval_required",
            "Partial quotation excludes unresolved RFQ lines and requires approver sign-off.",
        )

    quote_margin_pct: str | None = None
    if all_lines_have_cost and net_subtotal > Decimal("0.00"):
        quote_margin_pct = fmt_money_str(
            money_round(Decimal(100) * (net_subtotal - total_known_cost) / net_subtotal)
        )

    return {
        "lines": priced_lines,
        "charges": priced_charges,
        "totals": {
            "gross_subtotal": fmt_money_str(gross_subtotal),
            "discount_total": fmt_money_str(discount_total),
            "net_subtotal": fmt_money_str(net_subtotal),
            "tax_breakdown": tax_breakdown,
            "tax_total": fmt_money_str(tax_total),
            "charges_total": fmt_money_str(charges_total),
            "grand_total": fmt_money_str(grand_total),
            "margin_pct": quote_margin_pct,
        },
        "policy_flags": policy_flags,
    }


async def price_quote_from_db(
    db: AsyncDatabase[dict[str, Any]],
    *,
    org_id: str,
    customer_id: str | None,
    line_inputs: list[dict[str, Any]],
    quote_currency: str,
    tax_components: list[dict[str, Any]],
    charges: list[dict[str, Any]],
    is_partial: bool = False,
) -> dict[str, Any]:
    """Load org policy, customer, products, price books, and stock snapshots and price quote."""
    org = await db.organizations.find_one({"_id": org_id})
    policy = (org or {}).get("approval_policy") or ApprovalPolicy().model_dump()
    customer = (
        await db.customers.find_one({"org_id": org_id, "_id": customer_id})
        if customer_id
        else None
    )

    prod_ids = [str(item["product_id"]) for item in line_inputs if item.get("product_id")]
    skus = [str(item["sku"]) for item in line_inputs if item.get("sku")]
    or_clauses: list[dict[str, Any]] = []
    if prod_ids:
        or_clauses.append({"_id": {"$in": prod_ids}})
    if skus:
        or_clauses.append({"sku": {"$in": skus}})

    products = (
        await db.products.find({"org_id": org_id, "$or": or_clauses}).to_list(length=1000)
        if or_clauses
        else []
    )
    products_by_id = {str(p["_id"]): p for p in products}
    products_by_sku = {str(p["sku"]): p for p in products}

    price_books = await db.price_books.find({"org_id": org_id, "active": True}).to_list(
        length=500
    )

    all_pids = list(products_by_id.keys())
    stock_by_product_id: dict[str, dict[str, Any]] = {}
    if all_pids:
        snaps = (
            await db.stock_snapshots.find({"org_id": org_id, "product_id": {"$in": all_pids}})
            .sort("captured_at", DESCENDING)
            .to_list(length=2000)
        )
        for snap in snaps:
            pid = str(snap["product_id"])
            if pid not in stock_by_product_id:
                stock_by_product_id[pid] = snap

    return calculate_quote_pricing(
        line_inputs=line_inputs,
        products_by_id=products_by_id,
        products_by_sku=products_by_sku,
        customer=customer,
        price_books=price_books,
        stock_by_product_id=stock_by_product_id,
        quote_currency=quote_currency,
        tax_components=tax_components,
        charges=charges,
        approval_policy=policy,
        is_partial=is_partial,
    )


def scrub_cost_fields(obj: Any, *, can_view_costs: bool) -> Any:
    """Strictly omit raw product cost, unit_cost_snapshot, and margin_pct for sales_rep/viewer."""
    if can_view_costs:
        return obj
    cloned = deepcopy(obj)
    return _strip_costs_inplace(cloned)


def _strip_costs_inplace(node: Any) -> Any:
    if isinstance(node, dict):
        for key in ("cost", "unit_cost_snapshot", "margin_pct"):
            node.pop(key, None)
        for v in node.values():
            _strip_costs_inplace(v)
    elif isinstance(node, list):
        for item in node:
            _strip_costs_inplace(item)
    return node
