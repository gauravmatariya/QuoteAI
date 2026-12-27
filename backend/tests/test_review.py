from decimal import Decimal

from backend.app.seeds.sample_data import SAMPLE_CATALOG_ROWS
from backend.app.services.matching.engine import match_single_line
from backend.app.services.pricing.calculator import calculate_quote_pricing
from backend.app.services.quotes.workflow import buyer_reply_for_line, replace_grade_options


def test_grade_options_need_a_buyer_decision_even_on_exact_sku():
    item = dict(SAMPLE_CATALOG_ROWS[0], _id="p")
    text = f"{item['sku']} M10 x 40 SS304 or SS316"
    result = match_single_line(
        line={"description": text}, raw_text=text, products=[item], customer_aliases=[]
    )
    assert result["match_state"].lower() == "conflict"
    assert any("Multiple steel" in issue for issue in result["conflicts"])
    assert replace_grade_options(text, "Use SS316", "316").endswith("SS 316")


def test_line_specific_corrections_do_not_leak_into_other_items():
    msg = "Line 2: SS 316. For Line 3: 50 pcs/box"
    assert buyer_reply_for_line(msg, 2) == "SS 316."
    assert buyer_reply_for_line(msg, 3) == "50 pcs/box"
    assert buyer_reply_for_line(msg, 1) == ""


def test_one_stock_pool_for_repeated_sku_and_equivalent_decimal_quantities():
    item = dict(next(p for p in SAMPLE_CATALOG_ROWS if p["sku"] == "KFH-HEX-M8X40-316"), _id="p")
    row = {"sku": item["sku"], "requested_qty": "2", "quoted_qty": "2.00", "requested_unit": "box"}
    result = calculate_quote_pricing(
        line_inputs=[row, row],
        products_by_sku={item["sku"]: item},
        products_by_id={"p": item},
        stock_by_product_id={"p": {"on_hand": "160", "reserved": "10"}},
        price_books=[],
        customer=None,
        quote_currency="INR",
        tax_components=[],
        charges=[],
    )
    first, second = result["lines"]
    assert Decimal(first["quoted_qty"]) == 100
    assert Decimal(first["stock_shortage"]) == 0
    assert Decimal(second["stock_available"]) == 50
    assert Decimal(second["stock_shortage"]) == 50
    assert Decimal(result["totals"]["grand_total"]) == 3100
