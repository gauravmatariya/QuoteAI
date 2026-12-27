# QuoteAI — Industrial Sales Automation Workbench

Deterministic RFQ-to-Quotation workbench built for industrial distributors (fasteners, bearings, pipe fittings, and hardware). Ingests unstructured buyer emails (`.eml`/text), CSV/XLSX spreadsheets, text PDFs, and scanned images; enforces mandatory engineering specification gates *before* fuzzy ranking; computes exact `Decimal` taxes, MOQ/pack rules, and customer tier agreements server-side; and freezes versioned, customer-safe A4 PDF & XLSX quotations behind role-scoped access control and append-only audit trails.

---

## Key Capabilities & Engineering Safeguards

- **Multi-Format Source Provenance:** Extracts RFQ lines from `.eml` (stripping tracking links and reading attachments), CSV, XLSX (preserving leading-zero SKUs such as `"00128"`), text-first PDFs (`pypdf` + `pdfplumber` table coordinates), and image scans (`rapidocr-onnxruntime`). Low-confidence OCR rows (`ocr_confidence < 0.78`) or ambiguous/illegible quantities gate human confirmation before matching can commit.
- **Deterministic Spec Gates Before Ranking:** Hard constraint checks run *before* TF-IDF + RapidFuzz similarity scoring:
  - Blocks `SS 304` when `SS 316` is requested, even if an MPN or description matches closely.
  - Blocks metric dimension mismatches (`M8 x 40` vs `M8 x 50`), incompatible thread systems (`BSP` vs `NPT`), and wrong bearing seals/clearances (`2RS` vs `ZZ`, `C3`).
  - Preserves leading-zero SKUs strictly (`"00128"` ≠ `"128"`).
  - Performs traceable metric conversions (`4 cm` → `40 mm`) and unit-to-piece pack conversions (`2 boxes × 50 pcs/box = 100 pcs`) only from explicit conversions.
- **Precision `Decimal` Pricing & Commercial Policy:** Uses Python `Decimal` (`ROUND_HALF_UP`) end to end — never JavaScript/IEEE-754 floats for monetary totals. Resolves tiered Customer Price Agreements → Workspace Price Books → Catalog Standard Price (`INR` Indian grouping `₹` default, multi-currency guarded). Enforces MOQ / pack multiples, ATP stock shortage checks, minimum margin floors, and approval routing.
- **RBAC Cost Scrubbing & Tenant Isolation:** Multi-tenant scoping (`org_id`) across every MongoDB collection and private storage download. Roles (`owner`, `catalog_manager`, `sales_rep`, `approver`, `viewer`) strictly omit raw `cost`, `unit_cost_snapshot`, and `margin_pct` from `sales_rep`/`viewer` payloads and all Customer View PDF/XLSX exports.
- **Immutable Revisions & Concurrency Locks:** Optimistic `lock_version` CAS on edits and atomic state/sequence claims on issuing so concurrent requests return `409 STALE_VERSION_CONFLICT` with at most one official quote number generated. Issued snapshots store immutable PDF + XLSX blobs with SHA-256 digests; material edits fork revision `v+1` while marking prior active revisions `superseded`.
- **Spreadsheet Formula Injection Neutralization:** Text cells starting with `=`, `+`, `-`, or `@` are prefixed cleanly in XLSX exports while monetary and quantity columns stay genuine numeric spreadsheet cells.

---

## System Architecture

```mermaid
flowchart LR
  Buyer["Buyer Inputs (.eml, CSV, XLSX, PDF, Scan)"] --> Extract["Extraction & OCR Pipeline (pypdf, pdfplumber, RapidOCR)"]
  Extract --> Normalize["Spec & Unit Normalizer (Decimal, DIN/ISO/BSP/NPT)"]
  Normalize --> Gates["Mandatory Constraint Gates (Grade, Thread, Seal, Size, SKU)"]
  Gates --> Rank["Hybrid Retrieval (TF-IDF Char N-Grams + RapidFuzz + Aliases)"]
  Rank --> Workbench["RFQ Review Workbench (Clarifications, Split/Merge, Confirm)"]
  Workbench --> Pricing["Server Decimal Pricing & Policy Engine (MOQ, Tiers, Margin, GST)"]
  Pricing --> Approval["Revision State Machine (Draft -> Review/Approve -> Issue)"]
  Approval --> Exports["Immutable Customer PDF (ReportLab) & Formula-Safe XLSX"]
  Mongo[("MongoDB Replica Set")] <--> Workbench
  Mongo <--> Pricing
  Mongo <--> Approval
  Storage[("Private Object Storage (Local / Vercel Blob)")] <--> Exports
```

---

## Verified UI Walkthrough

| Public Spec-Gate Comparison (`1440×900`) | 90-Second RFQ Workbench (`1440×900`) |
|---|---|
| ![Home Spec Gate](docs/screenshots/01_home_desktop.png) | ![Sample Workbench](docs/screenshots/02_sample_workbench_desktop.png) |

| Quote Studio Live A4 & Issued Snapshot (`QAI-0001`) | Append-Only Tenant Audit Ledger |
|---|---|
| ![Issued Quote Studio](docs/screenshots/14_quote_studio_issued.png) | ![Workspace Audit Log](docs/screenshots/15_settings_audit.png) |

Additional verified responsive captures (`1366×768`, `768×1024`, `390×844` desktop & mobile workbench, `360×800`, `200%` zoom, Catalog Import Wizard, Clarification Modal) are archived under [`docs/screenshots/`](docs/screenshots/).

---

## Matching & Extraction Benchmark Summary

Evaluated against `573` synthetic industrial SKUs (`25` approved aliases, `120` held-out RFQ enquiry lines across paraphrased, unseen family, conflict traps, and out-of-catalog unanswerables — full report in [`docs/BENCHMARK.md`](docs/BENCHMARK.md)):

- **Structured Attribute Extraction (`334` labeled fields):** **100.00%** accuracy across diameter, length, pitch, grade, standard, head style, finish, thread system/size, bearing seal/clearance, part code, quantity, and unit.
- **System Comparison on Held-Out Lines:**

| System | Top-1 Acc (Answerable) | Recall@3 | Wrong Confident Selections | Unanswerable Abstention | Conflict Safety | Mean Latency |
|---|---:|---:|---:|---:|---:|---:|
| Exact-Only Baseline | 15.28% | 15.28% | 19 (15.83%) | 100.0% | 16.0% | 0.28 ms |
| Fuzzy / Lexical Baseline | 79.17% | 91.67% | 41 (34.17%) | 24.0% | 4.0% | 1.29 ms |
| **QuoteAI Hybrid + Constraint Gates** | **100.0%** | **100.0%** | **0 (0.0%)** | **100.0%** | **100.0%** | **16.03 ms** |

---

## Tech Stack

- **Backend:** Python 3.12, FastAPI, Pydantic v2, PyMongo (`AsyncMongoClient`), Argon2id (`argon2-cffi`), JWT + HttpOnly cookies + CSRF double-submit protection
- **Database:** MongoDB 8.0+ Replica Set (`rs0` for multi-document ACID catalog import, quote issuance, and atomic sequence counters)
- **Document & ML Processing:** `pypdf`, `pdfplumber`, `pypdfium2`, `rapidocr-onnxruntime`, `openpyxl`, `reportlab` (embedded `DejaVuSans*.ttf` with crisp `₹` glyph support), `rapidfuzz`, `scikit-learn` TF-IDF
- **Frontend:** React 19, TypeScript (strict), Vite, TanStack Query, TanStack Table, Inter & JetBrains Mono web fonts

---

## Local Setup & Quickstart

### Prerequisites
- Python 3.12+
- Node.js 20+
- MongoDB 8.0+ running with replica set initialized (`--replSet rs0` on `127.0.0.1:27017`)

### 1. Backend Environment & Dependencies
```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux / macOS:      source .venv/bin/activate
pip install -r requirements.txt
pip install pytest pytest-asyncio hypothesis ruff mypy
cp .env.example .env
```

### 2. Initialize Indexes & Isolated Fictional Sample Data
```bash
python -m backend.scripts.init_db
```

### 3. Build Frontend & Run App
```bash
cd frontend
npm install
npm run build
cd ..
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` in your browser, or click **Try sample RFQ** for the 90-second sandbox walkthrough without registering.

---

## Verification & Test Commands

Run static checks, backend unit/acceptance/property tests, benchmark, and frontend tests:

```bash
python -m backend.scripts.verify_all
```

Individual checks:
- **Lint & Type Check:** `python -m ruff check backend` & `python -m mypy --follow-imports=silent backend`
- **Backend Suite (`57` tests):** `python -m pytest backend/tests -v`
  - `test_golden_acceptance.py` (`30` tests): full HTTP + real MongoDB verification of scenarios 01–30
  - `test_matching_and_extraction.py` (`18` tests): spec parsing, OCR confidence gate, unit/thread/grade gates, CSV/XLSX rollback
  - `test_properties_and_security.py` (`9` tests): Hypothesis Decimal/MOQ property invariants, `413` oversized upload guard, JS/corrupt PDF guard, tier/date boundaries, issued snapshot immutability
- **Matching Benchmark:** `python backend/scripts/eval_matching.py`
- **Frontend Unit & Build:** `cd frontend && npm run lint && npm test && npm run build`
- **Playwright E2E & Visual Audit:** `node frontend/e2e/run_e2e.mjs` (captures desktop, 1366, tablet, 390/360 mobile, and 200% WCAG zoom screenshots + verifies zero console, page, 5xx, and overflow errors)

---

## Connectors & Environment Status

- **MongoDB (`MONGODB_URI`, `MONGODB_DB_NAME`):** Live required persistence layer using transactions (`rs0`). Local dev uses replica set on `127.0.0.1:27017`; production uses MongoDB Atlas.
- **Private Object Storage (`STORAGE_BACKEND`, `BLOB_READ_WRITE_TOKEN`):** Uses `local` filesystem `.local_data/storage` cleanly in local dev and Vercel Private Blob (`vercel_blob`) in production, always served through authenticated role-checked API routes.
- **Transactional Email (`RESEND_API_KEY`):** Optional. In non-production mode without an API key, verification, password-reset, and workspace invitation tokens are written to the non-prod `/api/v1/dev/outbox` helper; in production without `RESEND_API_KEY`, the UI clearly shows delivery setup required and never exposes tokens publicly.
- **ERPNext Read-Only Connector:** Built in (`erpnext` integration settings in workspace Settings). Tested live against failure/unreachable URLs (`Golden 28` confirms catalog safety & CSV backup continuity). Syncs live items/prices/stock cleanly once a real ERPNext base URL + API Key/Secret are supplied in workspace settings.

---

## Known Limitations & Tradeoffs

1. **Catalogue Scale:** TF-IDF + RapidFuzz evaluates cleanly (~16 ms/line) on 500–2,000 SKUs inside a single serverless invocation; catalogues >10,000 SKUs would need pre-filtered DB indexing by `family` and normalized thread/diameter buckets.
2. **Low-Quality Scans & Bespoke Alloys:** Handwritten annotations or low-contrast blurry scans (`ocr_confidence < 0.78`) are intentionally quarantined behind explicit human quantity confirmation rather than guessing numbers. Alloy codes outside seeded DIN/ISO/ASTM standards default to `needs_confirmation`.
3. **Vercel Serverless Payload Limits:** Vercel Functions cap individual request/response payloads at `4.5 MB` (enforced by QuoteAI's `MAX_UPLOAD_BYTES=4194304` -> `413 FILE_TOO_LARGE`). Python scientific/OCR dependencies exceed the standard `500 MB` limit cleanly under Vercel Large Functions (`VERCEL_SUPPORT_LARGE_FUNCTIONS=1`).

---

## MongoDB Backup & Recovery Runbook

1. **Logical Backup:** Run `mongodump --uri="$MONGODB_URI" --archive=quoteai_backup_$(date +%F).gz --gzip` on scheduled maintenance windows (or rely on MongoDB Atlas automated continuous snapshots in production).
2. **Restore Verification:** Restore into an isolated staging DB (`mongorestore --uri="$STAGING_URI" --archive=... --gzip`) and verify counters (`counters`), organizations (`organizations`), issued revisions (`quote_revisions`), and audit events (`audit_events`).
3. **Object Storage Sync:** Issued quotation PDFs/XLSXs store deterministic `pdf_blob_key`, `xlsx_blob_key`, and `pdf_sha256` hashes so restored database documents can verify integrity against object storage checksums.
