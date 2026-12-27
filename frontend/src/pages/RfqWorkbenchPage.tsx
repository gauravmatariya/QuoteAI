import React, { useEffect, useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import {
  AlertCircle,
  AlertOctagon,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Ban,
  CheckCircle2,
  Download,
  Edit3,
  FilePlus2,
  FileText,
  Layers,
  MessageSquareMore,
  RefreshCw,
  RotateCcw,
  ScanLine,
  Scissors,
  Search,
  Sparkles,
} from "lucide-react";
import { api, apiFetchBlob, QuoteAIApiError, triggerBlobDownload } from "../lib/api";
import { formatCurrency, formatDate } from "../lib/format";
import { canEditRfqAndQuote, queryClient, useMe, useProducts, useRfqDetail } from "../lib/hooks";
import { Link, useRouter } from "../lib/router";
import type { MatchCandidate, RfqLine } from "../types/api";
import { AttributeComparisonTable } from "../components/AttributeComparisonTable";
import { ClarificationModal } from "../components/ClarificationModal";
import { Modal } from "../components/Modal";
import { MatchStateBadge, RfqStatusBadge } from "../components/StatusBadge";

interface RfqWorkbenchPageProps {
  rfqId: string;
}

const lineCol = createColumnHelper<RfqLine>();

function isLineResolved(line: RfqLine): boolean {
  return line.match_state === "confirmed" || line.match_state === "excluded";
}

function useIsMobile(): boolean {
  const [mobile, setMobile] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth <= 767 : false
  );
  useEffect(() => {
    const onResize = () => setMobile(window.innerWidth <= 767);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return mobile;
}

export const RfqWorkbenchPage: React.FC<RfqWorkbenchPageProps> = ({ rfqId }) => {
  const { navigate, searchParams } = useRouter();
  const isMobile = useIsMobile();
  const { data: me } = useMe(true);
  const { data, isLoading, error: loadError, refetch } = useRfqDetail(rfqId);

  const canEdit = canEditRfqAndQuote(me?.roles);
  const isSample = Boolean(me?.is_sample || me?.workspace?.is_sample || searchParams.get("sample"));

  const [queueFilter, setQueueFilter] = useState<
    "all" | "unresolved" | "conflict" | "ocr" | "confirmed" | "excluded"
  >("all");
  const [selectedLineId, setSelectedLineId] = useState<string | null>(null);
  const [mobileShowDetail, setMobileShowDetail] = useState(false);
  const [mobileTab, setMobileTab] = useState<"request" | "candidates" | "evidence">("candidates");

  const [selectedCandidateId, setSelectedCandidateId] = useState<string | null>(null);
  const [confirmedQty, setConfirmedQty] = useState("");
  const [confirmedUnit, setConfirmedUnit] = useState("");
  const [proposeAlias, setProposeAlias] = useState(false);
  const [ocrCheckedIds, setOcrCheckedIds] = useState<Record<string, boolean>>({});

  const [actionError, setActionError] = useState<string | null>(null);
  const [conflictBanner, setConflictBanner] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState(false);

  // Modals
  const [clarifyOpen, setClarifyOpen] = useState(false);
  const [clarifyLineIds, setClarifyLineIds] = useState<string[]>([]);
  const [excludeModalOpen, setExcludeModalOpen] = useState(false);
  const [excludeReason, setExcludeReason] = useState("");
  const [partialModalOpen, setPartialModalOpen] = useState(false);
  const [partialReason, setPartialReason] = useState("");

  // Inline spec edit modal/panel
  const [editSpecsOpen, setEditSpecsOpen] = useState(false);
  const [editForm, setEditForm] = useState({
    description: "",
    part_code: "",
    qty: "",
    unit: "",
    material: "",
    grade: "",
    standard: "",
    dimensions_raw: "",
    reason: "",
  });

  // Split / Merge modal
  const [splitMergeOpen, setSplitMergeOpen] = useState(false);
  const [splitMode, setSplitMode] = useState<"split" | "merge">("split");
  const [splitLinesText, setSplitLinesText] = useState("");
  const [mergeTargetLineId, setMergeTargetLineId] = useState("");
  const [splitMergeReason, setSplitMergeReason] = useState("");

  // Manual catalog override search
  const [manualOverrideOpen, setManualOverrideOpen] = useState(false);
  const [skuSearch, setSkuSearch] = useState("");
  const { data: catalogMatches = [] } = useProducts(
    { q: skuSearch, active_only: true },
    manualOverrideOpen
  );

  const rfq = data?.rfq;
  const lines = data?.lines ?? [];
  const documents = data?.documents ?? [];
  const clarifications = data?.clarifications ?? [];

  const filteredLines = useMemo(() => {
    switch (queueFilter) {
      case "unresolved":
        return lines.filter((l) => !isLineResolved(l));
      case "conflict":
        return lines.filter(
          (l) => l.match_state === "conflict" || l.conflicts.length > 0
        );
      case "ocr":
        return lines.filter((l) => l.requires_ocr_confirmation);
      case "confirmed":
        return lines.filter((l) => l.match_state === "confirmed");
      case "excluded":
        return lines.filter((l) => l.match_state === "excluded");
      default:
        return lines;
    }
  }, [lines, queueFilter]);

  // Select initial line
  useEffect(() => {
    if (lines.length === 0) return;
    if (!selectedLineId || !lines.some((l) => l._id === selectedLineId)) {
      const firstUnresolved = lines.find((l) => !isLineResolved(l));
      setSelectedLineId((firstUnresolved ?? lines[0])._id);
    }
  }, [lines, selectedLineId]);

  const selectedLine = useMemo(
    () => lines.find((l) => l._id === selectedLineId) ?? null,
    [lines, selectedLineId]
  );

  // Sync candidate & qty defaults when selected line changes
  useEffect(() => {
    if (!selectedLine) return;
    setActionError(null);
    const defaultCand =
      selectedLine.candidates.find((c) => c.product_id === selectedLine.confirmed_product_id) ??
      selectedLine.candidates.find((c) => !c.blocked) ??
      selectedLine.candidates[0] ??
      null;
    setSelectedCandidateId(defaultCand?.product_id ?? null);
    setConfirmedQty(
      selectedLine.confirmed_qty ??
        defaultCand?.converted_pieces ??
        selectedLine.converted_pieces ??
        selectedLine.extracted.qty ??
        ""
    );
    setConfirmedUnit(
      selectedLine.confirmed_unit ??
        (defaultCand?.converted_pieces ? "pcs" : selectedLine.extracted.unit ?? "pcs")
    );
    setProposeAlias(false);
    setEditSpecsOpen(false);
    setManualOverrideOpen(false);
  }, [selectedLine?._id, selectedLine?.lock_version]);

  const selectedCandidate: MatchCandidate | null = useMemo(() => {
    if (!selectedLine) return null;
    return (
      selectedLine.candidates.find((c) => c.product_id === selectedCandidateId) ??
      selectedLine.candidates[0] ??
      null
    );
  }, [selectedLine, selectedCandidateId]);

  const stats = useMemo(() => {
    const confirmed = lines.filter((l) => l.match_state === "confirmed").length;
    const excluded = lines.filter((l) => l.match_state === "excluded").length;
    const unresolved = lines.length - confirmed - excluded;
    const exactReady = lines.filter((l) => l.match_state === "exact_candidate").length;
    return { confirmed, excluded, unresolved, exactReady, total: lines.length };
  }, [lines]);

  const selectLineAndFocus = (line: RfqLine) => {
    setSelectedLineId(line._id);
    if (isMobile) setMobileShowDetail(true);
  };

  const jumpNextUnresolved = () => {
    if (lines.length === 0) return;
    const currIdx = lines.findIndex((l) => l._id === selectedLineId);
    const after = lines.slice(currIdx + 1).find((l) => !isLineResolved(l));
    const wrap = lines.slice(0, Math.max(0, currIdx)).find((l) => !isLineResolved(l));
    const target = after ?? wrap;
    if (target) {
      selectLineAndFocus(target);
    }
  };

  // Keyboard navigation j / k / n / a / e
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);
      if (inInput || clarifyOpen || excludeModalOpen || partialModalOpen || splitMergeOpen) {
        return;
      }
      if (filteredLines.length === 0) return;
      const idx = filteredLines.findIndex((l) => l._id === selectedLineId);

      if (e.key === "j" || e.key === "ArrowDown") {
        e.preventDefault();
        const next = filteredLines[Math.min(filteredLines.length - 1, idx + 1)] ?? filteredLines[0];
        setSelectedLineId(next._id);
      } else if (e.key === "k" || e.key === "ArrowUp") {
        e.preventDefault();
        const prev = filteredLines[Math.max(0, idx - 1)] ?? filteredLines[0];
        setSelectedLineId(prev._id);
      } else if (e.key === "n") {
        e.preventDefault();
        jumpNextUnresolved();
      } else if (e.key === "a" && selectedLine && canEdit) {
        e.preventDefault();
        setClarifyLineIds([selectedLine._id]);
        setClarifyOpen(true);
      } else if (e.key === "e" && selectedLine && canEdit) {
        e.preventDefault();
        setExcludeReason("");
        setExcludeModalOpen(true);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    filteredLines,
    selectedLineId,
    selectedLine,
    clarifyOpen,
    excludeModalOpen,
    partialModalOpen,
    splitMergeOpen,
    canEdit,
  ]);

  const handleApiError = (err: unknown) => {
    if (err instanceof QuoteAIApiError) {
      if (err.status === 409) {
        setConflictBanner(
          `${err.message} Another tab or reply updated this RFQ line. Reload latest state to continue safely.`
        );
      }
      setActionError(err.message);
    } else {
      setActionError("Operation failed. Please check your connection and try again.");
    }
  };

  const handleConfirmMatch = async (overrideProductId?: string) => {
    if (!selectedLine) return;
    const productId = overrideProductId ?? selectedCandidate?.product_id;
    if (!productId) {
      setActionError("Select a non-blocked SKU candidate first.");
      return;
    }
    if (selectedLine.requires_ocr_confirmation && !ocrCheckedIds[selectedLine._id]) {
      setActionError("Please check the OCR manual verification box before confirming this scanned line.");
      return;
    }

    setActionError(null);
    setConflictBanner(null);
    setBusyAction(true);
    try {
      if (selectedLine.requires_ocr_confirmation && ocrCheckedIds[selectedLine._id]) {
        await api.correctRfqLine(rfqId, selectedLine._id, {
          ocr_confirmed: true,
          reason: "Manual OCR verification confirmed by operator",
          lock_version: selectedLine.lock_version,
        });
      }
      await api.confirmRfqLine(rfqId, selectedLine._id, {
        product_id: productId,
        confirmed_qty: confirmedQty.trim() || undefined,
        confirmed_unit: confirmedUnit.trim() || undefined,
        propose_customer_alias: proposeAlias,
        lock_version: selectedLine.lock_version,
      });
      await queryClient.invalidateQueries({ queryKey: ["rfq", rfqId] });
      jumpNextUnresolved();
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusyAction(false);
    }
  };

  const handleBulkConfirm = async () => {
    setActionError(null);
    setBusyAction(true);
    try {
      await api.bulkConfirmRfqLines(rfqId);
      await queryClient.invalidateQueries({ queryKey: ["rfq", rfqId] });
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusyAction(false);
    }
  };

  const handleExcludeSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedLine || excludeReason.trim().length < 3) return;
    setActionError(null);
    setBusyAction(true);
    try {
      await api.excludeRfqLine(rfqId, selectedLine._id, {
        reason: excludeReason.trim(),
        lock_version: selectedLine.lock_version,
      });
      setExcludeModalOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["rfq", rfqId] });
      jumpNextUnresolved();
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusyAction(false);
    }
  };

  const openEditSpecs = () => {
    if (!selectedLine) return;
    setEditForm({
      description: selectedLine.extracted.description ?? "",
      part_code: selectedLine.extracted.part_code ?? "",
      qty: selectedLine.extracted.qty ?? "",
      unit: selectedLine.extracted.unit ?? "",
      material: selectedLine.extracted.material ?? "",
      grade: selectedLine.extracted.grade ?? "",
      standard: selectedLine.extracted.standard ?? "",
      dimensions_raw: selectedLine.extracted.dimensions_raw ?? "",
      reason: "",
    });
    setEditSpecsOpen(true);
  };

  const handleSaveSpecEdits = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedLine || editForm.reason.trim().length < 2) {
      setActionError("Enter a brief correction reason (audit logged).");
      return;
    }
    setActionError(null);
    setBusyAction(true);
    try {
      await api.correctRfqLine(rfqId, selectedLine._id, {
        description: editForm.description || null,
        part_code: editForm.part_code || null,
        qty: editForm.qty || null,
        unit: editForm.unit || null,
        material: editForm.material || null,
        grade: editForm.grade || null,
        standard: editForm.standard || null,
        dimensions_raw: editForm.dimensions_raw || null,
        ocr_confirmed: Boolean(ocrCheckedIds[selectedLine._id]),
        reason: editForm.reason.trim(),
        lock_version: selectedLine.lock_version,
      });
      setEditSpecsOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["rfq", rfqId] });
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusyAction(false);
    }
  };

  const handleSplitMerge = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedLine) return;
    if (splitMergeReason.trim().length < 2) {
      setActionError("Provide a reason for splitting or merging lines.");
      return;
    }
    setActionError(null);
    setBusyAction(true);
    try {
      if (splitMode === "split") {
        const parts = splitLinesText
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean);
        if (parts.length < 2) {
          setActionError("Enter at least 2 separate line descriptions (one per line) to split.");
          setBusyAction(false);
          return;
        }
        await api.splitMergeRfqLines(rfqId, {
          action: "split",
          line_ids: [selectedLine._id],
          split_texts: parts,
          reason: splitMergeReason.trim(),
        });
      } else {
        if (!mergeTargetLineId) {
          setActionError("Choose a second line to merge with.");
          setBusyAction(false);
          return;
        }
        await api.splitMergeRfqLines(rfqId, {
          action: "merge",
          line_ids: [selectedLine._id, mergeTargetLineId],
          reason: splitMergeReason.trim(),
        });
      }
      setSplitMergeOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["rfq", rfqId] });
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusyAction(false);
    }
  };

  const handleCreateQuote = async (allowPartial: boolean) => {
    if (allowPartial && partialReason.trim().length < 5) {
      setActionError("Please enter a reason (min 5 characters) explaining why unresolved lines are omitted.");
      return;
    }
    setActionError(null);
    setBusyAction(true);
    try {
      const quote = await api.createQuote({
        rfq_id: rfqId,
        allow_partial: allowPartial,
        partial_reason: allowPartial ? partialReason.trim() : undefined,
      });
      setPartialModalOpen(false);
      navigate(`/quotes/${quote._id}`);
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusyAction(false);
    }
  };

  const handleDownloadSourceDoc = async (docId: string, filename: string) => {
    try {
      const { blob, filename: serverName } = await apiFetchBlob(`/documents/${docId}/download`);
      triggerBlobDownload(blob, serverName || filename);
    } catch (err) {
      handleApiError(err);
    }
  };

  const handleAddDocument = async (file: File | null) => {
    if (!file) return;
    setActionError(null);
    setBusyAction(true);
    try {
      const fd = new FormData();
      fd.append("files", file);
      await api.uploadRfqDocuments(rfqId, fd);
      await queryClient.invalidateQueries({ queryKey: ["rfq", rfqId] });
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusyAction(false);
    }
  };

  const queueColumns = useMemo(
    () => [
      lineCol.accessor("line_no", {
        header: "#",
        cell: (info) => (
          <span className="mono" style={{ fontWeight: 700 }}>
            {info.getValue()}
          </span>
        ),
      }),
      lineCol.accessor("raw_text", {
        header: "Requested Line",
        cell: (info) => {
          const line = info.row.original;
          return (
            <div style={{ minWidth: 0 }}>
              <div
                style={{
                  fontWeight: 600,
                  fontSize: 13,
                  display: "-webkit-box",
                  WebkitLineClamp: 2,
                  WebkitBoxOrient: "vertical",
                  overflow: "hidden",
                }}
              >
                {line.extracted.description || line.raw_text}
              </div>
              <div
                className="text-xs text-muted mono"
                style={{ display: "flex", gap: 8, marginTop: 2, flexWrap: "wrap" }}
              >
                <span>
                  {line.extracted.qty ?? "?"} {line.extracted.unit ?? ""}
                </span>
                {line.requires_ocr_confirmation && (
                  <span style={{ color: "var(--color-pending)", fontWeight: 700 }}>
                    OCR {line.ocr_confidence ? `${Math.round(Number(line.ocr_confidence) * 100)}%` : ""}
                  </span>
                )}
              </div>
            </div>
          );
        },
      }),
      lineCol.accessor("match_state", {
        header: "State",
        cell: (info) => <MatchStateBadge state={info.getValue()} />,
      }),
    ],
    []
  );

  const queueTable = useReactTable({
    data: filteredLines,
    columns: queueColumns,
    getCoreRowModel: getCoreRowModel(),
  });

  if (isLoading) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="skeleton" style={{ height: 64 }} />
        <div className="workbench-split">
          <div className="skeleton" style={{ height: 420 }} />
          <div className="skeleton" style={{ height: 420 }} />
        </div>
      </div>
    );
  }

  if (loadError || !rfq) {
    return (
      <div className="card card-padded">
        <div className="alert alert-conflict">
          <AlertCircle size={18} aria-hidden="true" />
          <div>
            <strong>Could not load RFQ:</strong>{" "}
            {loadError instanceof Error ? loadError.message : "RFQ not found."}
          </div>
        </div>
        <div style={{ marginTop: 14 }}>
          <Link to="/inbox" className="btn btn-secondary">
            Back to RFQ Inbox
          </Link>
        </div>
      </div>
    );
  }

  const lineDoc = documents.find((d) => d._id === selectedLine?.source_doc_id) ?? documents[0];
  const sampleReply =
    typeof sessionStorage !== "undefined" ? sessionStorage.getItem("quoteai_sample_reply") : null;
  const openClarification = clarifications.find((c) => c.status === "draft") ?? null;

  const renderSourceEvidencePanel = (line: RfqLine) => (
    <div className="card card-padded" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <div>
          <span className="text-xs text-muted" style={{ fontWeight: 700, letterSpacing: "0.04em" }}>
            BUYER RAW REQUEST · LINE {line.line_no}
          </span>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 4, flexWrap: "wrap" }}>
            <span className="badge badge-neutral mono">
              <FileText size={12} aria-hidden="true" />
              {line.extraction_method}
            </span>
            {line.source_location?.page && (
              <span className="badge badge-neutral mono">Page {line.source_location.page}</span>
            )}
            {line.source_location?.sheet && (
              <span className="badge badge-neutral mono">
                Sheet: {line.source_location.sheet}
                {line.source_location.row ? ` · Row ${line.source_location.row}` : ""}
                {line.source_location.cell ? ` · ${line.source_location.cell}` : ""}
              </span>
            )}
            {line.source_location?.bbox && line.source_location.bbox.length === 4 && (
              <span className="badge badge-neutral mono">
                bbox [{line.source_location.bbox.map((v) => Math.round(v)).join(", ")}]
              </span>
            )}
          </div>
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {lineDoc && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => handleDownloadSourceDoc(lineDoc._id, lineDoc.filename)}
            >
              <Download size={13} aria-hidden="true" />
              {lineDoc.filename}
            </button>
          )}
          {canEdit && (
            <>
              <button type="button" className="btn btn-secondary btn-sm" onClick={openEditSpecs}>
                <Edit3 size={13} aria-hidden="true" />
                Edit specs
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  setSplitMode("split");
                  setSplitLinesText(`${line.raw_text}\n`);
                  setSplitMergeReason("");
                  setSplitMergeOpen(true);
                }}
              >
                <Scissors size={13} aria-hidden="true" />
                Split / Merge
              </button>
            </>
          )}
        </div>
      </div>

      <div
        className="mono"
        style={{
          padding: "10px 12px",
          background: "var(--color-canvas)",
          border: "1px solid var(--color-border)",
          borderRadius: "var(--radius-sm)",
          fontSize: 13.5,
          fontWeight: 500,
        }}
      >
        {line.raw_text}
      </div>

      {/* Extracted specs pills */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
        {line.extracted.part_code && (
          <span className="badge badge-neutral mono">Part: {line.extracted.part_code}</span>
        )}
        {line.extracted.qty && (
          <span className="badge badge-neutral mono">
            Qty: {line.extracted.qty} {line.extracted.unit ?? ""}
          </span>
        )}
        {line.extracted.dimensions_raw && (
          <span className="badge badge-neutral mono">Dim: {line.extracted.dimensions_raw}</span>
        )}
        {line.extracted.material && (
          <span className="badge badge-neutral">Material: {line.extracted.material}</span>
        )}
        {line.extracted.grade && (
          <span className="badge badge-neutral mono">Grade: {line.extracted.grade}</span>
        )}
        {line.extracted.standard && (
          <span className="badge badge-neutral mono">Std: {line.extracted.standard}</span>
        )}
        {line.extracted.head_style && (
          <span className="badge badge-neutral">Head: {line.extracted.head_style}</span>
        )}
        {line.extracted.finish && (
          <span className="badge badge-neutral">Finish: {line.extracted.finish}</span>
        )}
      </div>

      {editSpecsOpen && (
        <form
          onSubmit={handleSaveSpecEdits}
          style={{
            padding: 14,
            background: "var(--color-canvas)",
            border: "1px solid var(--color-primary-border)",
            borderRadius: "var(--radius-md)",
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <div style={{ fontWeight: 700, fontSize: 13 }}>Inline Spec Correction &amp; Rematch</div>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
              gap: 8,
            }}
          >
            <label className="field">
              <span className="field-label text-xs">Description</span>
              <input
                type="text"
                className="input input-sm"
                value={editForm.description}
                onChange={(e) => setEditForm((f) => ({ ...f, description: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Part Code</span>
              <input
                type="text"
                className="input input-sm mono"
                value={editForm.part_code}
                onChange={(e) => setEditForm((f) => ({ ...f, part_code: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Qty</span>
              <input
                type="text"
                className="input input-sm mono"
                value={editForm.qty}
                onChange={(e) => setEditForm((f) => ({ ...f, qty: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Unit</span>
              <input
                type="text"
                className="input input-sm"
                value={editForm.unit}
                onChange={(e) => setEditForm((f) => ({ ...f, unit: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Grade</span>
              <input
                type="text"
                className="input input-sm mono"
                value={editForm.grade}
                onChange={(e) => setEditForm((f) => ({ ...f, grade: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Standard</span>
              <input
                type="text"
                className="input input-sm mono"
                value={editForm.standard}
                onChange={(e) => setEditForm((f) => ({ ...f, standard: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Dimensions</span>
              <input
                type="text"
                className="input input-sm mono"
                value={editForm.dimensions_raw}
                onChange={(e) => setEditForm((f) => ({ ...f, dimensions_raw: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Audit Reason *</span>
              <input
                type="text"
                required
                className="input input-sm"
                placeholder="e.g. Clarified M8x40 SS 316"
                value={editForm.reason}
                onChange={(e) => setEditForm((f) => ({ ...f, reason: e.target.value }))}
              />
            </label>
          </div>
          <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setEditSpecsOpen(false)}
            >
              Cancel
            </button>
            <button type="submit" className="btn btn-primary btn-sm" disabled={busyAction}>
              Save &amp; Rematch Line
            </button>
          </div>
        </form>
      )}
    </div>
  );

  const renderCandidatesPanel = (line: RfqLine) => (
    <div className="card card-padded" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <div>
          <h2 className="section-title">Catalogue Candidates &amp; Attribute Verification</h2>
          <p className="text-xs text-muted" style={{ margin: "2px 0 0" }}>
            Inspect top 3 ranked candidates and any blocked conflict SKUs before confirming.
          </p>
        </div>
        {canEdit && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setManualOverrideOpen((v) => !v)}
          >
            <Search size={13} aria-hidden="true" />
            Search other SKU
          </button>
        )}
      </div>

      {manualOverrideOpen && (
        <div
          style={{
            padding: 12,
            background: "var(--color-canvas)",
            border: "1px solid var(--color-border-strong)",
            borderRadius: "var(--radius-md)",
            display: "flex",
            flexDirection: "column",
            gap: 8,
          }}
        >
          <input
            type="search"
            className="input input-sm"
            placeholder="Search catalogue SKU, MPN, or product name..."
            value={skuSearch}
            onChange={(e) => setSkuSearch(e.target.value)}
          />
          <div style={{ maxHeight: 160, overflowY: "auto", display: "flex", flexDirection: "column", gap: 4 }}>
            {catalogMatches.slice(0, 8).map((prod) => (
              <div
                key={prod._id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                  padding: "6px 8px",
                  background: "var(--color-surface)",
                  border: "1px solid var(--color-border)",
                  borderRadius: 6,
                  fontSize: 13,
                }}
              >
                <div>
                  <span className="mono" style={{ fontWeight: 700 }}>
                    {prod.sku}
                  </span>{" "}
                  <span>{prod.name}</span>
                </div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={busyAction}
                  onClick={() => handleConfirmMatch(prod._id)}
                >
                  Assign &amp; Confirm
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {line.candidates.length === 0 ? (
        <div className="alert alert-conflict">
          <AlertTriangle size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>
            <strong>No safe SKU match found.</strong> QuoteAI abstained because required specs or
            catalogue matches were absent. Ask the buyer for clarification, search another SKU
            manually, or exclude this line with a reason.
          </div>
        </div>
      ) : (
        <>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
              gap: 8,
            }}
          >
            {line.candidates.map((cand) => {
              const active = selectedCandidate?.product_id === cand.product_id;
              const isConfirmedSku = line.confirmed_product_id === cand.product_id;
              return (
                <button
                  key={cand.product_id}
                  type="button"
                  onClick={() => {
                    setSelectedCandidateId(cand.product_id);
                    if (cand.converted_pieces) {
                      setConfirmedQty(cand.converted_pieces);
                      setConfirmedUnit("pcs");
                    }
                  }}
                  style={{
                    textAlign: "left",
                    padding: "10px 12px",
                    borderRadius: "var(--radius-md)",
                    border: active
                      ? cand.blocked
                        ? "1.5px solid var(--color-conflict)"
                        : "1.5px solid var(--color-primary)"
                      : "1px solid var(--color-border)",
                    background: active
                      ? cand.blocked
                        ? "var(--color-conflict-soft)"
                        : "var(--color-primary-soft)"
                      : "var(--color-surface)",
                    display: "flex",
                    flexDirection: "column",
                    gap: 4,
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 6,
                    }}
                  >
                    <span className="mono text-xs" style={{ fontWeight: 700 }}>
                      {cand.sku}
                    </span>
                    {cand.blocked ? (
                      <span className="badge badge-conflict">
                        <AlertOctagon size={11} aria-hidden="true" />
                        Blocked
                      </span>
                    ) : isConfirmedSku ? (
                      <span className="badge badge-confirmed">
                        <CheckCircle2 size={11} aria-hidden="true" />
                        Confirmed
                      </span>
                    ) : (
                      <span className="badge badge-neutral mono">
                        {Math.round(cand.score * 100)}%
                      </span>
                    )}
                  </div>
                  <div
                    style={{
                      fontSize: 13,
                      fontWeight: 600,
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {cand.name}
                  </div>
                  <div className="text-xs text-muted">{cand.match_channel.replace(/_/g, " ")}</div>
                </button>
              );
            })}
          </div>

          {selectedCandidate && <AttributeComparisonTable candidate={selectedCandidate} />}
        </>
      )}

      {/* Confirm / Ask Buyer / Exclude Action Row */}
      {canEdit && (
        <div
          style={{
            paddingTop: 14,
            borderTop: "1px solid var(--color-border)",
            display: "flex",
            flexDirection: "column",
            gap: 12,
          }}
        >
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
              gap: 10,
              alignItems: "end",
            }}
          >
            <label className="field">
              <span className="field-label text-xs">Confirmed Qty</span>
              <input
                type="text"
                className="input input-sm mono"
                value={confirmedQty}
                onChange={(e) => setConfirmedQty(e.target.value)}
                placeholder="e.g. 100"
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Selling Unit</span>
              <input
                type="text"
                className="input input-sm"
                value={confirmedUnit}
                onChange={(e) => setConfirmedUnit(e.target.value)}
                placeholder="pcs"
              />
            </label>
            <label
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                fontSize: 12.5,
                minHeight: 32,
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={proposeAlias}
                onChange={(e) => setProposeAlias(e.target.checked)}
              />
              <span>Remember phrase as customer alias</span>
            </label>
          </div>

          <div className="desktop-only" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-confirmed"
              disabled={
                busyAction ||
                !selectedCandidate ||
                selectedCandidate.blocked ||
                (line.requires_ocr_confirmation && !ocrCheckedIds[line._id])
              }
              onClick={() => handleConfirmMatch()}
            >
              <CheckCircle2 size={15} aria-hidden="true" />
              Confirm match
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busyAction}
              onClick={() => {
                setClarifyLineIds([line._id]);
                setClarifyOpen(true);
              }}
            >
              <MessageSquareMore size={15} aria-hidden="true" />
              Ask buyer
            </button>
            <button
              type="button"
              className="btn btn-danger"
              disabled={busyAction}
              onClick={() => {
                setExcludeReason("");
                setExcludeModalOpen(true);
              }}
            >
              <Ban size={15} aria-hidden="true" />
              Exclude with reason
            </button>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, paddingBottom: 12 }}>
      {/* Sample Walkthrough Guidance Banner */}
      {isSample && (
        <div
          className="alert alert-primary"
          style={{
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 10,
          }}
          data-testid="sample-walkthrough-banner"
        >
          <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
            <Sparkles size={18} color="var(--color-primary)" style={{ marginTop: 2, flexShrink: 0 }} />
            <div>
              <div style={{ fontWeight: 700, fontSize: 13.5 }}>
                90-Second Guided Walkthrough (Fictional Kestrel Fasteners Data)
              </div>
              <div className="text-xs text-muted">
                1) Compare blocked SS 304 vs verified SS 316 · 2) Inspect OCR/source evidence · 3)
                Apply fictional buyer reply · 4) Review &amp; download SAMPLE quote PDF.
              </div>
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                const targetIds = lines
                  .filter((l) => !isLineResolved(l))
                  .map((l) => l._id);
                setClarifyLineIds(targetIds.length > 0 ? targetIds : lines.map((l) => l._id));
                setClarifyOpen(true);
              }}
            >
              <MessageSquareMore size={14} aria-hidden="true" />
              Open Buyer Reply Step
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={async () => {
                const res = await api.resetSample();
                await queryClient.invalidateQueries();
                if (res.rfq?._id) navigate(`/rfqs/${res.rfq._id}?sample=1`);
              }}
            >
              <RotateCcw size={14} aria-hidden="true" />
              Reset sample
            </button>
          </div>
        </div>
      )}

      {/* Workbench Top Header */}
      <div
        className="card card-padded"
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          flexWrap: "wrap",
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <Link to="/inbox" className="text-xs text-muted">
              Inbox
            </Link>
            <span className="text-xs text-muted">/</span>
            <h1 className="page-title" style={{ fontSize: "1.375rem" }}>
              <span className="mono">{rfq.rfq_number}</span>
            </h1>
            <RfqStatusBadge status={rfq.status} />
          </div>
          <div
            className="text-sm text-muted"
            style={{ display: "flex", gap: 14, marginTop: 4, flexWrap: "wrap" }}
          >
            <span>
              Customer: <strong>{rfq.customer_name || "Buyer Enquiry"}</strong>
            </span>
            <span className="mono">
              Due: {formatDate(rfq.due_date ?? rfq.received_at, me?.workspace?.timezone)}
            </span>
            <span className="mono">
              Reviewed: {stats.confirmed + stats.excluded}/{stats.total}
            </span>
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {canEdit && (
            <label className="btn btn-secondary btn-sm" style={{ cursor: "pointer" }}>
              <FilePlus2 size={14} aria-hidden="true" />
              <span>Add doc</span>
              <input
                type="file"
                accept=".eml,.txt,.csv,.xlsx,.pdf,.png,.jpg,.jpeg"
                style={{ display: "none" }}
                onChange={(e) => handleAddDocument(e.target.files?.[0] ?? null)}
              />
            </label>
          )}
          {canEdit && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={busyAction}
              onClick={async () => {
                setBusyAction(true);
                try {
                  await api.rematchRfq(rfqId);
                  await queryClient.invalidateQueries({ queryKey: ["rfq", rfqId] });
                } catch (err) {
                  handleApiError(err);
                } finally {
                  setBusyAction(false);
                }
              }}
            >
              <RefreshCw size={14} aria-hidden="true" />
              Rematch
            </button>
          )}
          {canEdit && stats.exactReady > 0 && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={busyAction}
              onClick={handleBulkConfirm}
            >
              <CheckCircle2 size={14} aria-hidden="true" />
              Confirm {stats.exactReady} exact
            </button>
          )}
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={jumpNextUnresolved}
            disabled={stats.unresolved === 0}
          >
            <span>Next unresolved</span>
            <ArrowRight size={14} aria-hidden="true" />
          </button>
        </div>
      </div>

      {conflictBanner && (
        <div className="alert alert-conflict" role="alert" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap" }}>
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
            Reload latest state
          </button>
        </div>
      )}

      {actionError && !conflictBanner && (
        <div className="alert alert-conflict" role="alert">
          <AlertCircle size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>{actionError}</div>
        </div>
      )}

      {/* Main 2-Pane Split (switches to single-item view on <=767px mobile) */}
      <div className="workbench-split">
        {/* LEFT PANE: Line Queue */}
        {(!isMobile || !mobileShowDetail) && (
          <section className="card workbench-queue" aria-label="RFQ line queue">
            <div
              style={{
                padding: "10px 12px",
                borderBottom: "1px solid var(--color-border)",
                display: "flex",
                gap: 4,
                flexWrap: "wrap",
              }}
            >
              {(
                [
                  { key: "all", label: `All (${stats.total})` },
                  { key: "unresolved", label: `Unresolved (${stats.unresolved})` },
                  { key: "conflict", label: "Conflicts" },
                  { key: "ocr", label: "OCR" },
                  { key: "confirmed", label: `Confirmed (${stats.confirmed})` },
                ] as const
              ).map((pill) => (
                <button
                  key={pill.key}
                  type="button"
                  className={`btn btn-sm ${
                    queueFilter === pill.key ? "btn-navy" : "btn-ghost"
                  }`}
                  onClick={() => setQueueFilter(pill.key)}
                >
                  {pill.label}
                </button>
              ))}
            </div>

            <div className="workbench-queue-scroll">
              <table className="data-table">
                <thead>
                  {queueTable.getHeaderGroups().map((hg) => (
                    <tr key={hg.id}>
                      {hg.headers.map((header) => (
                        <th key={header.id}>
                          {header.isPlaceholder
                            ? null
                            : flexRender(header.column.columnDef.header, header.getContext())}
                        </th>
                      ))}
                    </tr>
                  ))}
                </thead>
                <tbody>
                  {queueTable.getRowModel().rows.map((row) => {
                    const isSel = row.original._id === selectedLineId;
                    return (
                      <tr
                        key={row.id}
                        className={isSel ? "row-selected" : undefined}
                        style={{ cursor: "pointer" }}
                        onClick={() => selectLineAndFocus(row.original)}
                      >
                        {row.getVisibleCells().map((cell) => (
                          <td key={cell.id}>
                            {flexRender(cell.column.columnDef.cell, cell.getContext())}
                          </td>
                        ))}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {filteredLines.length === 0 && (
                <div className="text-sm text-muted" style={{ padding: 20, textAlign: "center" }}>
                  No lines in this filter.
                </div>
              )}
            </div>
          </section>
        )}

        {/* RIGHT PANE: Selected Line Detail */}
        {(!isMobile || mobileShowDetail) && selectedLine && (
          <section
            aria-label="Selected line verification"
            style={{ display: "flex", flexDirection: "column", gap: 14, minWidth: 0 }}
          >
            {/* Mobile Back + Segmented Tabs */}
            {isMobile && (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <button
                    type="button"
                    className="btn btn-secondary mobile-touch-target"
                    onClick={() => setMobileShowDetail(false)}
                  >
                    <ArrowLeft size={16} aria-hidden="true" />
                    Back to lines
                  </button>
                  <MatchStateBadge state={selectedLine.match_state} />
                </div>

                <div className="mobile-segmented" role="tablist" aria-label="Line inspection tabs">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mobileTab === "request"}
                    className={mobileTab === "request" ? "active" : ""}
                    onClick={() => setMobileTab("request")}
                  >
                    Request
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mobileTab === "candidates"}
                    className={mobileTab === "candidates" ? "active" : ""}
                    onClick={() => setMobileTab("candidates")}
                  >
                    Candidates
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mobileTab === "evidence"}
                    className={mobileTab === "evidence" ? "active" : ""}
                    onClick={() => setMobileTab("evidence")}
                  >
                    Evidence
                  </button>
                </div>
              </div>
            )}

            {/* OCR Manual Verification Guard */}
            {selectedLine.requires_ocr_confirmation && (
              <div className="alert alert-pending" role="alert">
                <ScanLine size={20} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
                <div style={{ flex: 1 }}>
                  <div style={{ fontWeight: 700, marginBottom: 4 }}>
                    Manual OCR Verification Required (Confidence:{" "}
                    <span className="mono">
                      {selectedLine.ocr_confidence
                        ? `${Math.round(Number(selectedLine.ocr_confidence) * 100)}%`
                        : "Low"}
                    </span>
                    )
                  </div>
                  <p className="text-xs" style={{ margin: "0 0 8px" }}>
                    This line was extracted from an image or scanned PDF. Verify the dimensions,
                    grade, and quantity against the source document before confirming a match.
                  </p>
                  <label
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 8,
                      fontWeight: 600,
                      fontSize: 13,
                      cursor: "pointer",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={Boolean(ocrCheckedIds[selectedLine._id])}
                      onChange={(e) =>
                        setOcrCheckedIds((prev) => ({
                          ...prev,
                          [selectedLine._id]: e.target.checked,
                        }))
                      }
                    />
                    <span>I have verified the scanned text and quantities against the source scan</span>
                  </label>
                </div>
              </div>
            )}

            {selectedLine.stale_reason && (
              <div className="alert alert-pending">
                <AlertTriangle size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
                <div>
                  <strong>Match needs re-verification:</strong> {selectedLine.stale_reason}
                </div>
              </div>
            )}

            {selectedLine.match_state === "excluded" && selectedLine.exclusion_reason && (
              <div className="alert alert-neutral" style={{ background: "var(--color-surface-subtle)" }}>
                <Ban size={16} aria-hidden="true" />
                <div>
                  <strong>Excluded from quote:</strong> {selectedLine.exclusion_reason}
                </div>
              </div>
            )}

            {/* Desktop renders both; Mobile switches by segmented tab */}
            {(!isMobile || mobileTab === "request") && renderSourceEvidencePanel(selectedLine)}

            {(!isMobile || mobileTab === "evidence") && isMobile && (
              <div className="card card-padded">
                <h3 className="section-title" style={{ marginBottom: 8 }}>
                  Source Document Evidence
                </h3>
                <div className="text-sm text-muted" style={{ marginBottom: 10 }}>
                  Method: <span className="mono">{selectedLine.extraction_method}</span>
                  {selectedLine.source_location?.page
                    ? ` · Page ${selectedLine.source_location.page}`
                    : ""}
                  {selectedLine.source_location?.bbox
                    ? ` · Bounding Box [${selectedLine.source_location.bbox
                        .map((x) => Math.round(x))
                        .join(", ")}]`
                    : ""}
                </div>
                {lineDoc ? (
                  <button
                    type="button"
                    className="btn btn-secondary mobile-touch-target"
                    onClick={() => handleDownloadSourceDoc(lineDoc._id, lineDoc.filename)}
                  >
                    <Download size={16} aria-hidden="true" />
                    Download {lineDoc.filename}
                  </button>
                ) : (
                  <div className="text-xs text-muted">Extracted from pasted RFQ text/email body.</div>
                )}
              </div>
            )}

            {(!isMobile || mobileTab === "candidates") && renderCandidatesPanel(selectedLine)}

            {/* Mobile sticky safe-area bottom action bar */}
            {isMobile && canEdit && (
              <div className="mobile-sticky-actions">
                <button
                  type="button"
                  className="btn btn-confirmed"
                  disabled={
                    busyAction ||
                    !selectedCandidate ||
                    selectedCandidate.blocked ||
                    (selectedLine.requires_ocr_confirmation && !ocrCheckedIds[selectedLine._id])
                  }
                  onClick={() => handleConfirmMatch()}
                >
                  Confirm
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => {
                    setClarifyLineIds([selectedLine._id]);
                    setClarifyOpen(true);
                  }}
                >
                  Ask buyer
                </button>
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={() => {
                    setExcludeReason("");
                    setExcludeModalOpen(true);
                  }}
                >
                  Exclude
                </button>
              </div>
            )}
          </section>
        )}
      </div>

      {/* Anchored Summary Bar */}
      <div className="workbench-bottom-bar" data-testid="workbench-summary-bar">
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <span
            className={`badge ${stats.unresolved > 0 ? "badge-pending" : "badge-confirmed"}`}
          >
            {stats.unresolved > 0
              ? `${stats.unresolved} unresolved ${stats.unresolved === 1 ? "line" : "lines"}`
              : "All lines resolved"}
          </span>
          <span className="text-xs text-muted mono">
            {stats.confirmed} confirmed · {stats.excluded} excluded
          </span>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}>
          <div style={{ textAlign: "right" }}>
            <div className="text-xs text-muted" style={{ fontWeight: 600 }}>
              {stats.unresolved > 0
                ? "Confirmed items subtotal (partial)"
                : "Confirmed items subtotal"}
            </div>
            <div className="mono" style={{ fontSize: 17, fontWeight: 750 }}>
              {formatCurrency(rfq.confirmed_subtotal ?? "0.00", rfq.currency)}
            </div>
          </div>

          {canEdit && (
            <button
              type="button"
              className="btn btn-primary"
              disabled={busyAction || stats.confirmed === 0}
              onClick={() => {
                if (stats.unresolved > 0) {
                  setPartialReason("");
                  setPartialModalOpen(true);
                } else {
                  handleCreateQuote(false);
                }
              }}
            >
              <span>Review quote</span>
              <ArrowRight size={15} aria-hidden="true" />
            </button>
          )}
        </div>
      </div>

      {/* Buyer Clarification Modal */}
      <ClarificationModal
        open={clarifyOpen}
        onClose={() => setClarifyOpen(false)}
        rfqId={rfqId}
        lines={lines}
        initialLineIds={clarifyLineIds}
        isSample={isSample}
        sampleSuggestedReply={sampleReply}
        existingClarification={openClarification}
      />

      {/* Exclude Modal */}
      <Modal
        open={excludeModalOpen}
        onClose={() => setExcludeModalOpen(false)}
        title={`Exclude Line ${selectedLine?.line_no ?? ""}`}
        subtitle="Excluded lines remain documented in audit history and partial quote notes"
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setExcludeModalOpen(false)}
            >
              Cancel
            </button>
            <button
              type="submit"
              form="exclude-line-form"
              className="btn btn-danger"
              disabled={busyAction || excludeReason.trim().length < 3}
            >
              Confirm Exclude
            </button>
          </>
        }
      >
        <form id="exclude-line-form" onSubmit={handleExcludeSubmit}>
          <label className="field">
            <span className="field-label">Reason for excluding this line *</span>
            <textarea
              className="textarea"
              required
              minLength={3}
              placeholder="e.g. Custom alloy not stocked; buyer declined SS 304 alternative."
              value={excludeReason}
              onChange={(e) => setExcludeReason(e.target.value)}
            />
          </label>
        </form>
      </Modal>

      {/* Partial Quote Guard Modal */}
      <Modal
        open={partialModalOpen}
        onClose={() => setPartialModalOpen(false)}
        title="Unresolved Lines Remaining — Create Partial Quote?"
        subtitle="Full quotation cannot proceed while lines remain unconfirmed or awaiting clarification"
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setPartialModalOpen(false)}
            >
              Go back &amp; resolve lines
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={busyAction || partialReason.trim().length < 5}
              onClick={() => handleCreateQuote(true)}
            >
              Create Partial Quote ({stats.confirmed} items)
            </button>
          </>
        }
      >
        <div className="alert alert-pending" style={{ marginBottom: 14 }}>
          <AlertTriangle size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>
            <strong>{stats.unresolved} unresolved lines</strong> will be omitted from this draft
            quote and clearly listed in the partial quote summary.
          </div>
        </div>
        <label className="field">
          <span className="field-label">Explicit Partial Quote Reason *</span>
          <textarea
            className="textarea"
            required
            placeholder="e.g. Quoting confirmed M8/M10 hardware immediately while awaiting buyer grade confirmation on Line 2."
            value={partialReason}
            onChange={(e) => setPartialReason(e.target.value)}
          />
        </label>
      </Modal>

      {/* Split / Merge Lines Modal */}
      <Modal
        open={splitMergeOpen}
        onClose={() => setSplitMergeOpen(false)}
        title={`Split or Merge Line ${selectedLine?.line_no ?? ""}`}
        subtitle="Fix merged table rows or multi-line wrapped OCR cells before matching"
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setSplitMergeOpen(false)}
            >
              Cancel
            </button>
            <button type="submit" form="split-merge-form" className="btn btn-primary" disabled={busyAction}>
              <Layers size={15} aria-hidden="true" />
              Apply {splitMode === "split" ? "Split" : "Merge"}
            </button>
          </>
        }
      >
        <form
          id="split-merge-form"
          onSubmit={handleSplitMerge}
          style={{ display: "flex", flexDirection: "column", gap: 12 }}
        >
          <div style={{ display: "flex", gap: 8 }}>
            <button
              type="button"
              className={`btn btn-sm ${splitMode === "split" ? "btn-primary" : "btn-secondary"}`}
              onClick={() => setSplitMode("split")}
            >
              Split into multiple lines
            </button>
            <button
              type="button"
              className={`btn btn-sm ${splitMode === "merge" ? "btn-primary" : "btn-secondary"}`}
              onClick={() => setSplitMode("merge")}
            >
              Merge with another line
            </button>
          </div>

          {splitMode === "split" ? (
            <label className="field">
              <span className="field-label">Split Texts (one line per item)</span>
              <textarea
                className="textarea mono"
                rows={4}
                value={splitLinesText}
                onChange={(e) => setSplitLinesText(e.target.value)}
              />
            </label>
          ) : (
            <label className="field">
              <span className="field-label">Select second line to merge into Line {selectedLine?.line_no}</span>
              <select
                className="select"
                value={mergeTargetLineId}
                onChange={(e) => setMergeTargetLineId(e.target.value)}
              >
                <option value="">Choose line...</option>
                {lines
                  .filter((l) => l._id !== selectedLine?._id)
                  .map((l) => (
                    <option key={l._id} value={l._id}>
                      Line {l.line_no}: {l.raw_text.slice(0, 60)}
                    </option>
                  ))}
              </select>
            </label>
          )}

          <label className="field">
            <span className="field-label">Audit Reason *</span>
            <input
              type="text"
              required
              className="input"
              placeholder="e.g. Wrapped PDF table description"
              value={splitMergeReason}
              onChange={(e) => setSplitMergeReason(e.target.value)}
            />
          </label>
        </form>
      </Modal>
    </div>
  );
};
