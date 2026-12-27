import React from "react";
import { LockKeyhole } from "lucide-react";
import { Modal } from "./Modal";
import { useRouter } from "../lib/router";

interface SessionExpiredModalProps {
  open: boolean;
  onClose: () => void;
}

export const SessionExpiredModal: React.FC<SessionExpiredModalProps> = ({ open, onClose }) => {
  const { navigate, pathname, search } = useRouter();
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Session expired"
      subtitle="Your security session timed out and could not be refreshed automatically."
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Dismiss
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              onClose();
              navigate(`/login?next=${encodeURIComponent(pathname + search)}`);
            }}
          >
            Sign in again
          </button>
        </>
      }
    >
      <div className="alert alert-pending">
        <LockKeyhole size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
        <div>
          To protect tenant pricing and customer records, QuoteAI expires inactive sessions.
          Sign in again to resume where you left off.
        </div>
      </div>
    </Modal>
  );
};
