"""A read-only pricing example using the same price rules and exporters as saved quotes."""

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Query, Response
from pymongo.errors import PyMongoError

from backend.app.api.v1.deps import SettingsDep
from backend.app.core.db import get_database
from backend.app.core.errors import QuoteAIError

router = APIRouter(tags=["sample"])


@router.get("/availability")
async def availability(settings: SettingsDep, response: Response) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    connected = False
    if settings.database_configured:
        try:
            await get_database(settings).command("ping")
            connected = True
        except (PyMongoError, OSError):
            pass
    return {
        "workspace": connected,
        "registration": connected
        and (
            not settings.is_production
            or (bool(settings.resend_api_key) and "@example.com" not in settings.email_from)
        ),
    }


@router.get("/sample/estimate", response_model=None)
def estimate(
    boxes: int = Query(2, ge=1, le=18),
    discount: int = Query(0, ge=0, le=10),
    grade: Literal["304", "316"] = "316",
    output: Literal["json", "pdf", "xlsx"] = "json",
) -> dict[str, Any] | Response:
    from backend.app.seeds.sample_data import SAMPLE_CATALOG_ROWS
    from backend.app.services.pricing.calculator import calculate_quote_pricing

    if grade != "316":
        raise QuoteAIError(
            422, "GRADE_CONFLICT", "The buyer requested SS 316. Select SS 316 to quote this part."
        )
    sku = "KFH-HEX-M8X40-316"
    product = dict(next(row for row in SAMPLE_CATALOG_ROWS if row["sku"] == sku), _id="bolt")
    now = datetime.now(UTC)
    revision = calculate_quote_pricing(
        line_inputs=[
            {
                "sku": sku,
                "requested_qty": str(boxes),
                "requested_unit": "box",
                "discount_pct": str(discount),
            }
        ],
        products_by_sku={sku: product},
        products_by_id={"bolt": product},
        customer=None,
        price_books=[],
        stock_by_product_id={
            "bolt": {
                "on_hand": product["stock_on_hand"],
                "reserved": product["stock_reserved"],
                "captured_at": now,
                "location": "Sample warehouse",
            }
        },
        quote_currency="INR",
        tax_components=[{"name": "GST", "rate_pct": "18.00"}],
        charges=[],
    )
    if any(flag["severity"] == "blocking" for flag in revision["policy_flags"]):
        raise QuoteAIError(422, "REVIEW_REQUIRED", "Check the pack size and quantity.")
    totals = revision["totals"]
    line = revision["lines"][0]
    if output == "json":
        return {
            "sku": sku,
            "pieces": line["quoted_qty"],
            "price": line["unit_price"],
            **{
                name: totals[name]
                for name in ("gross_subtotal", "discount_total", "tax_total", "grand_total")
            },
        }
    from backend.app.services.exports.xlsx_export import generate_quote_xlsx
    from backend.app.services.pdf.generator import generate_quote_pdf

    render = generate_quote_pdf if output == "pdf" else generate_quote_xlsx
    data = render(
        workspace={"name": "Kestrel Fasteners", "is_sample": True},
        customer={"name": "Example Engineering"},
        quote={"is_sample": True, "quote_number": "SAMPLE-001", "created_at": now},
        revision={
            **revision,
            "currency": "INR",
            "customer_terms": ["Illustrative sample only. Not a commercial offer."],
        },
    )
    return Response(
        data,
        media_type="application/pdf"
        if output == "pdf"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="QuoteAI-sample-{boxes}-boxes.{output}"'
        },
    )
