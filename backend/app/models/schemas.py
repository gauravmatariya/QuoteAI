"""Typed Pydantic v2 models shared across extraction, matching, pricing, quotes, auth, and API."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field

from backend.app.core.decimals import to_decimal


def _validate_decimal_str(v: Any) -> str:
    if isinstance(v, Decimal):
        return format(v.normalize() if v != 0 else Decimal(0), "f")
    d = to_decimal(v, field_name="decimal_str")
    return str(v).strip() if isinstance(v, str) else str(d)


DecimalStr = Annotated[str, AfterValidator(_validate_decimal_str)]


class Role(str, Enum):
    OWNER = "owner"
    CATALOG_MANAGER = "catalog_manager"
    SALES_REP = "sales_rep"
    APPROVER = "approver"
    VIEWER = "viewer"


class ProductFamily(str, Enum):
    FASTENER = "fastener"
    BEARING = "bearing"
    FITTING = "fitting"
    HARDWARE = "hardware"


class MatchState(str, Enum):
    EXACT_CANDIDATE = "exact_candidate"
    NEEDS_CONFIRMATION = "needs_confirmation"
    CONFLICT = "conflict"
    NO_MATCH = "no_match"
    CONFIRMED = "confirmed"
    CLARIFICATION_PENDING = "clarification_pending"
    EXCLUDED = "excluded"


class QuoteStatus(str, Enum):
    DRAFT = "draft"
    REVIEW_REQUIRED = "review_required"
    SUBMITTED = "submitted"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"
    ISSUED = "issued"
    SUPERSEDED = "superseded"
    EXPIRED = "expired"
    ACCEPTED = "accepted"
    DECLINED = "declined"


class SourceKind(str, Enum):
    EML = "eml"
    TEXT = "text"
    CSV = "csv"
    XLSX = "xlsx"
    PDF = "pdf"
    IMAGE = "image"


class ExtractionMethod(str, Enum):
    EMAIL = "email"
    CSV = "csv"
    XLSX = "xlsx"
    PDF_TEXT = "pdf_text"
    PDF_TABLE = "pdf_table"
    OCR = "ocr"
    MANUAL = "manual"


class AttributeStatus(str, Enum):
    EXACT = "exact"
    DIFFERENT = "different"
    MISSING = "missing"
    CONVERTED = "converted"


class AttributeComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attribute: str
    requested_value: str | None = None
    candidate_value: str | None = None
    status: AttributeStatus
    note: str | None = None


class MatchCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    sku: str
    mpn: str | None = None
    brand: str | None = None
    name: str
    family: ProductFamily
    rank: int
    score: float = Field(ge=0.0, le=1.0)
    match_channel: str
    blocked: bool = False
    block_reasons: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    attribute_comparisons: list[AttributeComparison] = Field(default_factory=list)
    unit_conversion_note: str | None = None
    converted_pieces: DecimalStr | None = None
    feature_contributions: dict[str, float] = Field(default_factory=dict)


class ExtractedLineFields(BaseModel):
    model_config = ConfigDict(extra="ignore")

    part_code: str | None = None
    description: str
    qty: DecimalStr | None = None
    unit: str | None = None
    material: str | None = None
    grade: str | None = None
    standard: str | None = None
    dimensions_raw: str | None = None
    diameter_mm: DecimalStr | None = None
    length_mm: DecimalStr | None = None
    pitch_mm: DecimalStr | None = None
    thread_system: str | None = None
    thread_size: str | None = None
    head_style: str | None = None
    finish: str | None = None
    bearing_suffix: str | None = None
    bearing_seal: str | None = None
    bearing_clearance: str | None = None
    notes: str | None = None


class SourceLocation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    page: int | None = None
    sheet: str | None = None
    row: int | None = None
    cell: str | None = None
    bbox: list[float] | None = None


class ExtractedLineDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    line_no: int
    raw_text: str
    source_location: SourceLocation = Field(default_factory=SourceLocation)
    extraction_method: ExtractionMethod
    ocr_confidence: DecimalStr | None = None
    requires_ocr_confirmation: bool = False
    extracted: ExtractedLineFields
    warnings: list[str] = Field(default_factory=list)


class ApprovalPolicy(BaseModel):
    model_config = ConfigDict(extra="ignore")

    solo_self_approve_allowed: bool = True
    require_distinct_approver: bool = False
    min_margin_pct: DecimalStr = "18.00"
    max_discount_pct: DecimalStr = "10.00"
    max_auto_quote_total: DecimalStr = "250000.00"
    require_approval_on_stale_stock: bool = True
    stock_stale_hours: int = 48


class TaxComponentConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    rate_pct: DecimalStr


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    quote_prefix: str = Field(default="QAI", min_length=2, max_length=12)
    default_currency: str = Field(default="INR", min_length=3, max_length=3)
    timezone: str = Field(default="Asia/Kolkata", min_length=2, max_length=64)
    validity_days: int = Field(default=30, ge=1, le=365)


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    quote_prefix: str | None = Field(default=None, min_length=2, max_length=12)
    default_currency: str | None = None
    timezone: str | None = None
    validity_days: int | None = Field(default=None, ge=1, le=365)
    address: str | None = None
    gstin: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    bank_details: str | None = None
    fulfilment_locations: list[str] | None = None
    standard_terms: list[str] | None = None
    approval_policy: ApprovalPolicy | None = None
    tax_components: list[TaxComponentConfig] | None = None
    retention_days: int | None = Field(default=None, ge=30, le=3650)


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=120)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16)
    new_password: str = Field(min_length=8, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=16)


class MemberInviteRequest(BaseModel):
    email: EmailStr
    roles: list[Role] = Field(min_length=1)
    can_download_exports: bool = True


class MemberUpdateRequest(BaseModel):
    roles: list[Role] | None = None
    can_download_exports: bool | None = None


class CatalogProductCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=80)
    mpn: str | None = None
    brand: str | None = None
    name: str = Field(min_length=1, max_length=240)
    description: str = ""
    family: ProductFamily = ProductFamily.FASTENER
    standard: str | None = None
    material: str | None = None
    grade: str | None = None
    dimensions: dict[str, Any] = Field(default_factory=dict)
    thread: str | None = None
    finish: str | None = None
    head_style: str | None = None
    selling_unit: str = "pcs"
    unit_conversions: dict[str, DecimalStr] = Field(default_factory=dict)
    moq: DecimalStr = "1"
    pack_multiple: DecimalStr = "1"
    cost: DecimalStr | None = None
    standard_price: DecimalStr | None = None
    currency: str = "INR"
    active: bool = True
    attributes: dict[str, Any] = Field(default_factory=dict)


class CustomerCreate(BaseModel):
    customer_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    bill_to: str = ""
    ship_to: str = ""
    preferred_currency: str = "INR"
    price_book_id: str | None = None
    payment_terms: str = "Net 30 days"
    delivery_terms: str = "Ex-Works"


class RfqLineConfirmRequest(BaseModel):
    product_id: str
    confirmed_qty: DecimalStr | None = None
    confirmed_unit: str | None = None
    reason: str | None = None
    propose_customer_alias: bool = False
    lock_version: int | None = None


class RfqLineExcludeRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    lock_version: int | None = None


class RfqLineCorrectionRequest(BaseModel):
    description: str | None = None
    part_code: str | None = None
    qty: DecimalStr | None = None
    unit: str | None = None
    material: str | None = None
    grade: str | None = None
    standard: str | None = None
    dimensions_raw: str | None = None
    head_style: str | None = None
    finish: str | None = None
    ocr_confirmed: bool = False
    reason: str = Field(min_length=2, max_length=300)
    lock_version: int | None = None


class QuoteLineEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rfq_line_id: str | None = None
    product_id: str | None = None
    sku: str | None = None
    description: str | None = None
    requested_qty: DecimalStr | None = None
    quoted_qty: DecimalStr | None = None
    selling_unit: str | None = None
    unit_price: DecimalStr | None = None
    discount_pct: DecimalStr | None = None
    lead_time_note: str | None = None
    qty_change_confirmed: bool | None = None


class QuoteChargeInput(BaseModel):
    label: str
    amount: DecimalStr
    taxable: bool = False
    tax_components: list[TaxComponentConfig] = Field(default_factory=list)


class QuoteCreateRequest(BaseModel):
    rfq_id: str
    allow_partial: bool = False
    partial_reason: str | None = None
    currency: str | None = None
    discount_pct_default: DecimalStr = "0.00"
    tax_components: list[TaxComponentConfig] = Field(default_factory=list)
    charges: list[QuoteChargeInput] = Field(default_factory=list)
    customer_terms: list[str] | None = None


class QuoteRevisionUpdateRequest(BaseModel):
    lock_version: int
    lines: list[QuoteLineEdit] | None = None
    charges: list[QuoteChargeInput] | None = None
    tax_components: list[TaxComponentConfig] | None = None
    customer_terms: list[str] | None = None
    valid_until: datetime | None = None
    allow_partial: bool | None = None
    partial_reason: str | None = None
    internal_notes: str | None = None
