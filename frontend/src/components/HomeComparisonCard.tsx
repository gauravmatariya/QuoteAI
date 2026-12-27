import React, { useState } from "react";
import { AlertOctagon, CheckCircle2, FileSpreadsheet } from "lucide-react";
import type { MatchCandidate } from "../types/api";
import { AttributeComparisonTable } from "./AttributeComparisonTable";

const CANDIDATE_304: MatchCandidate = {
  product_id: "demo-304",
  sku: "FST-HEX-M8-40-304",
  mpn: "DIN933-M8x40-A2",
  brand: "Kestrel Fasteners",
  name: "Hex Bolt M8 x 40mm Stainless Steel 304 (DIN 933)",
  family: "fastener",
  rank: 2,
  score: 0.89,
  match_channel: "spec_hybrid_tf_idf",
  blocked: true,
  block_reasons: [
    "GRADE_CONFLICT: Buyer requested SS 316, candidate is SS 304 (lower corrosion resistance — cannot auto-substitute).",
  ],
  missing_fields: [],
  reason_codes: ["DIAMETER_EXACT", "LENGTH_EXACT", "GRADE_MISMATCH"],
  unit_conversion_note: "Pack multiple 50 pcs/box (2 boxes = 100 pcs)",
  converted_pieces: "100",
  feature_contributions: {
    dimensions: 0.4,
    head_style: 0.25,
    material: 0.15,
    text_similarity: 0.09,
  },
  attribute_comparisons: [
    {
      attribute: "diameter",
      requested_value: "M8",
      candidate_value: "M8",
      status: "exact",
    },
    {
      attribute: "length",
      requested_value: "40 mm",
      candidate_value: "40 mm",
      status: "exact",
    },
    {
      attribute: "material",
      requested_value: "Stainless Steel",
      candidate_value: "Stainless Steel",
      status: "exact",
    },
    {
      attribute: "grade",
      requested_value: "SS 316",
      candidate_value: "SS 304",
      status: "different",
      note: "Hard gate: SS 304 cannot replace SS 316 without buyer sign-off",
    },
    {
      attribute: "quantity_pack",
      requested_value: "2 boxes",
      candidate_value: "100 pcs (50 pcs/box)",
      status: "converted",
    },
  ],
};

const CANDIDATE_316: MatchCandidate = {
  product_id: "demo-316",
  sku: "FST-HEX-M8-40-316",
  mpn: "DIN933-M8x40-A4",
  brand: "Kestrel Fasteners",
  name: "Hex Bolt M8 x 40mm Stainless Steel 316 (DIN 933)",
  family: "fastener",
  rank: 1,
  score: 0.98,
  match_channel: "exact_spec_gate",
  blocked: false,
  block_reasons: [],
  missing_fields: [],
  reason_codes: ["DIAMETER_EXACT", "LENGTH_EXACT", "GRADE_EXACT", "UNIT_CONVERTED"],
  unit_conversion_note: "Pack multiple 50 pcs/box (2 boxes = 100 pcs)",
  converted_pieces: "100",
  feature_contributions: {
    dimensions: 0.35,
    grade: 0.3,
    head_style: 0.2,
    text_similarity: 0.13,
  },
  attribute_comparisons: [
    {
      attribute: "diameter",
      requested_value: "M8",
      candidate_value: "M8",
      status: "exact",
    },
    {
      attribute: "length",
      requested_value: "40 mm",
      candidate_value: "40 mm",
      status: "exact",
    },
    {
      attribute: "material",
      requested_value: "Stainless Steel",
      candidate_value: "Stainless Steel",
      status: "exact",
    },
    {
      attribute: "grade",
      requested_value: "SS 316",
      candidate_value: "SS 316",
      status: "exact",
    },
    {
      attribute: "quantity_pack",
      requested_value: "2 boxes",
      candidate_value: "100 pcs (50 pcs/box)",
      status: "converted",
    },
  ],
};

export const HomeComparisonCard: React.FC = () => {
  const [selectedSku, setSelectedSku] = useState<"304" | "316">("304");
  const activeCandidate = selectedSku === "304" ? CANDIDATE_304 : CANDIDATE_316;

  return (
    <div className="card" style={{ overflow: "hidden" }} data-testid="home-comparison-card">
      <div
        className="card-header"
        style={{ background: "var(--color-navy)", color: "#FFFFFF", borderBottom: "none" }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
          <FileSpreadsheet size={16} aria-hidden="true" style={{ flexShrink: 0 }} />
          <span className="text-xs" style={{ fontWeight: 600, letterSpacing: "0.03em", color: "#cbd5e1" }}>
            LIVE SPEC-GATE EXAMPLE
          </span>
        </div>
        <span className="badge badge-neutral mono" style={{ background: "rgba(255,255,255,0.12)", color: "#fff", borderColor: "transparent" }}>
          Line 1 · Email Intake
        </span>
      </div>

      <div style={{ padding: 18, display: "flex", flexDirection: "column", gap: 14 }}>
        <div
          style={{
            padding: "10px 14px",
            background: "var(--color-canvas)",
            border: "1px solid var(--color-border)",
            borderRadius: "var(--radius-md)",
          }}
        >
          <div className="text-xs text-muted" style={{ fontWeight: 600, marginBottom: 4 }}>
            BUYER ENQUIRY TEXT
          </div>
          <div className="mono" style={{ fontSize: 14, fontWeight: 600, color: "var(--color-ink)" }}>
            "M8 x 40 SS 316 hex bolt, 2 boxes"
          </div>
        </div>

        {/* Interactive candidate switcher */}
        <div
          role="tablist"
          aria-label="Compare catalogue candidates"
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr",
            gap: 8,
          }}
        >
          <button
            type="button"
            role="tab"
            aria-selected={selectedSku === "304"}
            onClick={() => setSelectedSku("304")}
            style={{
              display: "flex",
              flexDirection: "column",
              alignItems: "flex-start",
              gap: 4,
              padding: "10px 12px",
              borderRadius: "var(--radius-md)",
              border:
                selectedSku === "304"
                  ? "1.5px solid var(--color-conflict)"
                  : "1px solid var(--color-border)",
              background:
                selectedSku === "304" ? "var(--color-conflict-soft)" : "var(--color-surface)",
              textAlign: "left",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 6, width: "100%", justifyContent: "space-between" }}>
              <span className="mono text-xs" style={{ fontWeight: 700 }}>
                FST-HEX-M8-40-304
              </span>
              <span className="badge badge-conflict">
                <AlertOctagon size={11} aria-hidden="true" />
                Blocked
              </span>
            </div>
            <span className="text-xs text-muted">SS 304 · Grade conflict</span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={selectedSku === "316"}
            onClick={() => setSelectedSku("316")}
            style={{
              display: "flex",
              flexDirection: "column",
              alignItems: "flex-start",
              gap: 4,
              padding: "10px 12px",
              borderRadius: "var(--radius-md)",
              border:
                selectedSku === "316"
                  ? "1.5px solid var(--color-confirmed)"
                  : "1px solid var(--color-border)",
              background:
                selectedSku === "316" ? "var(--color-confirmed-soft)" : "var(--color-surface)",
              textAlign: "left",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 6, width: "100%", justifyContent: "space-between" }}>
              <span className="mono text-xs" style={{ fontWeight: 700 }}>
                FST-HEX-M8-40-316
              </span>
              <span className="badge badge-confirmed">
                <CheckCircle2 size={11} aria-hidden="true" />
                Verified
              </span>
            </div>
            <span className="text-xs text-muted">SS 316 · 100 pcs converted</span>
          </button>
        </div>

        <AttributeComparisonTable candidate={activeCandidate} compact />
      </div>
    </div>
  );
};
