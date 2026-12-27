import React, { useMemo, useState } from "react";
import { AlertTriangle, ArrowRight, CheckCircle2, XCircle } from "lucide-react";
import { api, QuoteAIApiError } from "../lib/api";
import { formatCurrency, formatPercent } from "../lib/format";
import { canApproveQuotes, queryClient, useMe, useQuotes } from "../lib/hooks";
import { Link } from "../lib/router";
import { Modal } from "../components/Modal";
import { QuoteStatusBadge } from "../components/StatusBadge";

export const ApprovalsPage: React.FC = () => {
  const { data: me } = useMe(true);
  const { data: quotes = [], isLoading } = useQuotes("all");
  const canApprove = canApproveQuotes(me?.roles);

  const [rejectTarget, setRejectTarget] = useState<{ id: string; version: number } | null>(null);
  const [rejectComment, setRejectComment] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const pendingQuotes = useMemo(
    () =>
      quotes.filter((q) =>
        ["submitted", "review_required", "changes_requested"].includes(q.status)
      ),
    [quotes]
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div>
        <h1 className="page-title">Approvals Queue</h1>
        <p className="text-sm text-muted" style={{ margin: "4px 0 0" }}>
          Quotes triggered by margin floor, discount limit, total threshold, or stale stock policy.
        </p>
      </div>

      {error && (
        <div className="alert alert-conflict" role="alert">
          <div>{error}</div>
        </div>
      )}

      {isLoading ? (
        <div className="skeleton" style={{ height: 180 }} />
      ) : pendingQuotes.length === 0 ? (
        <div className="card card-padded" style={{ textAlign: "center", padding: "40px 20px" }}>
          <CheckCircle2 size={24} color="var(--color-confirmed)" style={{ marginBottom: 8 }} />
          <div style={{ fontWeight: 700, marginBottom: 4 }}>No pending quote approvals</div>
          <p className="text-sm text-muted" style={{ margin: 0 }}>
            Quotes submitted for review or flagged by approval policies appear here.
          </p>
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {pendingQuotes.map((q) => {
            const rev =
              q.revisions?.find((r) => r.version === q.current_version) ?? q.revisions?.[0];
            if (!rev) return null;
            return (
              <div
                key={q._id}
                className="card card-padded"
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 16,
                  flexWrap: "wrap",
                }}
              >
                <div style={{ display: "flex", flexDirection: "column", gap: 6, flex: 1, minWidth: 260 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span className="mono" style={{ fontWeight: 750 }}>
                      {q.quote_number || `Draft #${q._id.slice(-6)}`}
                    </span>
                    <span className="mono text-xs text-muted">v{rev.version}</span>
                    <QuoteStatusBadge status={rev.status} />
                  </div>
                  <div className="text-sm">
                    Customer: <strong>{q.customer_name || "Buyer"}</strong> · Grand Total:{" "}
                    <strong className="mono">
                      {formatCurrency(rev.totals.grand_total, rev.currency)}
                    </strong>
                    {me?.can_view_costs && rev.totals.margin_pct && (
                      <span className="mono text-muted" style={{ marginLeft: 10 }}>
                        (Margin: {formatPercent(rev.totals.margin_pct)})
                      </span>
                    )}
                  </div>
                  {rev.policy_flags.length > 0 && (
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {rev.policy_flags.map((pf, idx) => (
                        <span key={idx} className="badge badge-pending">
                          <AlertTriangle size={11} aria-hidden="true" />
                          {pf.message}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <Link to={`/quotes/${q._id}`} className="btn btn-secondary btn-sm">
                    Inspect Studio <ArrowRight size={13} aria-hidden="true" />
                  </Link>
                  {canApprove &&
                    (rev.status === "submitted" || rev.status === "review_required") && (
                      <>
                        <button
                          type="button"
                          className="btn btn-confirmed btn-sm"
                          disabled={busyId === q._id}
                          onClick={async () => {
                            setError(null);
                            setBusyId(q._id);
                            try {
                              await api.approveQuoteRevision(q._id, rev.version, {
                                lock_version: rev.lock_version,
                              });
                              await queryClient.invalidateQueries({ queryKey: ["quotes"] });
                            } catch (err) {
                              setError(
                                err instanceof QuoteAIApiError ? err.message : "Approval failed."
                              );
                            } finally {
                              setBusyId(null);
                            }
                          }}
                        >
                          <CheckCircle2 size={14} aria-hidden="true" />
                          Approve
                        </button>
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          onClick={() => {
                            setRejectComment("");
                            setRejectTarget({ id: q._id, version: rev.version });
                          }}
                        >
                          <XCircle size={14} aria-hidden="true" />
                          Request changes
                        </button>
                      </>
                    )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <Modal
        open={Boolean(rejectTarget)}
        onClose={() => setRejectTarget(null)}
        title="Request Changes"
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setRejectTarget(null)}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-danger"
              disabled={rejectComment.trim().length < 3}
              onClick={async () => {
                if (!rejectTarget) return;
                try {
                  await api.requestChangesQuoteRevision(rejectTarget.id, rejectTarget.version, {
                    comment: rejectComment.trim(),
                  });
                  setRejectTarget(null);
                  await queryClient.invalidateQueries({ queryKey: ["quotes"] });
                } catch (err) {
                  setError(err instanceof QuoteAIApiError ? err.message : "Failed.");
                }
              }}
            >
              Submit Feedback
            </button>
          </>
        }
      >
        <label className="field">
          <span className="field-label">Required feedback for sales rep *</span>
          <textarea
            className="textarea"
            value={rejectComment}
            onChange={(e) => setRejectComment(e.target.value)}
          />
        </label>
      </Modal>
    </div>
  );
};
