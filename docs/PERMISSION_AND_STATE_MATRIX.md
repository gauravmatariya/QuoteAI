# QuoteAI — Permission & State Transition Matrix

## 1. Role-Based Access Control (RBAC) Matrix

| Operation / Endpoint | `owner` | `catalog_manager` | `sales_rep` | `approver` | `viewer` | Notes |
|---|---|---|---|---|---|---|
| Workspace settings, branding, tax & approval policy | RW | R | R | R | R | Only `owner` mutates organization config |
| Members, invites, role changes, member removal | RW | - | - | - | - | Last-owner removal blocked (`409`); role change invalidates active JWT `role_version` |
| Catalogue view (non-cost fields, prices, stock) | R | RW | R | R | R | `cost` field stripped at API & serializer layer for `sales_rep` and `viewer` |
| Catalogue import, edit, price book, stock snapshot, rollback | RW | RW | - | - | - | Atomic commit with batch snapshot history |
| Customers & approved customer aliases | RW | R | RW | R | R | Cross-tenant links strictly blocked |
| RFQ intake, extraction, line edit, match confirm, clarify | RW | - | RW | R | R | Guest sample isolated (`is_sample=true`) |
| Quote create, edit draft, submit for review | RW | - | RW | R | R | Partial quote requires explicit `allow_partial` + `partial_reason` |
| Quote approve / request changes | Policy | - | - | RW | - | Solo owner self-approval gated by `approval_policy.solo_self_approve_allowed` |
| Quote issue final snapshot (`POST /issue`) | RW | - | RW* | RW | - | *Requires `approved` status unless policy permits direct issue |
| Private document / PDF / XLSX download | RW | R (docs/cat) | RW (no cost) | RW | Explicit | Requires `can_download_exports=true`; customer PDF/XLSX never include costs/notes/scores |
| Audit trail (`GET /audit`) | R | - | - | R | - | Append-only tenant-scoped audit log |
| ERPNext integration connect / sync / disconnect | RW | RW | - | - | - | Read-only sync; never mutates ERP |

## 2. Quote Revision State Machine

| From State | Event / Endpoint | Preconditions | To State | Side Effects |
|---|---|---|---|---|
| `(none)` | `POST /quotes` | At least 1 confirmed line; if unresolved lines > 0 requires `allow_partial=true` & `partial_reason` | `draft` or `review_required` | Computes exact Decimal totals, checks policy flags |
| `draft` / `changes_requested` | `PATCH /revisions/{v}` | Matching `lock_version` | `draft` / `review_required` | Recomputes totals & policy flags |
| `draft` / `review_required` / `changes_requested` | `POST /submit` | Positive quantities, valid active currency-matched prices, qty changes confirmed | `submitted` | Evaluates policy exceptions; logs audit event |
| `submitted` | `POST /approve` | Caller has `approver` or permitted `owner` role | `approved` | Binds approval record to revision `v` + `lock_version` |
| `submitted` | `POST /request-changes` | Caller has `approver` or `owner`; non-empty comment | `changes_requested` | Records reviewer comment, unlocks revision `v` |
| `approved` (or policy-clean `draft`) | `POST /issue` | Valid expiry date (`valid_until > now`), all prices active/matching currency, idempotency key checked | `issued` | Atomically assigns unique `quote_number`, freezes snapshot `v`, generates byte-for-byte PDF + XLSX |
| `issued` | `POST /accept` / `POST /decline` | Explicit buyer evidence note | `accepted` / `declined` | Terminal outcome recorded in audit log |
| `approved` / `issued` | `PATCH /revisions/{v}` (material edit) or `POST /revise` | Any price/qty/line/term change after approval | `draft` (new `v+1`) | Marks old `v` superseded on issue of `v+1`; requires fresh approval |
| `issued` / `approved` | Time > `valid_until` | Checked before issue/accept | `expired` | Blocks issue/acceptance until renewed revision |
