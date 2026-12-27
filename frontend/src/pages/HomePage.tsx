import React from "react";
import {
  ArrowRight,
  Calculator,
  CheckCircle2,
  FileSearch,
  HelpCircle,
  Lock,
  Play,
  ShieldCheck,
} from "lucide-react";
import { Link } from "../lib/router";
import { HomeComparisonCard } from "../components/HomeComparisonCard";
import { Logo } from "../components/Logo";

interface HomePageProps {
  onOpenShortcuts: () => void;
}

export const HomePage: React.FC<HomePageProps> = ({ onOpenShortcuts }) => {
  return (
    <div style={{ minHeight: "100dvh", display: "flex", flexDirection: "column" }}>
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <header className="public-header">
        <div className="public-container public-nav-inner">
          <Link to="/" style={{ textDecoration: "none", color: "var(--color-ink)" }}>
            <Logo variant="wordmark" size={32} />
          </Link>

          <nav
            aria-label="Primary navigation"
            style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}
          >
            <a href="#how-it-works" className="btn btn-ghost btn-sm desktop-only">
              Workflow
            </a>
            <a href="#security" className="btn btn-ghost btn-sm desktop-only">
              Privacy &amp; Security
            </a>
            <button
              type="button"
              className="btn btn-ghost btn-sm mobile-hide-xs"
              onClick={onOpenShortcuts}
              aria-label="Keyboard shortcuts and help"
            >
              <HelpCircle size={15} aria-hidden="true" />
              <span className="desktop-only">Help</span>
            </button>
            <Link to="/login" className="btn btn-secondary btn-sm">
              Sign in
            </Link>
            <Link to="/sample" className="btn btn-primary btn-sm">
              Try sample RFQ
            </Link>
          </nav>
        </div>
      </header>

      <main id="main-content" style={{ flex: 1 }}>
        <section className="public-container">
          <div className="hero-grid">
            <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
              <span className="badge badge-primary" style={{ alignSelf: "flex-start" }}>
                <ShieldCheck size={13} aria-hidden="true" />
                <span>Industrial RFQ-to-Quote Workbench</span>
              </span>

              <h1
                style={{
                  margin: 0,
                  fontSize: "clamp(2rem, 4vw, 2.75rem)",
                  lineHeight: 1.12,
                  letterSpacing: "-0.03em",
                  fontWeight: 750,
                  color: "var(--color-navy)",
                }}
              >
                From buyer enquiry to verified quote
              </h1>

              <p
                style={{
                  margin: 0,
                  fontSize: "1.0625rem",
                  lineHeight: 1.6,
                  color: "var(--color-ink-secondary)",
                  maxWidth: 540,
                }}
              >
                Extract line items from buyer emails, spreadsheets, PDFs, and scans. Compare every
                requested thread, material grade, standard, and pack conversion side-by-side before
                issuing a Decimal-accurate A4 quotation.
              </p>

              <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <Link to="/sample" className="btn btn-primary btn-lg">
                  <Play size={16} aria-hidden="true" />
                  <span>Try sample RFQ</span>
                </Link>
                <Link to="/register" className="btn btn-navy btn-lg">
                  <span>Create workspace</span>
                  <ArrowRight size={16} aria-hidden="true" />
                </Link>
                <Link to="/login" className="btn btn-ghost btn-lg">
                  Sign in
                </Link>
              </div>

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                  gap: 12,
                  paddingTop: 12,
                  borderTop: "1px solid var(--color-border)",
                }}
              >
                <div>
                  <div className="text-xs text-muted" style={{ fontWeight: 600 }}>
                    HARD SPEC GATES
                  </div>
                  <div className="text-sm" style={{ fontWeight: 600, marginTop: 2 }}>
                    Grade &amp; seal conflicts blocked above scores
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted" style={{ fontWeight: 600 }}>
                    EXACT DECIMAL MATH
                  </div>
                  <div className="text-sm" style={{ fontWeight: 600, marginTop: 2 }}>
                    Server-computed INR / multi-currency rounding
                  </div>
                </div>
              </div>
            </div>

            <HomeComparisonCard />
          </div>
        </section>

        {/* Factual Workflow Strip */}
        <section
          id="how-it-works"
          style={{
            background: "var(--color-surface)",
            borderTop: "1px solid var(--color-border)",
            borderBottom: "1px solid var(--color-border)",
            padding: "44px 0",
          }}
        >
          <div className="public-container">
            <h2 className="page-title" style={{ fontSize: "1.5rem", marginBottom: 8 }}>
              Built for high-stakes industrial specs
            </h2>
            <p className="text-muted" style={{ margin: "0 0 24px", maxWidth: 640 }}>
              Every match, unit conversion, clarification, and price calculation stays linked back
              to the original buyer request.
            </p>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
                gap: 16,
              }}
            >
              <div className="card card-padded">
                <div className="badge badge-primary" style={{ marginBottom: 12 }}>
                  <FileSearch size={13} aria-hidden="true" />
                  <span>1. Source Evidence</span>
                </div>
                <h3 className="section-title" style={{ marginBottom: 6 }}>
                  Multi-format intake with provenance
                </h3>
                <p className="text-sm text-muted" style={{ margin: 0 }}>
                  Ingest <code className="mono">.eml</code>, <code className="mono">.csv</code>,{" "}
                  <code className="mono">.xlsx</code>, text PDFs, and scanned tables with page,
                  sheet, cell, or bounding-box references. Low-confidence OCR rows require explicit
                  human verification before matching commits.
                </p>
              </div>

              <div className="card card-padded">
                <div className="badge badge-confirmed" style={{ marginBottom: 12 }}>
                  <CheckCircle2 size={13} aria-hidden="true" />
                  <span>2. Attribute Verification</span>
                </div>
                <h3 className="section-title" style={{ marginBottom: 6 }}>
                  Abstain rather than guess
                </h3>
                <p className="text-sm text-muted" style={{ margin: 0 }}>
                  Compare diameter, length, thread pitch, grade, standard, and box-to-piece ratios
                  cell by cell. Missing attributes trigger an editable buyer clarification draft
                  citing exact line numbers.
                </p>
              </div>

              <div className="card card-padded">
                <div className="badge badge-pending" style={{ marginBottom: 12 }}>
                  <Calculator size={13} aria-hidden="true" />
                  <span>3. Auditable Quotations</span>
                </div>
                <h3 className="section-title" style={{ marginBottom: 6 }}>
                  Immutable PDF &amp; XLSX snapshots
                </h3>
                <p className="text-sm text-muted" style={{ margin: 0 }}>
                  Adjust line discounts, MOQ confirmations, freight charges, and taxes beside a live
                  A4 Customer View preview. Issuing freezes the revision snapshot with unique numbering
                  and SHA-256 verification.
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* Privacy & Security */}
        <section id="security" style={{ padding: "44px 0" }}>
          <div className="public-container">
            <div className="card card-padded" style={{ background: "var(--color-surface)" }}>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
                  gap: 24,
                  alignItems: "start",
                }}
              >
                <div>
                  <span className="badge badge-neutral" style={{ marginBottom: 10 }}>
                    <Lock size={13} aria-hidden="true" />
                    <span>Privacy &amp; Security Architecture</span>
                  </span>
                  <h2 className="section-title" style={{ fontSize: "1.25rem", marginBottom: 8 }}>
                    Strict tenant isolation and role-scoped cost visibility
                  </h2>
                  <p className="text-sm text-muted" style={{ margin: 0 }}>
                    QuoteAI keeps every organization’s catalogue, buyer RFQs, and quote margins
                    isolated per tenant with HttpOnly session cookies, CSRF double-submit protection,
                    and append-only audit trails.
                  </p>
                </div>

                <ul
                  style={{
                    margin: 0,
                    paddingLeft: 18,
                    display: "flex",
                    flexDirection: "column",
                    gap: 8,
                    fontSize: 14,
                    color: "var(--color-ink-secondary)",
                  }}
                >
                  <li>
                    <strong>Cost &amp; margin RBAC:</strong>{" "}
                    <code className="mono">sales_rep</code> and{" "}
                    <code className="mono">viewer</code> roles never receive raw unit costs or
                    margin figures in API payloads or Customer View PDFs.
                  </li>
                  <li>
                    <strong>Isolated sample sandbox:</strong> Try the 90-second walkthrough against
                    fictional Kestrel Fasteners data with zero access to live tenant accounts.
                  </li>
                  <li>
                    <strong>Safe document downloads:</strong> Private object storage streamed behind
                    authenticated role checks with <code className="mono">nosniff</code> headers and
                    formula-safe XLSX exports.
                  </li>
                </ul>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer
        style={{
          borderTop: "1px solid var(--color-border)",
          background: "var(--color-surface)",
          padding: "20px 0",
        }}
      >
        <div
          className="public-container"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <Logo variant="monochrome" size={24} />
            <span className="text-xs text-muted">
              Deterministic industrial quoting · Precision Decimal arithmetic
            </span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <button type="button" className="btn btn-ghost btn-sm" onClick={onOpenShortcuts}>
              Keyboard shortcuts (?)
            </button>
            <Link to="/sample" className="text-xs" style={{ fontWeight: 600 }}>
              Launch Sample Walkthrough
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
};
