export type Role = "owner" | "catalog_manager" | "sales_rep" | "approver" | "viewer";

export type ProductFamily = "fastener" | "bearing" | "fitting" | "hardware";

export type MatchState =
  | "exact_candidate"
  | "needs_confirmation"
  | "conflict"
  | "no_match"
  | "confirmed"
  | "clarification_pending"
  | "excluded";

export type QuoteStatus =
  | "draft"
  | "review_required"
  | "submitted"
  | "changes_requested"
  | "approved"
  | "issued"
  | "superseded"
  | "expired"
  | "accepted"
  | "declined";

export type AttributeStatus = "exact" | "different" | "missing" | "converted";

export interface AttributeComparison {
  attribute: string;
  requested_value: string | null;
  candidate_value: string | null;
  status: AttributeStatus;
  note?: string | null;
}

export interface MatchCandidate {
  product_id: string;
  sku: string;
  mpn?: string | null;
  brand?: string | null;
  name: string;
  family: ProductFamily;
  rank: number;
  score: number;
  match_channel: string;
  blocked: boolean;
  block_reasons: string[];
  missing_fields: string[];
  reason_codes: string[];
  attribute_comparisons: AttributeComparison[];
  unit_conversion_note?: string | null;
  converted_pieces?: string | null;
  feature_contributions: Record<string, number>;
}

export interface ExtractedLineFields {
  part_code?: string | null;
  description: string;
  qty?: string | null;
  unit?: string | null;
  material?: string | null;
  grade?: string | null;
  standard?: string | null;
  dimensions_raw?: string | null;
  diameter_mm?: string | null;
  length_mm?: string | null;
  pitch_mm?: string | null;
  thread_system?: string | null;
  thread_size?: string | null;
  head_style?: string | null;
  finish?: string | null;
  bearing_suffix?: string | null;
  bearing_seal?: string | null;
  bearing_clearance?: string | null;
  notes?: string | null;
}

export interface SourceLocation {
  page?: number | null;
  sheet?: string | null;
  row?: number | null;
  cell?: string | null;
  bbox?: number[] | null;
}

export interface RfqLine {
  _id: string;
  org_id: string;
  rfq_id: string;
  line_no: number;
  raw_text: string;
  source_doc_id?: string | null;
  source_location: SourceLocation;
  extraction_method: string;
  ocr_confidence?: string | null;
  requires_ocr_confirmation: boolean;
  extracted: ExtractedLineFields;
  match_state: MatchState;
  candidates: MatchCandidate[];
  missing_fields: string[];
  conflicts: string[];
  confirmed_product_id?: string | null;
  confirmed_sku?: string | null;
  confirmed_qty?: string | null;
  confirmed_unit?: string | null;
  converted_pieces?: string | null;
  exclusion_reason?: string | null;
  stale_reason?: string | null;
  lock_version: number;
  estimated_unit_price?: string | null;
  estimated_line_total?: string | null;
  currency?: string | null;
}

export interface Rfq {
  _id: string;
  org_id: string;
  rfq_number: string;
  customer_id?: string | null;
  customer_name?: string | null;
  status: string;
  received_at: string;
  due_date?: string | null;
  required_delivery_date?: string | null;
  destination?: string | null;
  currency: string;
  buyer_notes?: string | null;
  line_count_raw: number;
  line_count_active: number;
  reviewed_count?: number;
  unresolved_count?: number;
  confirmed_subtotal?: string;
  lock_version: number;
  created_at: string;
}

export interface TaxComponentConfig {
  name: string;
  rate_pct: string;
}

export interface ApprovalPolicy {
  solo_self_approve_allowed: boolean;
  require_distinct_approver: boolean;
  min_margin_pct: string;
  max_discount_pct: string;
  max_auto_quote_total: string;
  require_approval_on_stale_stock: boolean;
  stock_stale_hours: number;
}

export interface Workspace {
  _id: string;
  name: string;
  slug: string;
  quote_prefix: string;
  default_currency: string;
  timezone: string;
  validity_days: number;
  address?: string;
  gstin?: string;
  contact_email?: string;
  contact_phone?: string;
  bank_details?: string;
  fulfilment_locations: string[];
  standard_terms: string[];
  logo_blob_key?: string | null;
  approval_policy: ApprovalPolicy;
  tax_components: TaxComponentConfig[];
  is_sample: boolean;
}

export interface AuthMeResponse {
  user: {
    id: string;
    email: string;
    full_name: string;
    email_verified: boolean;
  };
  workspace: Workspace | null;
  workspaces: Workspace[];
  roles: Role[];
  can_download_exports: boolean;
  can_view_costs: boolean;
  is_sample: boolean;
}

export interface Product {
  _id: string;
  sku: string;
  mpn?: string | null;
  brand?: string | null;
  name: string;
  description: string;
  family: ProductFamily;
  standard?: string | null;
  material?: string | null;
  grade?: string | null;
  dimensions: Record<string, unknown>;
  thread?: string | null;
  finish?: string | null;
  head_style?: string | null;
  selling_unit: string;
  unit_conversions: Record<string, string>;
  moq: string;
  pack_multiple: string;
  cost?: string | null;
  standard_price?: string | null;
  currency: string;
  active: boolean;
  available_to_promise?: string | null;
  stock_location?: string | null;
  stock_captured_at?: string | null;
}

export interface QuoteLine {
  line_no: number;
  rfq_line_id?: string | null;
  product_id?: string | null;
  sku: string;
  description: string;
  requested_qty: string;
  quoted_qty: string;
  selling_unit: string;
  unit_price: string;
  price_source: string;
  price_reference?: string | null;
  gross_amount: string;
  discount_pct: string;
  discount_amount: string;
  net_amount: string;
  tax_amount: string;
  line_total: string;
  unit_cost_snapshot?: string | null;
  margin_pct?: string | null;
  stock_available?: string | null;
  stock_shortage?: string | null;
  stock_stale?: boolean;
  moq_suggested_qty?: string | null;
  qty_change_confirmed?: boolean;
}

export interface QuoteRevision {
  _id: string;
  quote_id: string;
  version: number;
  status: QuoteStatus;
  currency: string;
  valid_until: string;
  is_partial: boolean;
  excluded_lines: Array<{ line_no: number; description: string; reason: string }>;
  lines: QuoteLine[];
  charges: Array<{ label: string; amount: string; taxable: boolean; tax_amount?: string }>;
  totals: {
    gross_subtotal: string;
    discount_total: string;
    net_subtotal: string;
    tax_breakdown: Array<{ name: string; rate_pct: string; amount: string }>;
    tax_total: string;
    charges_total: string;
    grand_total: string;
    margin_pct?: string | null;
  };
  policy_flags: Array<{ code: string; severity: string; message: string }>;
  approval_records: Array<{
    action: string;
    actor_email: string;
    comment?: string | null;
    timestamp: string;
    self_approved?: boolean;
  }>;
  customer_terms: string[];
  issued_at?: string | null;
  issued_by?: string | null;
  lock_version: number;
}

export interface QuoteRecord {
  _id: string;
  org_id: string;
  rfq_id: string;
  customer_id: string;
  customer_name?: string;
  quote_number?: string | null;
  current_version: number;
  status: QuoteStatus;
  is_sample: boolean;
  lock_version: number;
  revisions: QuoteRevision[];
  created_at?: string;
  updated_at?: string;
}

export interface DevOutboxItem {
  _id?: string;
  to_email: string;
  subject: string;
  body: string;
  token?: string;
  purpose: string;
  created_at: string;
}

export interface AuthActionResponse {
  message?: string;
  ok?: boolean;
  email_delivery_mode?: string;
  email_delivery_status?: string;
  setup_required?: boolean;
  dev_outbox?: DevOutboxItem | null;
  user?: AuthMeResponse["user"];
  workspace?: Workspace | null;
}

export interface Customer {
  _id: string;
  org_id?: string;
  customer_code: string;
  name: string;
  contact_name?: string | null;
  contact_email?: string | null;
  contact_phone?: string | null;
  bill_to: string;
  ship_to: string;
  preferred_currency: string;
  price_book_id?: string | null;
  payment_terms: string;
  delivery_terms: string;
  revision?: number;
  lock_version: number;
  created_at?: string;
}

export interface CustomerAlias {
  _id: string;
  customer_id: string;
  alias_text: string;
  alias_normalized: string;
  product_id: string;
  sku: string;
  approved: boolean;
  approved_by?: string | null;
  created_at?: string;
}

export interface PriceBookRule {
  product_id?: string | null;
  sku: string;
  min_qty: string;
  unit_price: string;
  currency?: string;
}

export interface PriceBook {
  _id: string;
  name: string;
  kind: "customer_agreement" | "price_book" | "standard";
  customer_id?: string | null;
  currency: string;
  effective_from?: string | null;
  effective_to?: string | null;
  active: boolean;
  reference_code?: string | null;
  rules: PriceBookRule[];
}

export interface StockSnapshot {
  _id?: string;
  product_id: string;
  sku: string;
  location: string;
  on_hand: string;
  reserved: string;
  available_to_promise: string;
  lead_time_days?: number | null;
  captured_at: string;
  source?: string;
}

export interface RfqDocument {
  _id: string;
  rfq_id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  source_kind: string;
  page_count?: number | null;
  extraction_status?: string;
  created_at?: string;
}

export interface RfqDetailResponse {
  rfq: Rfq;
  lines: RfqLine[];
  documents?: RfqDocument[];
  clarifications?: ClarificationRecord[];
}

export interface ClarificationQuestion {
  line_id: string;
  line_no: number;
  raw_text: string;
  reason: string;
  question: string;
}

export interface ClarificationRecord {
  _id: string;
  rfq_id: string;
  line_ids: string[];
  draft_subject: string;
  draft_body: string;
  questions: ClarificationQuestion[];
  status: "draft" | "recorded";
  reply_text?: string | null;
  reply_source?: string | null;
  reply_actor?: string | null;
  replied_at?: string | null;
  created_at: string;
  sample_suggested_reply?: string | null;
}

export interface CatalogImportPreview {
  batch_id: string;
  filename: string;
  sheets?: string[];
  selected_sheet?: string | null;
  detected_columns: string[];
  column_mapping: Record<string, string>;
  diff_summary: {
    to_create: number;
    to_update: number;
    unchanged: number;
    errors_count: number;
    duplicate_skus?: string[];
  };
  sample_rows?: Array<Record<string, unknown>>;
  errors: Array<{ row: number; field?: string; message: string }>;
}

export interface CatalogBatch {
  _id: string;
  version_num: number;
  filename: string;
  source_type: string;
  status: "preview" | "committed" | "rolled_back";
  diff_summary: {
    to_create?: number;
    to_update?: number;
    unchanged?: number;
    created?: number;
    updated?: number;
  };
  errors: Array<{ row: number; message: string }>;
  rolled_back_at?: string | null;
  created_by?: string;
  created_at: string;
}

export interface JobRecord {
  _id: string;
  job_type: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  progress: number;
  total: number;
  retry_count?: number;
  result?: Record<string, unknown> | null;
  error?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface WorkspaceMember {
  _id: string;
  user_id: string;
  email: string;
  full_name?: string;
  roles: Role[];
  status: "active" | "removed";
  can_download_exports: boolean;
  created_at?: string;
}

export interface WorkspaceInvitation {
  _id: string;
  email: string;
  roles: Role[];
  expires_at: string;
  accepted_at?: string | null;
  revoked_at?: string | null;
  dev_outbox?: DevOutboxItem | null;
}

export interface IntegrationStatus {
  provider: "erpnext" | "odoo" | string;
  status: "setup_required" | "connected" | "error";
  config_masked?: Record<string, string>;
  last_sync_at?: string | null;
  last_error?: string | null;
  note?: string | null;
}

export interface AuditEvent {
  _id: string;
  org_id: string;
  actor_id?: string | null;
  actor_email?: string | null;
  action: string;
  record_type: string;
  record_id: string;
  version?: number | null;
  details?: Record<string, unknown>;
  request_id?: string | null;
  created_at: string;
}

export interface SampleBootstrapResponse {
  workspace: Workspace;
  rfq: Rfq;
  quote?: QuoteRecord | null;
  fictional_buyer_reply: string;
  walkthrough_steps?: string[];
}
