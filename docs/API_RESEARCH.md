# QuoteAI — External API, Runtime & Integration Research

**Last Verified:** 2026-12-27  
**Target Deployment:** Vercel (Python 3.12 FastAPI + Static Vite React SPA) + MongoDB + Private Vercel Blob

---

## 1. Platform & Runtime Limits (Vercel)

Verified against current Vercel documentation and Vercel CLI `69.10.0` on account `gauravmatariya`:

| Area | Verified Limit / Behavior | Source / Notes | Architectural Decision |
|---|---|---|---|
| **Python Runtime** | Python 3.12 / 3.13 / 3.14 on Fluid Compute | `https://vercel.com/docs/functions/runtimes/python` | Pin Python 3.12 (`pyproject.toml` / `runtime`) matching local environment |
| **Function Duration** | **300s** default & max on Hobby (Fluid Compute enabled by default) | `https://vercel.com/docs/functions/limitations` | Synchronous bounded extraction/matching + persisted job state & resume/retry endpoints |
| **Bundle Size** | **500 MB** uncompressed standard Python limit (**5 GB** via Large Functions beta, enabled by default on new projects or `VERCEL_SUPPORT_LARGE_FUNCTIONS=1`) | `https://vercel.com/docs/functions/limitations` | Measured runtime `.venv/Lib/site-packages` is **581.4 MB** uncompressed (`opencv-python` 126 MB + `scipy` 128 MB + `onnxruntime` 52 MB + `sklearn` 42 MB + `numpy` 51 MB); deploy with `VERCEL_SUPPORT_LARGE_FUNCTIONS=1` and exclude `backend/tests/**`, `fixtures/eval/**`, `frontend/**` via `vercel.json` / `.vercelignore` |
| **Request / Response Body** | **4.5 MB** cap (`413 FUNCTION_PAYLOAD_TOO_LARGE`) | `https://vercel.com/docs/functions/limitations` | Enforce 4 MB upload cap on direct API uploads (`MAX_UPLOAD_BYTES=4194304`); use signed/direct Vercel Blob path for larger assets; stream PDF/XLSX downloads |
| **Filesystem** | Ephemeral & read-only outside `/tmp` in Serverless Functions | `https://vercel.com/docs/storage` | Persist all state in MongoDB; persist uploaded documents and immutable issued PDFs in **private Vercel Blob** (`access="private"`) in production |
| **Routing & Same-Origin** | Single project with FastAPI `/api/v1/*` and Vite static `dist/` via `vercel.json` / `app.frontend()` or Services | `https://vercel.com/docs/frameworks/backend/fastapi` | Same-origin deployment (`/api/v1/*` -> FastAPI ASGI; `/*` -> Vite SPA), eliminating CORS/cookie cross-site friction |

---

## 2. Database & Storage Research (MongoDB + Vercel Blob)

### MongoDB (`pymongo` native `AsyncMongoClient`)
- **Why MongoDB:** Explicitly requested by project owner (`database mongo use karna start`).
- **Connection Pooling in Serverless:**
  - MongoDB Atlas M0 Free Tier supports **500 max concurrent connections**, **512 MB storage**, ~100 ops/sec, pauses after 30 days of zero connections (`https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/`).
  - Atlas Data API was deprecated/shut down on 2025-09-30; native driver connections are mandatory.
  - **Pattern:** Module-level singleton `AsyncMongoClient` with `maxPoolSize=4`, `minPoolSize=0`, `serverSelectionTimeoutMS=5000`, `connectTimeoutMS=10000`.
- **Financial Precision:** Python `decimal.Decimal` (`ROUND_HALF_UP`) serialized as exact decimal strings in JSON/MongoDB (never IEEE-754 floats).
- **Concurrency & Atomic Quote Numbers:**
  - `counters` collection (`find_one_and_update` `$inc`) guarantees unique tenant-scoped quote numbers (`QAI-0001`, etc.) even across concurrent tabs/retries.
  - Integer `lock_version` optimistic locking on mutable records (`409 Conflict` on stale write).
  - Multi-document ACID transactions used whenever connected to a replica set (local `rs0` and MongoDB Atlas).
- **Vercel Marketplace Status:** `vercel integration discover` (`2026-12-27`) does not auto-provision `mongodb-atlas` via CLI without interactive dashboard connection; local development uses a local replica-set `mongod`, and production requires connecting MongoDB Atlas in Vercel Dashboard or setting `MONGODB_URI`.

### Private Object Storage (Vercel Blob)
- **SDK:** `vercel` Python SDK (`vercel.blob.put_blob(..., access="private")`, `vercel.blob.stream_blob(..., access="private")`).
- **Security:** Every download streams through an authenticated FastAPI endpoint checking JWT session + tenant ownership + RBAC role permission, returning `X-Content-Type-Options: nosniff`.
- **Fallback:** `STORAGE_BACKEND=local` uses tenant-isolated disk paths under `.local_data/storage` for offline development and automated test suites.

---

## 3. Document Processing, OCR & PDF Generation

| Capability | Chosen Library | License | Why Chosen & Tradeoffs |
|---|---|---|---|
| **Text PDF & Tables** | `pypdf` + `pdfplumber` | BSD / MIT | Text-first extraction with real character/word bounding boxes (`x0, top, x1, bottom`) and line/table structure before touching OCR |
| **PDF Page Rasterization** | `pypdfium2` | Apache-2.0 / BSD-3 | Fast, zero system-binary dependency PDFium wheels for Windows & Linux; renders only pages where native text is absent/garbled |
| **Scan / Image OCR** | `rapidocr-onnxruntime` + `Pillow` | Apache-2.0 / HPND | Pure Python + ONNX Runtime (no `tesseract` OS binary required on Vercel Linux); `ImageOps.exif_transpose` corrects phone/scanner orientation; outputs text + polygon coordinates + per-line confidence |
| **Spreadsheets** | `openpyxl` + Python `csv` | MIT | Full `.xlsx`/`.csv` multi-sheet parsing and safe cell export; prevents Excel formula injection (`=`, `+`, `-`, `@`, `\t`, `\r`) |
| **Email Intake** | Python stdlib `email` | PSF | Parses `.eml` MIME parts, extracts body + safe attachments (`csv/xlsx/pdf/png/jpg`), never fetches remote tracking pixels/URLs |
| **PDF Output** | `reportlab` + embedded `DejaVuSans` | BSD / Bitstream Vera | Programmatic A4 quotation rendering, embedded TrueType fonts with `₹` (`U+20B9`), `×`, `±`, `Ø`, repeating table headers across 200+ line pages, DRAFT/SAMPLE diagonal watermarks |
| **Hybrid Matching** | `rapidfuzz` + `scikit-learn` (`TfidfVectorizer`) | MIT / BSD-3 | Deterministic normalization + exact MPN/SKU + approved customer alias + char n-gram TF-IDF + RapidFuzz + mandatory attribute constraint gates + explicit abstention |

---

## 4. ERP Connector Evaluation: Odoo vs. ERPNext

| Criterion | Odoo External API | ERPNext / Frappe REST API |
|---|---|---|
| **Protocol & Endpoints** | XML-RPC (`/xmlrpc/2/common`, `/xmlrpc/2/object`) or JSON-RPC (`/jsonrpc`); newer `/json/2` REST on Odoo 19+ | Standard HTTP/JSON REST (`/api/resource/Item`, `/api/resource/Item Price`, `/api/resource/Bin`, `/api/resource/UOM Conversion Factor`) |
| **Auth** | DB name + Username + API Key via `authenticate()` -> `uid` | Header `Authorization: token <api_key>:<api_secret>` |
| **Plan / Cost Gate** | External API **blocked** on One App Free and Standard plans (requires **Custom / Enterprise** paid tier: ~$30+/user/mo) | **100% open-source** (GNU GPLv3 / MIT Frappe) — full REST API available on self-hosted and trial instances at **$0 API fee** |
| **Pagination** | `limit` + `offset` + `order='id asc'` on `search_read` | `limit_start` + `limit_page_length` query parameters |
| **Catalogue / Price / Stock Mapping** | Split across `product.template` + `product.product` + `product.pricelist.item` + `stock.quant` (`allowed_company_ids` multi-company trap) | Clean DocTypes: `Item`, `Item Price` (`price_list`, `valid_from`, `valid_upto`), `Bin` (`actual_qty`, `projected_qty`, `warehouse`), `UOM Conversion Factor` |
| **Rate Limits & Retries** | Tier-dependent; no standard `Retry-After` on XML-RPC | Configurable Nginx/Frappe `@rate_limit`; standard HTTP 429/5xx retry with exponential backoff |
| **Decision** | **Documented / Not selected** (paid Custom plan barrier) | **Selected (Read-Only Adapter Built)** — tested against committed synthetic contract fixture (`fixtures/connectors/erpnext_contract.json`); labelled **Setup required** when live credentials are absent |

---

## 5. Authentication & Email Delivery

- **Authentication:** First-party MongoDB-backed auth using Argon2id (`argon2-cffi`), short-lived HS256 JWT access tokens in `HttpOnly`, `SameSite=Lax` cookies (+ Bearer fallback for API clients), opaque rotating refresh tokens stored hashed in MongoDB (`sessions`), CSRF double-submit protection for cookie mutations, single-use hashed email verification and password reset tokens with TTL + 60s resend cooldown, and rate limiting.
- **Google Sign-In:** Omitted unless configured with valid OAuth Client ID/Secret (per Section 04: *"Implement Google sign-in only if configured and tested... Never present a decorative sign-in button"*).
- **Transactional Email:** Optional Resend HTTP API (`RESEND_API_KEY`, free tier 3,000 emails/mo, 100/day). When unconfigured in local/test (`APP_ENV != production`), verification/reset emails write to a test-only outbox collection (`/api/v1/dev/outbox`); in production without `RESEND_API_KEY`, the UI clearly flags email delivery as `Setup required` and never exposes secrets or reset tokens in API responses.
