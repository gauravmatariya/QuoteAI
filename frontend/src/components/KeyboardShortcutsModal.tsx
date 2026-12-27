import React from "react";
import { ShieldCheck } from "lucide-react";
import { Modal } from "./Modal";

interface KeyboardShortcutsModalProps {
  open: boolean;
  onClose: () => void;
}

const SHORTCUTS = [
  { key: "j / ↓", scope: "RFQ Workbench", action: "Move to next line in queue" },
  { key: "k / ↑", scope: "RFQ Workbench", action: "Move to previous line in queue" },
  { key: "n", scope: "RFQ Workbench", action: "Jump to next unresolved line" },
  { key: "a", scope: "RFQ Workbench", action: "Open Ask buyer clarification draft for current line" },
  { key: "e", scope: "RFQ Workbench", action: "Open Exclude line dialog" },
  { key: "/", scope: "App Shell", action: "Focus search bar" },
  { key: "?", scope: "Anywhere", action: "Open keyboard shortcuts guide" },
  { key: "Esc", scope: "Anywhere", action: "Close open dialog or drawer" },
];

export const KeyboardShortcutsModal: React.FC<KeyboardShortcutsModalProps> = ({
  open,
  onClose,
}) => {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Keyboard shortcuts & review safeguards"
      subtitle="Speed up line triage without risking accidental commits"
      footer={
        <button type="button" className="btn btn-primary" onClick={onClose}>
          Close
        </button>
      }
    >
      <div className="alert alert-primary" style={{ marginBottom: 16 }}>
        <ShieldCheck size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
        <div>
          <strong>Safety guarantee:</strong> Keyboard shortcuts never auto-approve or issue a
          quotation. Financial approvals, OCR verification, and blocked conflict overrides always
          require explicit mouse or focused button confirmation.
        </div>
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Shortcut</th>
              <th>Screen</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {SHORTCUTS.map((s) => (
              <tr key={s.key + s.action}>
                <td>
                  <kbd
                    className="mono"
                    style={{
                      display: "inline-block",
                      padding: "2px 8px",
                      background: "var(--color-surface-subtle)",
                      border: "1px solid var(--color-border-strong)",
                      borderRadius: 6,
                      fontSize: 12,
                      fontWeight: 600,
                    }}
                  >
                    {s.key}
                  </kbd>
                </td>
                <td className="text-muted">{s.scope}</td>
                <td>{s.action}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Modal>
  );
};
