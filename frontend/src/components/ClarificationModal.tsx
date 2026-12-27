import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Copy,
  Download,
  Loader2,
  MessageSquareMore,
  Sparkles,
} from "lucide-react";
import { api, QuoteAIApiError } from "../lib/api";
import { queryClient } from "../lib/hooks";
import type { ClarificationRecord, RfqLine } from "../types/api";
import { Modal } from "./Modal";

interface ClarificationModalProps {
  open: boolean;
  onClose: () => void;
  rfqId: string;
  lines: RfqLine[];
  initialLineIds: string[];
  isSample?: boolean;
  sampleSuggestedReply?: string | null;
  existingClarification?: ClarificationRecord | null;
}

export const ClarificationModal: React.FC<ClarificationModalProps> = ({
  open,
  onClose,
  rfqId,
  lines,
  initialLineIds,
  isSample = false,
  sampleSuggestedReply,
  existingClarification,
}) => {
  const [selectedLineIds, setSelectedLineIds] = useState<string[]>(initialLineIds);
  const [draft, setDraft] = useState<ClarificationRecord | null>(existingClarification ?? null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [replyText, setReplyText] = useState("");
  const [replySource, setReplySource] = useState("email");
  const [copied, setCopied] = useState(false);
  const [loadingDraft, setLoadingDraft] = useState(false);
  const [submittingReply, setSubmittingReply] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setSelectedLineIds(initialLineIds);
    setError(null);
    setCopied(false);
    if (existingClarification) {
      setDraft(existingClarification);
      setSubject(existingClarification.draft_subject);
      setBody(existingClarification.draft_body);
      setReplyText(existingClarification.reply_text ?? "");
      return;
    }

    if (initialLineIds.length > 0) {
      setLoadingDraft(true);
      api
        .draftClarification(rfqId, initialLineIds)
        .then((res) => {
          setDraft(res);
          setSubject(res.draft_subject);
          setBody(res.draft_body);
        })
        .catch((err) => {
          setError(err instanceof QuoteAIApiError ? err.message : "Could not generate draft.");
        })
        .finally(() => setLoadingDraft(false));
    }
  }, [open, rfqId, initialLineIds, existingClarification]);

  const handleRegenerateDraft = async () => {
    if (selectedLineIds.length === 0) {
      setError("Select at least one RFQ line to cite in the clarification email.");
      return;
    }
    setError(null);
    setLoadingDraft(true);
    try {
      const res = await api.draftClarification(rfqId, selectedLineIds);
      setDraft(res);
      setSubject(res.draft_subject);
      setBody(res.draft_body);
      await queryClient.invalidateQueries({ queryKey: ["rfq", rfqId] });
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Failed to draft clarification.");
    } finally {
      setLoadingDraft(false);
    }
  };

  const handleCopy = async () => {
    const fullText = `Subject: ${subject}\n\n${body}`;
    await navigator.clipboard.writeText(fullText);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };

  const handleDownloadDraft = () => {
    const content = `Subject: ${subject}\n\n${body}`;
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `clarification-rfq-${rfqId.slice(-6)}.txt`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const handleRecordReply = async () => {
    if (!draft?._id) {
      setError("Generate or save the clarification draft first before recording the reply.");
      return;
    }
    if (replyText.trim().length < 4) {
      setError("Enter the buyer's reply details (grade, standard, or pack size confirmation).");
      return;
    }
    setError(null);
    setSubmittingReply(true);
    try {
      await api.recordClarificationReply(rfqId, draft._id, {
        reply_text: replyText.trim(),
        reply_source: replySource,
      });
      await queryClient.invalidateQueries({ queryKey: ["rfq", rfqId] });
      onClose();
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Failed to record buyer reply.");
    } finally {
      setSubmittingReply(false);
    }
  };

  const fallbackSampleReply =
    sampleSuggestedReply ||
    draft?.sample_suggested_reply ||
    "Fictional buyer reply: For Line 2 please quote SS 316 per DIN 933 (2 boxes = 100 pcs). For Line 4 confirm nitrile double-lip sealed 2RS bearing, 10 pcs. Pack size 50 pcs/box is approved.";

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Buyer Clarification & Reply"
      subtitle="Draft a traceable email citing exact line numbers, then record the buyer's response to re-run matching"
      size="lg"
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={submittingReply || !draft}
            onClick={handleRecordReply}
          >
            {submittingReply ? (
              <>
                <Loader2 size={15} aria-hidden="true" />
                Updating & re-matching...
              </>
            ) : (
              <>
                <CheckCircle2 size={15} aria-hidden="true" />
                Record Buyer Reply & Resume Lines
              </>
            )}
          </button>
        </>
      }
    >
      {error && (
        <div className="alert alert-conflict" role="alert" style={{ marginBottom: 14 }}>
          <AlertCircle size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>{error}</div>
        </div>
      )}

      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        {/* Multi-line selector */}
        <div>
          <div className="field-label" style={{ marginBottom: 8 }}>
            Lines cited in clarification ({selectedLineIds.length} selected)
          </div>
          <div
            style={{
              maxHeight: 140,
              overflowY: "auto",
              border: "1px solid var(--color-border)",
              borderRadius: "var(--radius-md)",
              padding: 8,
              display: "flex",
              flexDirection: "column",
              gap: 6,
            }}
          >
            {lines
              .filter((l) => l.match_state !== "excluded")
              .map((line) => {
                const checked = selectedLineIds.includes(line._id);
                return (
                  <label
                    key={line._id}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                      fontSize: 13,
                      padding: "4px 6px",
                      borderRadius: 6,
                      background: checked ? "var(--color-primary-soft)" : "transparent",
                      cursor: "pointer",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) => {
                        setSelectedLineIds((prev) =>
                          e.target.checked
                            ? [...prev, line._id]
                            : prev.filter((id) => id !== line._id)
                        );
                      }}
                    />
                    <span className="mono" style={{ fontWeight: 700 }}>
                      Line {line.line_no}
                    </span>
                    <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {line.raw_text}
                    </span>
                    <span className="text-xs text-muted">{line.match_state.replace(/_/g, " ")}</span>
                  </label>
                );
              })}
          </div>
          <div style={{ marginTop: 8 }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={handleRegenerateDraft}
              disabled={loadingDraft}
            >
              <MessageSquareMore size={14} aria-hidden="true" />
              {loadingDraft ? "Drafting..." : "Regenerate draft for selected lines"}
            </button>
          </div>
        </div>

        {/* Editable email draft */}
        <div
          className="card card-padded"
          style={{ background: "var(--color-canvas)", display: "flex", flexDirection: "column", gap: 10 }}
        >
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <span className="field-label">Editable Buyer Question Draft</span>
            <div style={{ display: "flex", gap: 8 }}>
              <button type="button" className="btn btn-secondary btn-sm" onClick={handleCopy}>
                {copied ? <Check size={14} /> : <Copy size={14} />}
                {copied ? "Copied" : "Copy email"}
              </button>
              <button type="button" className="btn btn-secondary btn-sm" onClick={handleDownloadDraft}>
                <Download size={14} />
                Download .txt
              </button>
            </div>
          </div>

          <label className="field">
            <span className="field-label text-xs">Subject</span>
            <input
              type="text"
              className="input input-sm"
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
            />
          </label>
          <label className="field">
            <span className="field-label text-xs">Message Body</span>
            <textarea
              className="textarea"
              rows={6}
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
          </label>
        </div>

        {/* Record buyer reply */}
        <div
          className="card card-padded"
          style={{
            borderColor: "var(--color-primary-border)",
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <span className="field-label">Record Buyer Reply</span>
            {isSample && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setReplyText(fallbackSampleReply)}
              >
                <Sparkles size={14} aria-hidden="true" />
                Insert fictional sample buyer reply
              </button>
            )}
          </div>

          {isSample && (
            <div className="alert alert-pending" style={{ padding: "8px 12px", fontSize: 13 }}>
              <span>
                <strong>Sample Walkthrough:</strong> Use the button above to apply the clearly
                labelled fictional buyer clarification reply and watch ambiguous lines resolve
                automatically.
              </span>
            </div>
          )}

          <label className="field">
            <span className="field-label text-xs">Reply Channel</span>
            <select
              className="select select-sm"
              value={replySource}
              onChange={(e) => setReplySource(e.target.value)}
              style={{ maxWidth: 220 }}
            >
              <option value="email">Buyer Email Reply</option>
              <option value="phone">Phone Confirmation</option>
              <option value="whatsapp">WhatsApp / Message</option>
            </select>
          </label>

          <label className="field">
            <span className="field-label text-xs">Buyer Clarification Response</span>
            <textarea
              className="textarea"
              rows={3}
              placeholder="Paste the buyer's confirmed grade, standard, thread size, or pack quantity..."
              value={replyText}
              onChange={(e) => setReplyText(e.target.value)}
            />
          </label>
        </div>
      </div>
    </Modal>
  );
};
