import React, { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, FileUp, Loader2, RefreshCw, XCircle } from "lucide-react";
import { api, QuoteAIApiError } from "../lib/api";
import { queryClient, useCustomers } from "../lib/hooks";
import { useRouter } from "../lib/router";
import type { JobRecord } from "../types/api";
import { Modal } from "./Modal";

interface NewRfqModalProps {
  open: boolean;
  onClose: () => void;
  defaultCurrency?: string;
}

const MAX_UPLOAD_BYTES = 4 * 1024 * 1024; // 4 MB Vercel payload cap

export const NewRfqModal: React.FC<NewRfqModalProps> = ({
  open,
  onClose,
  defaultCurrency = "INR",
}) => {
  const { navigate } = useRouter();
  const { data: customers = [] } = useCustomers(open);

  const [customerId, setCustomerId] = useState("");
  const [currency, setCurrency] = useState(defaultCurrency);
  const [dueDate, setDueDate] = useState("");
  const [destination, setDestination] = useState("");
  const [buyerNotes, setBuyerNotes] = useState("");
  const [rawText, setRawText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [activeJob, setActiveJob] = useState<JobRecord | null>(null);
  const [pendingRfqId, setPendingRfqId] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setCurrency(defaultCurrency);
    }
  }, [open, defaultCurrency]);

  useEffect(() => {
    if (!activeJob || !pendingRfqId) return;
    if (activeJob.status === "completed") {
      queryClient.invalidateQueries({ queryKey: ["rfqs"] });
      onClose();
      navigate(`/rfqs/${pendingRfqId}`);
      return;
    }
    if (activeJob.status === "failed" || activeJob.status === "cancelled") {
      return;
    }

    const timer = window.setTimeout(async () => {
      try {
        const next = await api.getJob(activeJob._id);
        setActiveJob(next);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to poll extraction job.");
      }
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [activeJob, pendingRfqId, navigate, onClose]);

  const handleFilePick = (picked: FileList | null) => {
    if (!picked) return;
    const list = Array.from(picked);
    const oversized = list.find((f) => f.size > MAX_UPLOAD_BYTES);
    if (oversized) {
      setError(
        `"${oversized.name}" exceeds the 4 MB direct upload limit (${(
          oversized.size /
          (1024 * 1024)
        ).toFixed(2)} MB). Split large PDFs or compress scans before uploading.`
      );
      return;
    }
    setError(null);
    setFiles((prev) => [...prev, ...list]);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!rawText.trim() && files.length === 0) {
      setError("Paste an RFQ email/list or attach at least one CSV, XLSX, PDF, EML, or scan image.");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const fd = new FormData();
      if (customerId) fd.append("customer_id", customerId);
      fd.append("currency", currency);
      if (dueDate) fd.append("due_date", dueDate);
      if (destination) fd.append("destination", destination);
      if (buyerNotes) fd.append("buyer_notes", buyerNotes);
      if (rawText.trim()) fd.append("raw_text", rawText.trim());
      files.forEach((f) => fd.append("files", f));

      const res = await api.createRfq(fd);
      await queryClient.invalidateQueries({ queryKey: ["rfqs"] });

      if (res.job_id) {
        setPendingRfqId(res.rfq._id);
        const job = await api.getJob(res.job_id);
        setActiveJob(job);
      } else {
        onClose();
        navigate(`/rfqs/${res.rfq._id}`);
      }
    } catch (err) {
      setError(
        err instanceof QuoteAIApiError
          ? err.message
          : "Failed to ingest RFQ. Please check your input and retry."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="New Buyer RFQ"
      subtitle="Upload email (.eml), spreadsheets (.csv/.xlsx), PDFs, scans, or paste line items"
      size="lg"
      footer={
        activeJob ? (
          <>
            {(activeJob.status === "failed" || activeJob.status === "cancelled") && (
              <button
                type="button"
                className="btn btn-primary"
                onClick={async () => {
                  const retried = await api.retryJob(activeJob._id);
                  setActiveJob(retried);
                }}
              >
                <RefreshCw size={15} aria-hidden="true" />
                Retry extraction
              </button>
            )}
            {(activeJob.status === "queued" || activeJob.status === "running") && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={async () => {
                  const cancelled = await api.cancelJob(activeJob._id);
                  setActiveJob(cancelled);
                }}
              >
                <XCircle size={15} aria-hidden="true" />
                Cancel job
              </button>
            )}
            {pendingRfqId && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => {
                  onClose();
                  navigate(`/rfqs/${pendingRfqId}`);
                }}
              >
                Open RFQ anyway
              </button>
            )}
          </>
        ) : (
          <>
            <button type="button" className="btn btn-secondary" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              form="new-rfq-form"
              className="btn btn-primary"
              disabled={submitting}
            >
              {submitting ? (
                <>
                  <Loader2 size={15} className="spin" aria-hidden="true" />
                  Extracting & matching...
                </>
              ) : (
                "Extract & Match RFQ"
              )}
            </button>
          </>
        )
      }
    >
      {error && (
        <div className="alert alert-conflict" role="alert" style={{ marginBottom: 14 }}>
          <AlertCircle size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>{error}</div>
        </div>
      )}

      {activeJob ? (
        <div className="card card-padded" style={{ background: "var(--color-canvas)" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 10 }}>
            {activeJob.status === "completed" ? (
              <CheckCircle2 size={20} color="var(--color-confirmed)" />
            ) : activeJob.status === "failed" ? (
              <AlertCircle size={20} color="var(--color-conflict)" />
            ) : (
              <Loader2 size={20} color="var(--color-primary)" />
            )}
            <div style={{ fontWeight: 700 }}>
              Extraction Job: <span className="mono">{activeJob.status.toUpperCase()}</span>
            </div>
          </div>
          <div className="text-sm text-muted">
            Progress:{" "}
            <span className="mono">
              {activeJob.progress} / {Math.max(1, activeJob.total)}
            </span>
          </div>
          {activeJob.error && (
            <div className="alert alert-conflict" style={{ marginTop: 12 }}>
              {activeJob.error}
            </div>
          )}
        </div>
      ) : (
        <form
          id="new-rfq-form"
          onSubmit={handleSubmit}
          style={{ display: "flex", flexDirection: "column", gap: 14 }}
        >
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
              gap: 12,
            }}
          >
            <label className="field">
              <span className="field-label">Customer</span>
              <select
                className="select"
                value={customerId}
                onChange={(e) => {
                  const cid = e.target.value;
                  setCustomerId(cid);
                  const found = customers.find((c) => c._id === cid);
                  if (found?.preferred_currency) setCurrency(found.preferred_currency);
                }}
              >
                <option value="">Unassigned / Walk-in buyer</option>
                {customers.map((c) => (
                  <option key={c._id} value={c._id}>
                    {c.name} ({c.customer_code})
                  </option>
                ))}
              </select>
            </label>

            <label className="field">
              <span className="field-label">Quote Currency</span>
              <select
                className="select"
                value={currency}
                onChange={(e) => setCurrency(e.target.value)}
              >
                <option value="INR">INR (₹)</option>
                <option value="USD">USD ($)</option>
                <option value="EUR">EUR (€)</option>
                <option value="GBP">GBP (£)</option>
                <option value="AED">AED</option>
              </select>
            </label>

            <label className="field">
              <span className="field-label">Due Date</span>
              <input
                type="date"
                className="input"
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
              />
            </label>

            <label className="field">
              <span className="field-label">Delivery Destination</span>
              <input
                type="text"
                className="input"
                placeholder="e.g. Pune Plant-2, MH"
                value={destination}
                onChange={(e) => setDestination(e.target.value)}
              />
            </label>
          </div>

          <div className="field">
            <span className="field-label">Attachments (.eml, .csv, .xlsx, .pdf, .png, .jpg)</span>
            <label
              style={{
                border: "1.5px dashed var(--color-border-strong)",
                borderRadius: "var(--radius-md)",
                padding: "16px",
                background: "var(--color-canvas)",
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                gap: 6,
                cursor: "pointer",
                textAlign: "center",
              }}
            >
              <FileUp size={22} color="var(--color-primary)" aria-hidden="true" />
              <span className="text-sm" style={{ fontWeight: 600 }}>
                Click to select RFQ files (max 4 MB each)
              </span>
              <span className="text-xs text-muted">
                Text-first PDFs, spreadsheets, email files, or scanned order photos
              </span>
              <input
                type="file"
                multiple
                accept=".eml,.txt,.csv,.xlsx,.pdf,.png,.jpg,.jpeg"
                style={{ display: "none" }}
                onChange={(e) => handleFilePick(e.target.files)}
              />
            </label>
            {files.length > 0 && (
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 6 }}>
                {files.map((f, idx) => (
                  <span key={`${f.name}-${idx}`} className="badge badge-primary">
                    <span>{f.name}</span>
                    <button
                      type="button"
                      aria-label={`Remove ${f.name}`}
                      onClick={() => setFiles((prev) => prev.filter((_, i) => i !== idx))}
                      style={{
                        border: "none",
                        background: "transparent",
                        padding: 0,
                        marginLeft: 4,
                        fontWeight: 700,
                      }}
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>

          <label className="field">
            <span className="field-label">Or paste buyer enquiry text / email body</span>
            <textarea
              className="textarea mono"
              placeholder={
                "1. M8 x 40 SS 316 hex bolt DIN 933 - 2 boxes\n2. 6205-2RS deep groove ball bearing SKF - 10 pcs\n3. M10 spring washer SS 304 - 500 pcs"
              }
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              rows={5}
            />
          </label>

          <label className="field">
            <span className="field-label">Internal Intake Notes (Optional)</span>
            <input
              type="text"
              className="input"
              placeholder="Priority buyer, preferred dispatch warehouse, etc."
              value={buyerNotes}
              onChange={(e) => setBuyerNotes(e.target.value)}
            />
          </label>
        </form>
      )}
    </Modal>
  );
};
