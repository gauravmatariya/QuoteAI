import React, { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  AlertOctagon,
  AlertTriangle,
  Calculator,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  CopyPlus,
  Download,
  Eye,
  EyeOff,
  FileSpreadsheet,
  FileText,
  Info,
  Plus,
  Save,
  Send,
  ShieldAlert,
  Trash2,
  XCircle,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { api, apiFetchBlob, QuoteAIApiError, triggerBlobDownload } from "../lib/api";
import {
  computeLinePreviewMath,
  formatCurrency,
  formatDate,
  formatDateTime,
  formatPercent,
  roundHalfUpDecimalString,
} from "../lib/format";
import {
  canApproveQuotes,
  canEditRfqAndQuote,
  canIssueQuotes,
  queryClient,
  useMe,
  useQuoteDetail,
} from "../lib/hooks";
import { Link, useUnsavedChangesGuard } from "../lib/router";
import type { QuoteLine } from "../types/api";
import { Logo } from "../components/Logo";
import { Modal } from "../components/Modal";
import { QuoteStatusBadge } from "../components/StatusBadge";

interface QuoteStudioPageProps {
  quoteId: string;
}

const LINES_PER_PAGE = 12;

export const QuoteStudioPage: React.FC<QuoteStudioPageProps> = ({ quoteId }) => {
  const { data: me } = useMe(true);
  const { data: quote, isLoading, error: loadError, refetch } = useQuoteDetail(quoteId);

  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);
  const [linesDraft, setLinesDraft] = useState<QuoteLine[]>([]);
  const [chargesDraft, setChargesDraft] = useState<
    Array<{ label: string; amount: string; taxable: boolean }>
  >([]);
  const [termsDraft, setTermsDraft] = useState<string[]>([]);
  const [validUntilDraft, setValidUntilDraft] = useState("");
  const [internalNotesDraft, setInternalNotesDraft] = useState("");
  const [isDirty, setIsDirty] = useState(false);

  // Preview controls
  const [customerView, setCustomerView] = useState(false);
  const [previewMode, setPreviewMode] = useState<"sheet" | "pdf">("sheet");
  const [zoomPct, setZoomPct] = useState(100);
  const [previewPage, setPreviewPage] = useState(1);
  const [pdfNonce, setPdfNonce] = useState(1);

  // Modals & Alerts
  const [breakdownOpen, setBreakdownOpen] = useState(false);
  const [changesModalOpen, setChangesModalOpen] = useState(false);
  const [changesComment, setChangesComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [conflictBanner, setConflictBanner] = useState<string | null>(null);
  const [successNotice, setSuccessNotice] = useState<string | null>(null);

  useUnsavedChangesGuard(`quote-studio-${quoteId}`, isDirty);

  const activeRevision = useMemo(() => {
    if (!quote?.revisions?.length) return null;
    const targetVer = selectedVersion ?? quote.current_version;
    return (
      quote.revisions.find((r) => r.version === targetVer) ??
      quote.revisions[quote.revisions.length - 1]
    );
  }, [quote, selectedVersion]);

  useEffect(() => {
    if (quote && selectedVersion === null) {
      setSelectedVersion(quote.current_version);
    }
  }, [quote, selectedVersion]);

  useEffect(() => {
    if (!activeRevision) return;
    setLinesDraft(activeRevision.lines.map((l) => ({ ...l })));
    setChargesDraft(
      activeRevision.charges.map((c) => ({
        label: c.label,
        amount: c.amount,
        taxable: c.taxable,
      }))
    );
    setTermsDraft([...activeRevision.customer_terms]);
    setValidUntilDraft(activeRevision.valid_until ? activeRevision.valid_until.slice(0, 10) : "");
    setInternalNotesDraft("");
    setIsDirty(false);
    setPreviewPage(1);
  }, [activeRevision?._id, activeRevision?.lock_version, activeRevision?.version]);

  const workspace = me?.workspace;
  const showCosts = Boolean(me?.can_view_costs && !customerView);
  const isEditable = Boolean(
    activeRevision &&
      (activeRevision.status === "draft" || activeRevision.status === "changes_requested") &&
      canEditRfqAndQuote(me?.roles)
  );

  // Instant client-side Decimal preview math mirroring server ROUND_HALF_UP
  const taxRatesPct = useMemo(
    () => (workspace?.tax_components ?? [{ name: "GST", rate_pct: "18.00" }]).map((t) => t.rate_pct),
    [workspace?.tax_components]
  );

  const liveMath = useMemo(() => {
    const computedLines = linesDraft.map((l) => {
      const m = computeLinePreviewMath({
        qty: l.quoted_qty,
        unitPrice: l.unit_price,
        discountPct: l.discount_pct,
        taxRatesPct,
      });
      return { ...l, ...m };
    });

    if (!isDirty && activeRevision) {
      return {
        lines: computedLines,
        grossSubtotal: activeRevision.totals.gross_subtotal,
        discountTotal: activeRevision.totals.discount_total,
        netSubtotal: activeRevision.totals.net_subtotal,
        taxTotal: activeRevision.totals.tax_total,
        chargesTotal: activeRevision.totals.charges_total,
        grandTotal: activeRevision.totals.grand_total,
        taxBreakdown: activeRevision.totals.tax_breakdown,
      };
    }

    let grossSum = 0;
    let discSum = 0;
    let netSum = 0;
    let taxSum = 0;
    for (const cl of computedLines) {
      grossSum += Math.round(Number(cl.gross) * 100);
      discSum += Math.round(Number(cl.discountAmt) * 100);
      netSum += Math.round(Number(cl.net) * 100);
      taxSum += Math.round(Number(cl.taxAmt) * 100);
    }
    let chargesSum = 0;
    for (const c of chargesDraft) {
      const amtCents = Math.round(Number(roundHalfUpDecimalString(c.amount, 2)) * 100);
      chargesSum += amtCents;
      if (c.taxable) {
        for (const r of taxRatesPct) {
          taxSum += Math.round((amtCents * Number(r)) / 100);
        }
      }
    }
    const grandSum = netSum + taxSum + chargesSum;
    const fmt = (cents: number) => (cents / 100).toFixed(2);
    return {
      lines: computedLines,
      grossSubtotal: fmt(grossSum),
      discountTotal: fmt(discSum),
      netSubtotal: fmt(netSum),
      taxTotal: fmt(taxSum),
      chargesTotal: fmt(chargesSum),
      grandTotal: fmt(grandSum),
      taxBreakdown: activeRevision?.totals.tax_breakdown ?? [],
    };
  }, [linesDraft, chargesDraft, taxRatesPct, isDirty, activeRevision]);

  const unconfirmedQtyChanges = useMemo(
    () =>
      linesDraft.filter(
        (l) =>
          (l.moq_suggested_qty && l.moq_suggested_qty !== l.requested_qty && !l.qty_change_confirmed) ||
          (l.quoted_qty !== l.requested_qty && !l.qty_change_confirmed)
      ),
    [linesDraft]
  );

  const handleApiError = (err: unknown) => {
    if (err instanceof QuoteAIApiError) {
      if (err.status === 409) {
        setConflictBanner(
          `${err.message} Another session modified this quote. Reload the server revision before saving or transitioning.`
        );
      }
      setActionError(err.message);
    } else {
      setActionError("Request failed. Please try again.");
    }
  };

  const handleSaveDraft = async (): Promise<boolean> => {
    if (!quote || !activeRevision) return false;
    setActionError(null);
    setConflictBanner(null);
    setSuccessNotice(null);
    setBusy(true);
    try {
      await api.updateQuoteRevision(quote._id, activeRevision.version, {
        lock_version: activeRevision.lock_version,
        lines: linesDraft.map((l) => ({
          rfq_line_id: l.rfq_line_id,
          product_id: l.product_id,
          sku: l.sku,
          description: l.description,
          requested_qty: l.requested_qty,
          quoted_qty: l.quoted_qty,
          selling_unit: l.selling_unit,
          unit_price: l.unit_price,
          discount_pct: l.discount_pct,
          qty_change_confirmed: Boolean(l.qty_change_confirmed),
        })),
        charges: chargesDraft,
        customer_terms: termsDraft.filter((t) => t.trim().length > 0),
        valid_until: validUntilDraft ? `${validUntilDraft}T23:59:59Z` : undefined,
        internal_notes: internalNotesDraft.trim() || undefined,
      });
      await queryClient.invalidateQueries({ queryKey: ["quote", quote._id] });
      setIsDirty(false);
      setPdfNonce((n) => n + 1);
      setSuccessNotice("Draft saved with server Decimal totals.");
      return true;
    } catch (err) {
      handleApiError(err);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const runTransition = async (fn: () => Promise<unknown>, okMsg: string) => {
    if (!quote || !activeRevision) return;
    if (isDirty) {
      const saved = await handleSaveDraft();
      if (!saved) return;
    }
    setActionError(null);
    setConflictBanner(null);
    setSuccessNotice(null);
    setBusy(true);
    try {
      await fn();
      await queryClient.invalidateQueries({ queryKey: ["quote", quote._id] });
      await queryClient.invalidateQueries({ queryKey: ["quotes"] });
      setPdfNonce((n) => n + 1);
      setSuccessNotice(okMsg);
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusy(false);
    }
  };

  const handleDownload = async (kind: "pdf" | "xlsx") => {
    if (!quote || !activeRevision) return;
    setActionError(null);
    try {
      const path = `/quotes/${quote._id}/revisions/${activeRevision.version}/download-${kind}`;
      const { blob, filename } = await apiFetchBlob(path);
      const fallback = `${quote.quote_number || "Quote"}-v${activeRevision.version}.${kind}`;
      triggerBlobDownload(blob, filename || fallback);
    } catch (err) {
      handleApiError(err);
    }
  };

  if (isLoading) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="skeleton" style={{ height: 70 }} />
        <div className="studio-split">
          <div className="skeleton" style={{ height: 480 }} />
          <div className="skeleton" style={{ height: 480 }} />
        </div>
      </div>
    );
  }

  if (loadError || !quote || !activeRevision) {
    return (
      <div className="card card-padded">
        <div className="alert alert-conflict">
          <AlertCircle size={18} aria-hidden="true" />
          <div>
            {loadError instanceof Error ? loadError.message : "Quotation not found."}
          </div>
        </div>
        <div style={{ marginTop: 14 }}>
          <Link to="/quotes" className="btn btn-secondary">
            Back to Quotations
          </Link>
        </div>
      </div>
    );
  }

  const totalPages = Math.max(1, Math.ceil(linesDraft.length / LINES_PER_PAGE));
  const currentPageLines = liveMath.lines.slice(
    (previewPage - 1) * LINES_PER_PAGE,
    previewPage * LINES_PER_PAGE
  );
  const watermarkLabel = quote.is_sample
    ? "SAMPLE"
    : activeRevision.status === "issued" || activeRevision.status === "accepted"
      ? null
      : "DRAFT";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Top Studio Header */}
      <div
        className="card card-padded"
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 14,
          flexWrap: "wrap",
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <Link to="/quotes" className="text-xs text-muted">
              Quotes
            </Link>
            <span className="text-xs text-muted">/</span>
            <h1 className="page-title" style={{ fontSize: "1.375rem" }}>
              <span className="mono">
                {quote.quote_number || `Draft Quote #${quote._id.slice(-6)}`}
              </span>
            </h1>
            <QuoteStatusBadge status={activeRevision.status} />
            {quote.is_sample && (
              <span className="badge badge-pending">
                <ShieldAlert size={12} aria-hidden="true" />
                <span>SAMPLE</span>
              </span>
            )}
            {activeRevision.is_partial && (
              <span className="badge badge-pending">Partial quote</span>
            )}
          </div>
          <div
            className="text-sm text-muted"
            style={{ display: "flex", gap: 14, marginTop: 4, flexWrap: "wrap" }}
          >
            <span>
              Customer: <strong>{quote.customer_name || "Buyer"}</strong>
            </span>
            <span className="mono">
              Currency: <strong>{activeRevision.currency}</strong>
            </span>
            <span className="mono">
              Valid until: {formatDate(activeRevision.valid_until, workspace?.timezone)}
            </span>
            <Link to={`/rfqs/${quote.rfq_id}`} className="text-xs">
              View source RFQ
            </Link>
          </div>
        </div>

        {/* Version Switcher & RBAC State Actions */}
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <select
            aria-label="Quote revision version"
            className="select select-sm mono"
            style={{ width: "auto" }}
            value={activeRevision.version}
            onChange={(e) => setSelectedVersion(Number(e.target.value))}
          >
            {quote.revisions.map((r) => (
              <option key={r.version} value={r.version}>
                v{r.version} ({r.status.replace(/_/g, " ")})
              </option>
            ))}
          </select>

          {isEditable && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={busy || !isDirty}
              onClick={handleSaveDraft}
            >
              <Save size={14} aria-hidden="true" />
              {isDirty ? "Save draft*" : "Saved"}
            </button>
          )}

          {(activeRevision.status === "draft" || activeRevision.status === "changes_requested") &&
            canEditRfqAndQuote(me?.roles) && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy}
                onClick={() =>
                  runTransition(
                    () =>
                      api.submitQuoteRevision(
                        quote._id,
                        activeRevision.version,
                        activeRevision.lock_version
                      ),
                    "Quote submitted for approval."
                  )
                }
              >
                <Send size={14} aria-hidden="true" />
                Submit for review
              </button>
            )}

          {(activeRevision.status === "submitted" || activeRevision.status === "review_required") &&
            canApproveQuotes(me?.roles) && (
              <>
                <button
                  type="button"
                  className="btn btn-confirmed btn-sm"
                  disabled={busy}
                  onClick={() =>
                    runTransition(
                      () =>
                        api.approveQuoteRevision(quote._id, activeRevision.version, {
                          lock_version: activeRevision.lock_version,
                        }),
                      "Quote approved."
                    )
                  }
                >
                  <CheckCircle2 size={14} aria-hidden="true" />
                  Approve
                </button>
                <button
                  type="button"
                  className="btn btn-danger btn-sm"
                  disabled={busy}
                  onClick={() => {
                    setChangesComment("");
                    setChangesModalOpen(true);
                  }}
                >
                  <XCircle size={14} aria-hidden="true" />
                  Request changes
                </button>
              </>
            )}

          {(activeRevision.status === "approved" ||
            (activeRevision.status === "draft" && activeRevision.policy_flags.length === 0)) &&
            canIssueQuotes(me?.roles) && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={busy || unconfirmedQtyChanges.length > 0}
                title={
                  unconfirmedQtyChanges.length > 0
                    ? "Confirm all MOQ / quantity adjustments before issuing"
                    : "Freeze snapshot and assign official quote number"
                }
                onClick={() =>
                  runTransition(
                    () =>
                      api.issueQuoteRevision(
                        quote._id,
                        activeRevision.version,
                        activeRevision.lock_version
                      ),
                    "Quote issued! Immutable PDF & XLSX snapshot generated."
                  )
                }
              >
                <FileText size={14} aria-hidden="true" />
                Issue quote
              </button>
            )}

          {activeRevision.status === "issued" && canEditRfqAndQuote(me?.roles) && (
            <>
              <button
                type="button"
                className="btn btn-confirmed btn-sm"
                disabled={busy}
                onClick={() =>
                  runTransition(
                    () => api.acceptQuoteRevision(quote._id, activeRevision.version),
                    "Quote marked as accepted."
                  )
                }
              >
                Mark Accepted
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy}
                onClick={() =>
                  runTransition(
                    () => api.declineQuoteRevision(quote._id, activeRevision.version),
                    "Quote marked as declined."
                  )
                }
              >
                Declined
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy}
                onClick={async () => {
                  const updated = await api.createQuoteRevision(quote._id);
                  await queryClient.invalidateQueries({ queryKey: ["quote", quote._id] });
                  setSelectedVersion(updated.current_version);
                }}
              >
                <CopyPlus size={14} aria-hidden="true" />
                New Revision (v{quote.current_version + 1})
              </button>
            </>
          )}

          {me?.can_download_exports && (
            <>
              <button
                type="button"
                className="btn btn-navy btn-sm"
                onClick={() => handleDownload("pdf")}
              >
                <Download size={14} aria-hidden="true" />
                PDF
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => handleDownload("xlsx")}
              >
                <FileSpreadsheet size={14} aria-hidden="true" />
                XLSX
              </button>
            </>
          )}
        </div>
      </div>

      {/* Conflict / Error / Success Alerts */}
      {conflictBanner && (
        <div
          className="alert alert-conflict"
          role="alert"
          style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap" }}
        >
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <AlertOctagon size={18} aria-hidden="true" />
            <span>{conflictBanner}</span>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setConflictBanner(null);
              refetch();
            }}
          >
            Reload latest revision
          </button>
        </div>
      )}

      {actionError && !conflictBanner && (
        <div className="alert alert-conflict" role="alert">
          <AlertCircle size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>{actionError}</div>
        </div>
      )}

      {successNotice && (
        <div className="alert alert-confirmed">
          <CheckCircle2 size={16} aria-hidden="true" />
          <div>{successNotice}</div>
        </div>
      )}

      {unconfirmedQtyChanges.length > 0 && isEditable && (
        <div className="alert alert-pending">
          <AlertTriangle size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>
            <strong>Quantity adjustment confirmation required:</strong>{" "}
            {unconfirmedQtyChanges.length} line(s) differ from requested quantity due to MOQ/pack
            rules or manual edits. Check “Confirm qty” on those lines before issuing.
          </div>
        </div>
      )}

      {/* Split Studio Editor + Live A4 Preview */}
      <div className="studio-split">
        {/* LEFT: Editable Lines, Charges, Terms, Clickable Totals */}
        <div style={{ display: "flex", flexDirection: "column", gap: 16, minWidth: 0 }}>
          {activeRevision.policy_flags.length > 0 && (
            <div className="card card-padded" style={{ borderColor: "var(--color-pending-border)" }}>
              <div className="field-label" style={{ marginBottom: 8, color: "var(--color-pending)" }}>
                <ShieldAlert size={16} aria-hidden="true" />
                Approval Policy Flags
              </div>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                {activeRevision.policy_flags.map((pf, idx) => (
                  <li key={idx}>
                    <span className="mono" style={{ fontWeight: 700 }}>
                      {pf.code}
                    </span>
                    : {pf.message}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Lines Editor */}
          <div className="card" style={{ overflow: "hidden" }}>
            <div className="card-header">
              <h2 className="section-title">Quoted Line Items ({linesDraft.length})</h2>
              <span className="text-xs text-muted">
                All monetary fields calculated via server Decimal half-up rounding
              </span>
            </div>

            <div style={{ overflowX: "auto" }}>
              <table className="data-table studio-lines-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>SKU &amp; Description</th>
                    <th className="num">Quoted Qty</th>
                    <th className="num">Unit Price</th>
                    <th className="num">Disc %</th>
                    <th className="num">Line Net</th>
                    {showCosts && <th className="num">Margin</th>}
                  </tr>
                </thead>
                <tbody>
                  {liveMath.lines.map((line, idx) => {
                    const qtyChanged = line.quoted_qty !== line.requested_qty;
                    return (
                      <tr key={`${line.sku}-${line.line_no}`}>
                        <td className="mono">{line.line_no}</td>
                        <td style={{ minWidth: 120 }}>
                          <div className="mono" style={{ fontWeight: 700 }}>
                            {line.sku}
                          </div>
                          <div className="text-xs text-muted">{line.description}</div>
                          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 4 }}>
                            <span className="badge badge-neutral">{line.price_source}</span>
                            {line.stock_stale && (
                              <span className="badge badge-pending">Stale stock</span>
                            )}
                            {line.stock_shortage && Number(line.stock_shortage) > 0 && (
                              <span className="badge badge-conflict">
                                Short {line.stock_shortage}
                              </span>
                            )}
                          </div>
                          {(qtyChanged || line.moq_suggested_qty) && (
                            <label
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 6,
                                marginTop: 6,
                                fontSize: 12,
                                color: line.qty_change_confirmed
                                  ? "var(--color-confirmed)"
                                  : "var(--color-pending)",
                                fontWeight: 600,
                                cursor: isEditable ? "pointer" : "default",
                              }}
                            >
                              <input
                                type="checkbox"
                                disabled={!isEditable}
                                checked={Boolean(line.qty_change_confirmed)}
                                onChange={(e) => {
                                  const next = [...linesDraft];
                                  next[idx] = {
                                    ...next[idx],
                                    qty_change_confirmed: e.target.checked,
                                  };
                                  setLinesDraft(next);
                                  setIsDirty(true);
                                }}
                              />
                              <span>
                                Confirm qty (req {line.requested_qty}
                                {line.moq_suggested_qty
                                  ? ` · MOQ ${line.moq_suggested_qty}`
                                  : ""}
                                )
                              </span>
                            </label>
                          )}
                        </td>
                        <td className="num">
                          <div style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                            <input
                              type="text"
                              aria-label={`Line ${line.line_no} quoted quantity`}
                              disabled={!isEditable}
                              className="input input-sm mono"
                              style={{ width: 60, textAlign: "right" }}
                              value={line.quoted_qty}
                              onChange={(e) => {
                                const next = [...linesDraft];
                                next[idx] = { ...next[idx], quoted_qty: e.target.value };
                                setLinesDraft(next);
                                setIsDirty(true);
                              }}
                            />
                            <span className="text-xs text-muted">{line.selling_unit}</span>
                          </div>
                        </td>
                        <td className="num">
                          <input
                            type="text"
                            aria-label={`Line ${line.line_no} unit price`}
                            disabled={!isEditable}
                            className="input input-sm mono"
                            style={{ width: 72, textAlign: "right" }}
                            value={line.unit_price}
                            onChange={(e) => {
                              const next = [...linesDraft];
                              next[idx] = { ...next[idx], unit_price: e.target.value };
                              setLinesDraft(next);
                              setIsDirty(true);
                            }}
                          />
                        </td>
                        <td className="num">
                          <input
                            type="text"
                            aria-label={`Line ${line.line_no} discount percent`}
                            disabled={!isEditable}
                            className="input input-sm mono"
                            style={{ width: 52, textAlign: "right" }}
                            value={line.discount_pct}
                            onChange={(e) => {
                              const next = [...linesDraft];
                              next[idx] = { ...next[idx], discount_pct: e.target.value };
                              setLinesDraft(next);
                              setIsDirty(true);
                            }}
                          />
                        </td>
                        <td className="num mono" style={{ fontWeight: 700 }}>
                          {formatCurrency(
                            isDirty ? line.net : line.net_amount,
                            activeRevision.currency
                          )}
                        </td>
                        {showCosts && (
                          <td className="num mono">
                            {line.margin_pct ? formatPercent(line.margin_pct) : "—"}
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {/* Charges, Terms, Validity */}
          <div className="card card-padded" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 className="section-title">Charges &amp; Commercial Terms</h3>
              {isEditable && (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    setChargesDraft((c) => [
                      ...c,
                      { label: "Freight & Packaging", amount: "0.00", taxable: true },
                    ]);
                    setIsDirty(true);
                  }}
                >
                  <Plus size={14} aria-hidden="true" /> Add charge
                </button>
              )}
            </div>

            {chargesDraft.map((ch, idx) => (
              <div
                key={idx}
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr 120px auto auto",
                  gap: 8,
                  alignItems: "center",
                }}
              >
                <input
                  type="text"
                  disabled={!isEditable}
                  className="input input-sm"
                  value={ch.label}
                  onChange={(e) => {
                    const next = [...chargesDraft];
                    next[idx] = { ...next[idx], label: e.target.value };
                    setChargesDraft(next);
                    setIsDirty(true);
                  }}
                />
                <input
                  type="text"
                  disabled={!isEditable}
                  className="input input-sm mono"
                  style={{ textAlign: "right" }}
                  value={ch.amount}
                  onChange={(e) => {
                    const next = [...chargesDraft];
                    next[idx] = { ...next[idx], amount: e.target.value };
                    setChargesDraft(next);
                    setIsDirty(true);
                  }}
                />
                <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 12.5 }}>
                  <input
                    type="checkbox"
                    disabled={!isEditable}
                    checked={ch.taxable}
                    onChange={(e) => {
                      const next = [...chargesDraft];
                      next[idx] = { ...next[idx], taxable: e.target.checked };
                      setChargesDraft(next);
                      setIsDirty(true);
                    }}
                  />
                  <span>Taxable</span>
                </label>
                {isEditable && (
                  <button
                    type="button"
                    aria-label="Remove charge"
                    className="btn btn-ghost btn-sm"
                    onClick={() => {
                      setChargesDraft((c) => c.filter((_, i) => i !== idx));
                      setIsDirty(true);
                    }}
                  >
                    <Trash2 size={14} />
                  </button>
                )}
              </div>
            ))}

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                gap: 12,
              }}
            >
              <label className="field">
                <span className="field-label text-xs">Quote Valid Until</span>
                <input
                  type="date"
                  disabled={!isEditable}
                  className="input input-sm"
                  value={validUntilDraft}
                  onChange={(e) => {
                    setValidUntilDraft(e.target.value);
                    setIsDirty(true);
                  }}
                />
              </label>
              {!customerView && (
                <label className="field">
                  <span className="field-label text-xs">Internal Review Notes (Hidden on PDF)</span>
                  <input
                    type="text"
                    disabled={!isEditable}
                    className="input input-sm"
                    placeholder="Approval justification or freight notes"
                    value={internalNotesDraft}
                    onChange={(e) => {
                      setInternalNotesDraft(e.target.value);
                      setIsDirty(true);
                    }}
                  />
                </label>
              )}
            </div>

            <label className="field">
              <span className="field-label text-xs">Customer Terms (one per line)</span>
              <textarea
                className="textarea"
                rows={3}
                disabled={!isEditable}
                value={termsDraft.join("\n")}
                onChange={(e) => {
                  setTermsDraft(e.target.value.split("\n"));
                  setIsDirty(true);
                }}
              />
            </label>
          </div>

          {/* Clickable Totals Summary Card */}
          <button
            type="button"
            onClick={() => setBreakdownOpen(true)}
            className="card card-padded"
            data-testid="quote-totals-breakdown-trigger"
            style={{
              textAlign: "left",
              cursor: "pointer",
              borderColor: "var(--color-primary-border)",
              background: "var(--color-surface)",
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  fontWeight: 700,
                  color: "var(--color-primary)",
                  fontSize: 13.5,
                }}
              >
                <Calculator size={16} aria-hidden="true" />
                Click to inspect Decimal Calculation Breakdown
              </span>
              {showCosts && activeRevision.totals.margin_pct && (
                <span className="badge badge-confirmed mono">
                  Est. Margin: {formatPercent(activeRevision.totals.margin_pct)}
                </span>
              )}
            </div>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(125px, 1fr))",
                gap: 10,
                paddingTop: 6,
              }}
            >
              <div>
                <div className="text-xs text-muted">Gross</div>
                <div className="mono" style={{ fontWeight: 600 }}>
                  {formatCurrency(liveMath.grossSubtotal, activeRevision.currency)}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted">Discount</div>
                <div className="mono" style={{ fontWeight: 600 }}>
                  -{formatCurrency(liveMath.discountTotal, activeRevision.currency)}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted">Net Subtotal</div>
                <div className="mono" style={{ fontWeight: 600 }}>
                  {formatCurrency(liveMath.netSubtotal, activeRevision.currency)}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted">Taxes &amp; Charges</div>
                <div className="mono" style={{ fontWeight: 600 }}>
                  {formatCurrency(
                    (
                      Number(liveMath.taxTotal) + Number(liveMath.chargesTotal)
                    ).toFixed(2),
                    activeRevision.currency
                  )}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted">Grand Total</div>
                <div className="mono" style={{ fontWeight: 800, fontSize: 16, color: "var(--color-navy)" }}>
                  {formatCurrency(liveMath.grandTotal, activeRevision.currency)}
                </div>
              </div>
            </div>
          </button>

          {/* Approval Audit Trail */}
          {activeRevision.approval_records.length > 0 && (
            <div className="card card-padded">
              <h3 className="section-title" style={{ marginBottom: 8 }}>
                Approval &amp; Revision History
              </h3>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {activeRevision.approval_records.map((rec, i) => (
                  <div
                    key={i}
                    className="text-xs"
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      gap: 8,
                      padding: "6px 8px",
                      background: "var(--color-canvas)",
                      borderRadius: 6,
                    }}
                  >
                    <span>
                      <strong className="mono">{rec.action}</strong> by {rec.actor_email}
                      {rec.self_approved ? " (solo self-approved)" : ""}
                      {rec.comment ? ` — "${rec.comment}"` : ""}
                    </span>
                    <span className="mono text-muted">
                      {formatDateTime(rec.timestamp, workspace?.timezone)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* RIGHT: Live A4 Print / PDF Preview */}
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div
            className="card"
            style={{
              padding: "10px 14px",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 8,
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <button
                type="button"
                className={`btn btn-sm ${previewMode === "sheet" ? "btn-navy" : "btn-ghost"}`}
                onClick={() => setPreviewMode("sheet")}
              >
                Live A4
              </button>
              <button
                type="button"
                className={`btn btn-sm ${previewMode === "pdf" ? "btn-navy" : "btn-ghost"}`}
                onClick={() => setPreviewMode("pdf")}
              >
                Server PDF
              </button>

              <button
                type="button"
                className={`btn btn-sm ${customerView ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setCustomerView((v) => !v)}
                aria-pressed={customerView}
                data-testid="customer-view-toggle"
              >
                {customerView ? <Eye size={14} /> : <EyeOff size={14} />}
                Customer View
              </button>
            </div>

            {previewMode === "sheet" && (
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  aria-label="Zoom out"
                  onClick={() => setZoomPct((z) => Math.max(70, z - 15))}
                >
                  <ZoomOut size={14} />
                </button>
                <span className="mono text-xs">{zoomPct}%</span>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  aria-label="Zoom in"
                  onClick={() => setZoomPct((z) => Math.min(130, z + 15))}
                >
                  <ZoomIn size={14} />
                </button>

                {totalPages > 1 && (
                  <div style={{ display: "inline-flex", alignItems: "center", gap: 4, marginLeft: 6 }}>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={previewPage <= 1}
                      onClick={() => setPreviewPage((p) => p - 1)}
                      aria-label="Previous preview page"
                    >
                      <ChevronLeft size={14} />
                    </button>
                    <span className="mono text-xs">
                      {previewPage}/{totalPages}
                    </span>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={previewPage >= totalPages}
                      onClick={() => setPreviewPage((p) => p + 1)}
                      aria-label="Next preview page"
                    >
                      <ChevronRight size={14} />
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>

          {previewMode === "pdf" ? (
            <div className="a4-sheet-frame" style={{ padding: 0, height: 680 }}>
              <iframe
                key={pdfNonce}
                title="Quotation PDF Preview"
                src={`${api.quotePreviewPdfUrl(
                  quote._id,
                  activeRevision.version,
                  customerView
                )}&t=${pdfNonce}`}
                style={{ width: "100%", height: "100%", border: "none", borderRadius: "var(--radius-lg)" }}
              />
            </div>
          ) : (
            <div className="a4-sheet-frame">
              <div
                className="a4-paper"
                style={{
                  transform: `scale(${zoomPct / 100})`,
                  marginBottom: zoomPct > 100 ? 120 : 0,
                }}
              >
                {watermarkLabel && <div className="a4-watermark">{watermarkLabel}</div>}

                {/* Letterhead */}
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "flex-start",
                    borderBottom: "2px solid var(--color-navy)",
                    paddingBottom: 14,
                    marginBottom: 16,
                    gap: 12,
                  }}
                >
                  <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
                    <Logo variant="mark" size={38} />
                    <div>
                      <div style={{ fontWeight: 750, fontSize: 16 }}>
                        {workspace?.name || "Seller Organization"}
                      </div>
                      <div className="text-xs text-muted">{workspace?.address || ""}</div>
                      <div className="text-xs mono text-muted">
                        {workspace?.gstin ? `GSTIN: ${workspace.gstin}` : ""}
                        {workspace?.contact_email ? ` · ${workspace.contact_email}` : ""}
                      </div>
                    </div>
                  </div>
                  <div style={{ textAlign: "right" }}>
                    <div style={{ fontWeight: 800, fontSize: 15, letterSpacing: "0.04em" }}>
                      QUOTATION
                    </div>
                    <div className="mono text-xs" style={{ fontWeight: 700, marginTop: 3 }}>
                      {quote.quote_number || `DRAFT v${activeRevision.version}`}
                    </div>
                    <div className="text-xs text-muted mono">
                      Valid until: {validUntilDraft || "—"}
                    </div>
                  </div>
                </div>

                {/* Buyer Block */}
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    marginBottom: 14,
                    fontSize: 12.5,
                  }}
                >
                  <div>
                    <div className="text-xs text-muted" style={{ fontWeight: 700 }}>
                      PREPARED FOR
                    </div>
                    <div style={{ fontWeight: 700 }}>{quote.customer_name || "Buyer"}</div>
                  </div>
                  <div style={{ textAlign: "right" }}>
                    <div className="text-xs text-muted" style={{ fontWeight: 700 }}>
                      CURRENCY
                    </div>
                    <div className="mono" style={{ fontWeight: 700 }}>
                      {activeRevision.currency}
                    </div>
                  </div>
                </div>

                {/* Lines Table */}
                <table className="data-table" style={{ fontSize: 12, marginBottom: 14 }}>
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>SKU / Description</th>
                      <th className="num">Qty</th>
                      <th className="num">Rate</th>
                      <th className="num">Disc</th>
                      <th className="num">Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {currentPageLines.map((line) => (
                      <tr key={`${line.sku}-${line.line_no}`}>
                        <td className="mono">{line.line_no}</td>
                        <td>
                          <div className="mono" style={{ fontWeight: 700 }}>
                            {line.sku}
                          </div>
                          <div>{line.description}</div>
                        </td>
                        <td className="num mono">
                          {line.quoted_qty} {line.selling_unit}
                        </td>
                        <td className="num mono">
                          {formatCurrency(line.unit_price, activeRevision.currency)}
                        </td>
                        <td className="num mono">{formatPercent(line.discount_pct)}</td>
                        <td className="num mono" style={{ fontWeight: 700 }}>
                          {formatCurrency(
                            isDirty ? line.net : line.net_amount,
                            activeRevision.currency
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                {/* Totals Footer */}
                {previewPage === totalPages && (
                  <>
                    <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 16 }}>
                      <div style={{ width: 250, fontSize: 12.5 }}>
                        <div style={{ display: "flex", justifyContent: "space-between", padding: "2px 0" }}>
                          <span className="text-muted">Gross Subtotal</span>
                          <span className="mono">
                            {formatCurrency(liveMath.grossSubtotal, activeRevision.currency)}
                          </span>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between", padding: "2px 0" }}>
                          <span className="text-muted">Discount</span>
                          <span className="mono">
                            -{formatCurrency(liveMath.discountTotal, activeRevision.currency)}
                          </span>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between", padding: "2px 0" }}>
                          <span className="text-muted">Net Subtotal</span>
                          <span className="mono">
                            {formatCurrency(liveMath.netSubtotal, activeRevision.currency)}
                          </span>
                        </div>
                        {Number(liveMath.chargesTotal) > 0 && (
                          <div style={{ display: "flex", justifyContent: "space-between", padding: "2px 0" }}>
                            <span className="text-muted">Additional Charges</span>
                            <span className="mono">
                              {formatCurrency(liveMath.chargesTotal, activeRevision.currency)}
                            </span>
                          </div>
                        )}
                        <div style={{ display: "flex", justifyContent: "space-between", padding: "2px 0" }}>
                          <span className="text-muted">Taxes</span>
                          <span className="mono">
                            {formatCurrency(liveMath.taxTotal, activeRevision.currency)}
                          </span>
                        </div>
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            padding: "6px 0 0",
                            marginTop: 4,
                            borderTop: "1.5px solid var(--color-navy)",
                            fontWeight: 800,
                            fontSize: 14,
                          }}
                        >
                          <span>Grand Total</span>
                          <span className="mono">
                            {formatCurrency(liveMath.grandTotal, activeRevision.currency)}
                          </span>
                        </div>
                      </div>
                    </div>

                    {activeRevision.is_partial && activeRevision.excluded_lines.length > 0 && (
                      <div
                        style={{
                          padding: 10,
                          background: "var(--color-pending-soft)",
                          border: "1px solid var(--color-pending-border)",
                          borderRadius: 6,
                          fontSize: 11.5,
                          marginBottom: 12,
                        }}
                      >
                        <strong>Partial Quote Notice — Excluded Lines:</strong>{" "}
                        {activeRevision.excluded_lines
                          .map((e) => `Line ${e.line_no} (${e.reason})`)
                          .join("; ")}
                      </div>
                    )}

                    <div style={{ borderTop: "1px solid var(--color-border)", paddingTop: 10 }}>
                      <div className="text-xs" style={{ fontWeight: 700, marginBottom: 4 }}>
                        Terms &amp; Conditions
                      </div>
                      <ul
                        style={{
                          margin: 0,
                          paddingLeft: 16,
                          fontSize: 11.5,
                          color: "var(--color-ink-secondary)",
                        }}
                      >
                        {termsDraft
                          .map((t) => t.trim())
                          .filter(Boolean)
                          .map((t, i) => (
                            <li key={i}>{t}</li>
                          ))}
                      </ul>
                      {workspace?.bank_details && (
                        <div className="text-xs text-muted mono" style={{ marginTop: 8 }}>
                          Bank Details: {workspace.bank_details}
                        </div>
                      )}
                    </div>
                  </>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Traceable Decimal Calculation Breakdown Modal */}
      <Modal
        open={breakdownOpen}
        onClose={() => setBreakdownOpen(false)}
        title="Decimal Calculation Breakdown"
        subtitle="Exact line-by-line arithmetic with ROUND_HALF_UP precision"
        size="lg"
        footer={
          <button type="button" className="btn btn-primary" onClick={() => setBreakdownOpen(false)}>
            Done
          </button>
        }
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="alert alert-primary" style={{ padding: "8px 12px" }}>
            <Info size={16} aria-hidden="true" />
            <div className="text-xs">
              Every subtotal, discount, tax component, and grand total is computed with Decimal
              quantization (nearest 0.01) without IEEE-754 floating-point drift.
            </div>
          </div>

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>SKU</th>
                  <th className="num">Qty × Unit Rate</th>
                  <th className="num">Gross</th>
                  <th className="num">Discount</th>
                  <th className="num">Net</th>
                  <th className="num">Tax</th>
                  <th className="num">Line Total</th>
                </tr>
              </thead>
              <tbody>
                {liveMath.lines.map((l) => (
                  <tr key={`${l.sku}-${l.line_no}`}>
                    <td className="mono" style={{ fontWeight: 700 }}>
                      {l.sku}
                    </td>
                    <td className="num mono">
                      {l.quoted_qty} × {formatCurrency(l.unit_price, activeRevision.currency)}
                    </td>
                    <td className="num mono">
                      {formatCurrency(isDirty ? l.gross : l.gross_amount, activeRevision.currency)}
                    </td>
                    <td className="num mono">
                      -{formatCurrency(
                        isDirty ? l.discountAmt : l.discount_amount,
                        activeRevision.currency
                      )}{" "}
                      ({formatPercent(l.discount_pct)})
                    </td>
                    <td className="num mono">
                      {formatCurrency(isDirty ? l.net : l.net_amount, activeRevision.currency)}
                    </td>
                    <td className="num mono">
                      {formatCurrency(isDirty ? l.taxAmt : l.tax_amount, activeRevision.currency)}
                    </td>
                    <td className="num mono" style={{ fontWeight: 700 }}>
                      {formatCurrency(isDirty ? l.total : l.line_total, activeRevision.currency)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="card card-padded" style={{ background: "var(--color-canvas)" }}>
            <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 13.5 }}>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>Gross Subtotal</span>
                <span className="mono">{formatCurrency(liveMath.grossSubtotal, activeRevision.currency)}</span>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>Less Total Discounts</span>
                <span className="mono">-{formatCurrency(liveMath.discountTotal, activeRevision.currency)}</span>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 600 }}>
                <span>Net Subtotal</span>
                <span className="mono">{formatCurrency(liveMath.netSubtotal, activeRevision.currency)}</span>
              </div>
              {(liveMath.taxBreakdown ?? []).map((tb, idx) => (
                <div key={idx} style={{ display: "flex", justifyContent: "space-between" }}>
                  <span className="text-muted">
                    {tb.name} ({formatPercent(tb.rate_pct)})
                  </span>
                  <span className="mono">{formatCurrency(tb.amount, activeRevision.currency)}</span>
                </div>
              ))}
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>Additional Charges</span>
                <span className="mono">{formatCurrency(liveMath.chargesTotal, activeRevision.currency)}</span>
              </div>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  borderTop: "1.5px solid var(--color-navy)",
                  paddingTop: 8,
                  marginTop: 4,
                  fontWeight: 800,
                  fontSize: 15,
                }}
              >
                <span>Grand Total</span>
                <span className="mono">{formatCurrency(liveMath.grandTotal, activeRevision.currency)}</span>
              </div>
            </div>
          </div>
        </div>
      </Modal>

      {/* Request Changes Modal */}
      <Modal
        open={changesModalOpen}
        onClose={() => setChangesModalOpen(false)}
        title="Request Changes on Quote"
        subtitle="Return quote to sales rep with specific pricing or quantity feedback"
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setChangesModalOpen(false)}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-danger"
              disabled={busy || changesComment.trim().length < 3}
              onClick={() => {
                setChangesModalOpen(false);
                runTransition(
                  () =>
                    api.requestChangesQuoteRevision(quote._id, activeRevision.version, {
                      comment: changesComment.trim(),
                      lock_version: activeRevision.lock_version,
                    }),
                  "Changes requested; quote returned to draft owner."
                );
              }}
            >
              Return for Changes
            </button>
          </>
        }
      >
        <label className="field">
          <span className="field-label">Approver Feedback *</span>
          <textarea
            className="textarea"
            required
            placeholder="e.g. Discount on Line 1 exceeds 10% policy threshold; reduce to 8% or verify margin."
            value={changesComment}
            onChange={(e) => setChangesComment(e.target.value)}
          />
        </label>
      </Modal>
    </div>
  );
};
