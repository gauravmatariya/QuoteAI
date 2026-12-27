# QuoteAI — System Architecture, Typed API & State Contract

This document is the single source of truth shared across Backend, Matching/Extraction, Frontend, and QA.

---

## 1. Repository Layout & Ownership

```text
QuoteAI/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI app entrypoint + static SPA mount + Vercel export
│   │   ├── core/                    # Config, MongoDB client/indexes, security, audit, errors, storage
│   │   ├── models/                  # Pydantic v2 schemas (all monetary/qty decimals transported as strings)
│   │   ├── services/
│   │   │   ├── catalog/             # CSV/XLSX parser, column mapping, dry-run diff, atomic commit, rollback
│   │   │   ├── extraction/          # Email (.eml/text), CSV/XLSX, text-first PDF + pdfplumber + RapidOCR
│   │   │   ├── matching/            # Normalizer, unit converter, constraint gate, TF-IDF + RapidFuzz ranker
│   │   │   ├── pricing/             # Decimal pricing resolver, MOQ/pack rules, tax/margin policy engine
│   │   │   ├── quotes/              # Quote revision state machine, immutable snapshots, approval workflow
│   │   │   ├── pdf/                 # ReportLab branded A4 PDF generator (DejaVuSans embedded Unicode)
│   │   │   ├── exports/             # Safe XLSX exporter (formula-injection hardened, numeric currency)
│   │   │   ├── connectors/          # ERPNext read-only REST adapter + contract fixtures
│   │   │   └── auth/                # Registration, verification, sessions, password reset, invites, RBAC
│   │   ├── api/v1/                  # Versioned FastAPI routers
│   │   ├── seeds/                   # Fictional sample company ("Kestrel Fasteners & Hardware Pvt Ltd") + sample RFQ
│   │   └── assets/fonts/            # Licensed DejaVuSans*.ttf for PDF glyph support (₹, ×, ±, Ø)
│   ├── scripts/
│   │   ├── init_db.py               # Idempotent MongoDB index creation + sample workspace seed
│   │   └── eval_matching.py         # 500+ SKU / 120-line held-out matching & extraction benchmark
│   └── tests/                       # Unit, MongoDB integration, property tests, Golden 01-30 suite
├── frontend/                        # Vite + React 19 + TypeScript strict + TanStack Query + TanStack Table
├── fixtures/
│   ├── golden/                      # Committed fictional fixtures + expected JSON outcomes for tests 01-30
│   ├── sample/                      # 90-second public walkthrough CSV, email, scan PNG, expected quote
│   ├── connectors/                  # ERPNext API contract fixtures
│   └── eval/                        # Generated 500+ SKU synthetic catalogue & 120-line held-out RFQ eval set
├── docs/                            # API_RESEARCH.md, ARCHITECTURE_AND_CONTRACT.md, BENCHMARK.md, etc.
├── BUILD_STATUS.md
├── vercel.json
├── pyproject.toml
└── requirements.txt
```

---

## 2. MongoDB Collections & Indexes

All tenant-owned collections enforce `org_id` on every query, insert, update, and index.

1. `users`: `_id`, `email` (unique), `full_name`, `password_hash`, `email_verified`, `verified_at`, `created_at`
2. `email_tokens`: `_id`, `user_id`, `token_hash` (unique), `purpose` (`verify_email` | `reset_password`), `expires_at` (TTL), `used_at`, `created_at`
3. `sessions`: `_id`, `user_id`, `org_id` (nullable pre-onboarding), `refresh_hash` (unique), `family_id`, `revoked_at`, `expires_at` (TTL), `user_agent`, `created_at`
4. `organizations`: `_id`, `name`, `slug` (unique), `quote_prefix`, `default_currency` (`INR`), `timezone` (`Asia/Kolkata`), `validity_days`, `address`, `gstin`, `contact_email`, `contact_phone`, `bank_details`, `fulfilment_locations`, `standard_terms`, `logo_blob_key`, `approval_policy` (`solo_self_approve_allowed`, `require_distinct_approver_above_discount_pct`, `min_margin_pct`, `max_discount_pct`, `max_auto_quote_total`, `require_approval_on_stale_stock`), `tax_config`, `is_sample`, `retention_days`, `created_at`
5. `memberships`: `_id`, `org_id`, `user_id` (unique `(org_id, user_id)`), `roles` (`list[Role]`), `status` (`active` | `removed`), `role_version`, `created_at`
6. `invitations`: `_id`, `org_id`, `email`, `roles`, `token_hash` (unique), `expires_at`, `accepted_at`, `revoked_at`, `invited_by`
7. `customers`: `_id`, `org_id`, `customer_code` (unique `(org_id, customer_code)`), `name`, `contact_name`, `contact_email`, `contact_phone`, `bill_to`, `ship_to`, `preferred_currency`, `price_book_id`, `payment_terms`, `delivery_terms`, `revision`, `lock_version`, `created_at`
8. `catalog_batches`: `_id`, `org_id`, `version_num`, `filename`, `source_type`, `status` (`preview` | `committed` | `rolled_back`), `diff_summary`, `errors`, `rolled_back_at`, `created_by`, `created_at`
9. `products`: `_id`, `org_id`, `sku` (unique `(org_id, sku)` — case/leading-zero exact e.g. `"00128"` vs `"128"`), `mpn`, `brand`, `name`, `description`, `family` (`fastener` | `bearing` | `fitting` | `hardware`), `standard`, `material`, `grade`, `dimensions` (normalized dict e.g. `diameter_mm`, `length_mm`, `pitch_mm`, `nominal_size`), `thread`, `finish`, `head_style`, `selling_unit`, `unit_conversions` (`dict[str, str]` exact Decimal factors e.g. `{"box": "50"}`), `moq` (Decimal string), `pack_multiple` (Decimal string), `cost` (Decimal string, **RBAC restricted**), `standard_price` (Decimal string), `currency`, `active`, `attributes`, `catalog_version`, `lock_version`, `updated_at`
10. `customer_aliases`: `_id`, `org_id`, `customer_id`, `alias_text`, `alias_normalized`, `product_id`, `sku`, `approved`, `approved_by`, `created_at` (unique `(org_id, customer_id, alias_normalized)`)
11. `stock_snapshots`: `_id`, `org_id`, `product_id`, `sku`, `location`, `on_hand` (Decimal string), `reserved` (Decimal string), `available_to_promise` (Decimal string), `lead_time_days`, `captured_at`, `source`
12. `price_books`: `_id`, `org_id`, `name`, `kind` (`customer_agreement` | `price_book` | `standard`), `customer_id` (nullable), `currency`, `effective_from`, `effective_to`, `active`, `reference_code`, `rules` (list of `{product_id, sku, min_qty, unit_price, currency}`)
13. `rfqs`: `_id`, `org_id`, `rfq_number`, `customer_id`, `status` (`intake` | `reviewing` | `awaiting_clarification` | `ready_for_quote` | `quoted`), `received_at`, `due_date`, `required_delivery_date`, `destination`, `currency`, `buyer_notes`, `document_ids`, `content_checksums`, `line_count_raw`, `line_count_active`, `lock_version`, `created_at`
14. `documents`: `_id`, `org_id`, `rfq_id`, `filename`, `content_type`, `size_bytes`, `sha256` (indexed `(org_id, sha256)`), `storage_key`, `source_kind` (`eml` | `text` | `csv` | `xlsx` | `pdf` | `image`), `version`, `page_count`, `extraction_status`, `created_at`
15. `rfq_lines`: `_id`, `org_id`, `rfq_id`, `line_no`, `raw_text`, `source_doc_id`, `source_location` (`{page, sheet, row, cell, bbox}`), `extraction_method` (`email` | `csv` | `xlsx` | `pdf_text` | `pdf_table` | `ocr`), `ocr_confidence` (Decimal string or null), `requires_ocr_confirmation` (bool), `extracted` (`{part_code, description, qty, unit, material, grade, standard, dimensions_raw, thread_raw, head_style, finish, notes}`), `normalized_specs`, `match_state` (`exact_candidate` | `needs_confirmation` | `conflict` | `no_match` | `confirmed` | `clarification_pending` | `excluded`), `candidates` (top 3 + blocked), `missing_fields`, `conflicts`, `confirmed_product_id`, `confirmed_sku`, `confirmed_qty`, `confirmed_unit`, `converted_pieces`, `exclusion_reason`, `stale_reason`, `correction_history`, `parser_version`, `model_version`, `catalog_version`, `lock_version`
16. `clarifications`: `_id`, `org_id`, `rfq_id`, `line_ids`, `draft_subject`, `draft_body`, `questions`, `status` (`draft` | `recorded`), `reply_text`, `reply_source`, `reply_actor`, `replied_at`, `created_at`
17. `quotes`: `_id`, `org_id`, `rfq_id`, `customer_id`, `quote_number`, `current_version`, `status`, `is_sample`, `lock_version`, `created_at`, `updated_at`
18. `quote_revisions`: `_id`, `org_id`, `quote_id`, `version`, `status`, `currency`, `valid_until`, `is_partial`, `excluded_lines`, `lines` (frozen/working snapshot with `unit_price`, `gross`, `discount_pct`, `discount_amt`, `net`, `tax_components`, `total`, `unit_cost_snapshot`, `margin_pct`), `charges`, `totals` (`gross_subtotal`, `discount_total`, `net_subtotal`, `tax_breakdown`, `tax_total`, `charges_total`, `grand_total`, `margin_pct`), `policy_flags`, `approval_records`, `customer_terms`, `issued_at`, `issued_by`, `pdf_blob_key`, `pdf_sha256`, `xlsx_blob_key`, `lock_version`
19. `jobs`: `_id`, `org_id`, `job_type`, `status` (`queued` | `running` | `completed` | `failed` | `cancelled`), `idempotency_key`, `progress`, `total`, `lease_owner`, `lease_expires_at`, `retry_count`, `result`, `error`, `created_at`, `updated_at`
20. `counters`: `_id` (`{org_id}:quote:{prefix}`), `seq`
21. `idempotency_keys`: `_id`, `org_id`, `scope`, `key` (unique `(org_id, scope, key)`), `response_status`, `response_body`, `created_at`
22. `integrations`: `_id`, `org_id`, `provider` (`erpnext` | `odoo`), `status` (`setup_required` | `connected` | `error`), `config_masked`, `last_sync_at`, `last_error`
23. `audit_events`: `_id`, `org_id`, `actor_id`, `actor_email`, `action`, `record_type`, `record_id`, `version`, `details`, `request_id`, `created_at` (append-only)
24. `dev_outbox` (non-prod only): `_id`, `to_email`, `subject`, `body`, `token`, `purpose`, `created_at`

---

## 3. Quote State Machine

```text
draft ──(submit_for_review)──▶ review_required / submitted
  │                                  │
  │ (direct issue only if policy     ├──(request_changes)──▶ changes_requested ──(resubmit)──▶ submitted
  │  allows & zero policy blocks)    │
  ▼                                  ▼
approved ──(issue_quote)──▶ issued ──(accept/decline)──▶ accepted | declined
                               │
                               ├──(create_revision / material edit)──▶ superseded (old) + draft (new v+1)
                               └──(valid_until < now)──▶ expired
```

- **Immutable Issued Snapshot:** Issuing version `v` atomically generates/assigns unique `quote_number` (if first issue), freezes `quote_revisions[v]`, generates byte-for-byte Customer PDF (no watermark, no internal cost/margin/notes/scores) and stores it in private storage with SHA-256. Any subsequent price/quantity/term edit creates `v+1` in `draft` and marks `v` `superseded` only when `v+1` is issued (or keeps `v` readable in revision history).

---

## 4. Permission Matrix (`Role` -> Action)

| Action | `owner` | `catalog_manager` | `sales_rep` | `approver` | `viewer` |
|---|---|---|---|---|---|
| Manage org settings, members, invites, retention | Yes | No | No | No | No |
| Import / edit / rollback catalogue & costs | Yes | Yes | No | No | No |
| View product raw `cost` & line `unit_cost` / `margin_pct` | Yes | Yes | **No (omitted)** | Yes | **No (omitted)** |
| Create/edit customers & RFQs, confirm matches, draft clarifications | Yes | No | Yes | No | No |
| Create/edit draft quotes, submit for review | Yes | No | Yes | No | No |
| Approve / request changes on quotes | Policy* | No | No | Yes | No |
| Issue final quote | Yes | No | Yes (after approval) | Yes | No |
| Download private documents & issued PDFs/XLSX | Yes | Catalog only | Yes (no costs) | Yes | Explicit grant only |
| View audit log | Yes | No | No | Yes | No |

*Solo owner self-approval allowed ONLY when `approval_policy.solo_self_approve_allowed == true` and recorded in `audit_events`; Team mode requires an `approver` who is not the quote submitter when policy mandates two-person sign-off.*

---

## 5. Decimal & API Transport Rules

- **All money, quantities, conversions, rates, taxes, and margins are JSON strings** (e.g. `"5310.00"`, `"0.01"`, `"105"`, `"20.00"`).
- **Rounding Policy:** Standard `Decimal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)` (nearest paise for INR).
- **Standard Error Envelope:**
  ```json
  {
    "error": {
      "code": "CONFLICT | FORBIDDEN | VALIDATION_ERROR | STALE_VERSION | UNRESOLVED_LINES | ...",
      "message": "Human-readable explanation",
      "request_id": "req_...",
      "details": {}
    }
  }
  ```

---

## 6. First-Party API Endpoints (`/api/v1`)

- `GET /health`, `GET /ready`
- `POST /auth/register`, `POST /auth/verify-email`, `POST /auth/resend-verification`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `POST /auth/forgot-password`, `POST /auth/reset-password`, `GET /me`
- `POST /workspaces`, `GET /workspaces`, `PATCH /workspaces/current`, `POST /workspaces/current/logo`, `GET /workspaces/current/preview-pdf`
- `GET /members`, `POST /members/invite`, `POST /members/accept-invite`, `PATCH /members/{member_id}`, `DELETE /members/{member_id}`
- `GET /sample/bootstrap`, `POST /sample/reset` (isolated fictional sample session, zero access to member data)
- `GET /products`, `POST /products`, `PATCH /products/{id}`, `GET /products/template`
- `POST /imports/preview`, `POST /imports/commit`, `GET /imports/batches`, `POST /imports/batches/{id}/rollback`
- `GET /units`, `GET /stock`, `POST /stock/snapshot`, `GET /price-books`, `POST /price-books`
- `GET /customers`, `POST /customers`, `PATCH /customers/{id}`, `GET /customers/{id}/aliases`, `POST /customers/{id}/aliases`
- `GET /rfqs`, `POST /rfqs`, `GET /rfqs/{id}`, `POST /rfqs/{id}/documents`, `POST /rfqs/{id}/rematch`
- `PATCH /rfqs/{id}/lines/{line_id}`, `POST /rfqs/{id}/lines/split-merge`, `POST /rfqs/{id}/lines/{line_id}/confirm`, `POST /rfqs/{id}/lines/bulk-confirm`, `POST /rfqs/{id}/lines/{line_id}/exclude`
- `POST /rfqs/{id}/clarifications/draft`, `POST /rfqs/{id}/clarifications/{clarification_id}/reply`
- `GET /documents/{id}/download`, `GET /jobs/{id}`, `POST /jobs/{id}/retry`, `POST /jobs/{id}/cancel`
- `GET /quotes`, `POST /quotes`, `GET /quotes/{id}`, `PATCH /quotes/{id}/revisions/{version}`, `POST /quotes/{id}/revisions/{version}/submit`, `POST /quotes/{id}/revisions/{version}/approve`, `POST /quotes/{id}/revisions/{version}/request-changes`, `POST /quotes/{id}/revisions/{version}/issue`, `POST /quotes/{id}/revisions/{version}/accept`, `POST /quotes/{id}/revisions/{version}/decline`, `GET /quotes/{id}/revisions/{version}/preview-pdf`, `GET /quotes/{id}/revisions/{version}/download-pdf`, `GET /quotes/{id}/revisions/{version}/download-xlsx`
- `GET /integrations`, `POST /integrations/erpnext/connect`, `POST /integrations/erpnext/test`, `POST /integrations/erpnext/sync`, `DELETE /integrations/erpnext`
- `GET /audit`
