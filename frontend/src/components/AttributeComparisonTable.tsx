import React from "react";
import { AlertOctagon, ArrowLeftRight } from "lucide-react";
import type { MatchCandidate } from "../types/api";
import { AttributeStatusBadge } from "./StatusBadge";

interface AttributeComparisonTableProps {
  candidate: MatchCandidate;
  compact?: boolean;
}

export const AttributeComparisonTable: React.FC<AttributeComparisonTableProps> = ({
  candidate,
  compact = false,
}) => {
  const isBlocked = candidate.blocked || candidate.block_reasons.length > 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {/* Forbidden conflicts MUST be surfaced ABOVE score/match details */}
      {isBlocked && (
        <div
          className="alert alert-conflict"
          role="alert"
          data-testid={`conflict-banner-${candidate.sku}`}
        >
          <AlertOctagon size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>
            <div style={{ fontWeight: 700, marginBottom: 4 }}>
              Blocked Candidate — Hard Spec Conflict
            </div>
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
              {candidate.block_reasons.map((reason, idx) => (
                <li key={idx}>{reason}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {candidate.unit_conversion_note && (
        <div className="alert alert-primary" style={{ padding: "8px 12px" }}>
          <ArrowLeftRight size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div className="text-sm">
            <strong>Unit conversion:</strong> {candidate.unit_conversion_note}
            {candidate.converted_pieces ? (
              <span className="mono" style={{ marginLeft: 6, fontWeight: 600 }}>
                ({candidate.converted_pieces} pcs)
              </span>
            ) : null}
          </div>
        </div>
      )}

      <div className="table-wrap">
        <table className={compact ? "data-table data-table--compact" : "data-table"}>
          <thead>
            <tr>
              <th>Attribute</th>
              <th>Buyer Requested</th>
              <th>Catalogue Candidate</th>
              <th>Verification</th>
            </tr>
          </thead>
          <tbody>
            {candidate.attribute_comparisons.length === 0 ? (
              <tr>
                <td style={{ fontWeight: 600 }}>Catalogue Code</td>
                <td className="mono">{candidate.sku}</td>
                <td className="mono">
                  {candidate.sku}
                  <div
                    style={{
                      fontFamily: "var(--font-sans)",
                      fontSize: 11.5,
                      color: "var(--color-ink-secondary)",
                      marginTop: 2,
                    }}
                  >
                    Matched via {candidate.match_channel.replace(/_/g, " ")}
                  </div>
                </td>
                <td>
                  <AttributeStatusBadge status="exact" />
                </td>
              </tr>
            ) : (
              candidate.attribute_comparisons.map((row) => {
                const isDiff = row.status === "different";
                return (
                  <tr
                    key={row.attribute}
                    style={
                      isDiff
                        ? {
                            backgroundColor: "var(--color-conflict-soft)",
                          }
                        : undefined
                    }
                  >
                    <td style={{ fontWeight: 600, textTransform: "capitalize" }}>
                      {row.attribute.replace(/_/g, " ")}
                    </td>
                    <td className="mono">{row.requested_value ?? "—"}</td>
                    <td
                      className="mono"
                      data-testid={
                        isDiff ? `conflict-cell-${row.attribute.toLowerCase()}` : undefined
                      }
                      style={
                        isDiff
                          ? {
                              color: "var(--color-conflict)",
                              fontWeight: 700,
                              borderLeft: "3px solid var(--color-conflict)",
                            }
                          : undefined
                      }
                    >
                      {row.candidate_value ?? "—"}
                      {row.note ? (
                        <div
                          style={{
                            fontFamily: "var(--font-sans)",
                            fontSize: 11.5,
                            color: isDiff
                              ? "var(--color-conflict)"
                              : "var(--color-ink-secondary)",
                            marginTop: 2,
                            fontWeight: 500,
                          }}
                        >
                          {row.note}
                        </div>
                      ) : null}
                    </td>
                    <td>
                      <AttributeStatusBadge status={row.status} />
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {!compact && Object.keys(candidate.feature_contributions || {}).length > 0 && (
        <details style={{ fontSize: 13 }}>
          <summary
            style={{
              cursor: "pointer",
              color: "var(--color-ink-secondary)",
              fontWeight: 600,
              userSelect: "none",
            }}
          >
            Match score transparency ({Math.round(candidate.score * 100)}% via{" "}
            <span className="mono">{candidate.match_channel}</span>)
          </summary>
          <div
            style={{
              marginTop: 8,
              padding: 12,
              background: "var(--color-canvas)",
              borderRadius: "var(--radius-sm)",
              border: "1px solid var(--color-border)",
              display: "flex",
              flexWrap: "wrap",
              gap: 10,
            }}
          >
            {Object.entries(candidate.feature_contributions).map(([k, v]) => (
              <span key={k} className="badge badge-neutral mono">
                {k}: {(v * 100).toFixed(0)}%
              </span>
            ))}
          </div>
        </details>
      )}
    </div>
  );
};
