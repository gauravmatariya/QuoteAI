import React, { useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Upload,
} from "lucide-react";
import { api, apiFetchBlob, QuoteAIApiError, triggerBlobDownload } from "../lib/api";
import { queryClient } from "../lib/hooks";
import type { CatalogImportPreview } from "../types/api";
import { Modal } from "./Modal";

interface ImportWizardModalProps {
  open: boolean;
  onClose: () => void;
}

const TARGET_FIELDS = [
  "sku",
  "name",
  "description",
  "family",
  "mpn",
  "brand",
  "standard",
  "material",
  "grade",
  "thread",
  "finish",
  "head_style",
  "selling_unit",
  "moq",
  "pack_multiple",
  "standard_price",
  "cost",
  "currency",
];

export const ImportWizardModal: React.FC<ImportWizardModalProps> = ({ open, onClose }) => {
  const [file, setFile] = useState<File | null>(null);
  const [selectedSheet, setSelectedSheet] = useState("");
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<CatalogImportPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [committedMessage, setCommittedMessage] = useState<string | null>(null);

  const resetAll = () => {
    setFile(null);
    setSelectedSheet("");
    setMapping({});
    setPreview(null);
    setError(null);
    setCommittedMessage(null);
  };

  const handleClose = () => {
    resetAll();
    onClose();
  };

  const handleDownloadTemplate = async (format: "csv" | "xlsx") => {
    try {
      const { blob, filename } = await apiFetchBlob(`/products/template?format=${format}`);
      triggerBlobDownload(blob, filename || `quoteai-catalog-template.${format}`);
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Could not download template.");
    }
  };

  const runPreview = async (targetFile: File, sheet?: string, colMap?: Record<string, string>) => {
    setError(null);
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", targetFile);
      if (sheet) fd.append("sheet_name", sheet);
      if (colMap && Object.keys(colMap).length > 0) {
        fd.append("column_mapping", JSON.stringify(colMap));
      }
      const res = await api.previewCatalogImport(fd);
      setPreview(res);
      setSelectedSheet(res.selected_sheet ?? "");
      setMapping(res.column_mapping ?? {});
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Import preview failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleCommit = async () => {
    if (!preview) return;
    setError(null);
    setBusy(true);
    try {
      const batch = await api.commitCatalogImport(preview.batch_id);
      await queryClient.invalidateQueries({ queryKey: ["products"] });
      await queryClient.invalidateQueries({ queryKey: ["import-batches"] });
      setCommittedMessage(
        `Committed batch v${batch.version_num} (${batch.diff_summary.created ?? preview.diff_summary.to_create} created, ${batch.diff_summary.updated ?? preview.diff_summary.to_update} updated).`
      );
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Atomic commit failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title="Catalogue CSV / XLSX Import Wizard"
      subtitle="Preview sheet mapping, validate SKUs & Decimal prices, then commit atomically"
      size="lg"
      footer={
        committedMessage ? (
          <button type="button" className="btn btn-primary" onClick={handleClose}>
            Done
          </button>
        ) : (
          <>
            <button type="button" className="btn btn-secondary" onClick={handleClose}>
              Cancel
            </button>
            {preview && (
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || preview.errors.length > 0}
                onClick={handleCommit}
              >
                {busy
                  ? "Committing..."
                  : `Commit ${preview.diff_summary.to_create + preview.diff_summary.to_update} changes`}
              </button>
            )}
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

      {committedMessage ? (
        <div className="alert alert-confirmed">
          <CheckCircle2 size={18} aria-hidden="true" />
          <div>{committedMessage}</div>
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {/* Step 1: Template & File Upload */}
          <div
            className="card card-padded"
            style={{
              background: "var(--color-canvas)",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
              flexWrap: "wrap",
            }}
          >
            <div>
              <div style={{ fontWeight: 700, fontSize: 14 }}>1. Download template or select spreadsheet</div>
              <div className="text-xs text-muted">
                Leading-zero SKUs (e.g. <code className="mono">00128</code>) are preserved as
                exact text.
              </div>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => handleDownloadTemplate("csv")}
              >
                <Download size={13} aria-hidden="true" /> CSV Template
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => handleDownloadTemplate("xlsx")}
              >
                <FileSpreadsheet size={13} aria-hidden="true" /> XLSX Template
              </button>
              <label className="btn btn-primary btn-sm" style={{ cursor: "pointer" }}>
                <Upload size={13} aria-hidden="true" />
                <span>{file ? file.name : "Choose CSV / XLSX"}</span>
                <input
                  type="file"
                  accept=".csv,.xlsx"
                  style={{ display: "none" }}
                  onChange={(e) => {
                    const picked = e.target.files?.[0] ?? null;
                    setFile(picked);
                    if (picked) runPreview(picked);
                  }}
                />
              </label>
            </div>
          </div>

          {preview && (
            <>
              {/* Step 2: Sheet & Column Mapping */}
              <div className="card card-padded" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <div style={{ fontWeight: 700, fontSize: 14 }}>2. Sheet &amp; Column Mapping</div>
                  {preview.sheets && preview.sheets.length > 1 && (
                    <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 13 }}>
                      <span>Sheet:</span>
                      <select
                        className="select select-sm"
                        value={selectedSheet}
                        onChange={(e) => {
                          setSelectedSheet(e.target.value);
                          if (file) runPreview(file, e.target.value, mapping);
                        }}
                      >
                        {preview.sheets.map((s) => (
                          <option key={s} value={s}>
                            {s}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                </div>

                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                    gap: 8,
                  }}
                >
                  {TARGET_FIELDS.map((field) => (
                    <label key={field} className="field">
                      <span className="field-label text-xs mono">{field}</span>
                      <select
                        className="select select-sm"
                        value={mapping[field] ?? ""}
                        onChange={(e) => {
                          setMapping((m) => ({ ...m, [field]: e.target.value }));
                        }}
                      >
                        <option value="">(Unmapped)</option>
                        {preview.detected_columns.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>
                    </label>
                  ))}
                </div>

                <div>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={busy || !file}
                    onClick={() => file && runPreview(file, selectedSheet, mapping)}
                  >
                    Re-run Dry-Run Diff with Updated Mapping
                  </button>
                </div>
              </div>

              {/* Step 3: Dry-run Diff & Validation Report */}
              <div className="card card-padded" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div style={{ fontWeight: 700, fontSize: 14 }}>3. Dry-Run Diff &amp; Validation</div>
                <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                  <span className="badge badge-confirmed mono">
                    +{preview.diff_summary.to_create} to create
                  </span>
                  <span className="badge badge-primary mono">
                    ~{preview.diff_summary.to_update} to update
                  </span>
                  <span className="badge badge-neutral mono">
                    ={preview.diff_summary.unchanged} unchanged
                  </span>
                  <span
                    className={`badge mono ${
                      preview.errors.length > 0 ? "badge-conflict" : "badge-confirmed"
                    }`}
                  >
                    {preview.errors.length} validation errors
                  </span>
                </div>

                {preview.diff_summary.duplicate_skus &&
                  preview.diff_summary.duplicate_skus.length > 0 && (
                    <div className="alert alert-conflict">
                      <AlertTriangle size={16} aria-hidden="true" />
                      <div>
                        <strong>Duplicate SKUs in file:</strong>{" "}
                        <span className="mono">{preview.diff_summary.duplicate_skus.join(", ")}</span>
                      </div>
                    </div>
                  )}

                {preview.errors.length > 0 && (
                  <div className="table-wrap" style={{ maxHeight: 180 }}>
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Row</th>
                          <th>Field</th>
                          <th>Error</th>
                        </tr>
                      </thead>
                      <tbody>
                        {preview.errors.map((errRow, i) => (
                          <tr key={i}>
                            <td className="mono">{errRow.row}</td>
                            <td className="mono">{errRow.field ?? "—"}</td>
                            <td style={{ color: "var(--color-conflict)" }}>{errRow.message}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}
    </Modal>
  );
};
