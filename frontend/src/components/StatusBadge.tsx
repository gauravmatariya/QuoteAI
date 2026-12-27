import React from "react";
import {
  AlertOctagon,
  AlertTriangle,
  ArrowLeftRight,
  Ban,
  CheckCircle2,
  Clock,
  Eye,
  FileCheck2,
  FileEdit,
  HelpCircle,
  MessageSquareMore,
  SearchX,
  Send,
  ShieldAlert,
  Sparkles,
  XCircle,
} from "lucide-react";
import type { AttributeStatus, MatchState, QuoteStatus } from "../types/api";

const MATCH_STATE_CONFIG: Record<
  MatchState,
  { label: string; tone: string; Icon: React.FC<{ size?: number }> }
> = {
  exact_candidate: {
    label: "Exact candidate",
    tone: "badge-primary",
    Icon: Sparkles,
  },
  needs_confirmation: {
    label: "Needs review",
    tone: "badge-pending",
    Icon: Eye,
  },
  conflict: {
    label: "Spec conflict",
    tone: "badge-conflict",
    Icon: AlertOctagon,
  },
  no_match: {
    label: "No match",
    tone: "badge-conflict",
    Icon: SearchX,
  },
  confirmed: {
    label: "Confirmed",
    tone: "badge-confirmed",
    Icon: CheckCircle2,
  },
  clarification_pending: {
    label: "Clarification pending",
    tone: "badge-pending",
    Icon: MessageSquareMore,
  },
  excluded: {
    label: "Excluded",
    tone: "badge-neutral",
    Icon: Ban,
  },
};

export const MatchStateBadge: React.FC<{ state: MatchState }> = ({ state }) => {
  const cfg = MATCH_STATE_CONFIG[state] ?? {
    label: state,
    tone: "badge-neutral",
    Icon: HelpCircle,
  };
  const { Icon } = cfg;
  return (
    <span className={`badge ${cfg.tone}`}>
      <Icon size={13} aria-hidden="true" />
      <span>{cfg.label}</span>
    </span>
  );
};

const QUOTE_STATUS_CONFIG: Record<
  QuoteStatus,
  { label: string; tone: string; Icon: React.FC<{ size?: number }> }
> = {
  draft: { label: "Draft", tone: "badge-neutral", Icon: FileEdit },
  review_required: { label: "Review required", tone: "badge-pending", Icon: ShieldAlert },
  submitted: { label: "Pending approval", tone: "badge-pending", Icon: Clock },
  changes_requested: { label: "Changes requested", tone: "badge-conflict", Icon: AlertTriangle },
  approved: { label: "Approved", tone: "badge-confirmed", Icon: CheckCircle2 },
  issued: { label: "Issued", tone: "badge-primary", Icon: FileCheck2 },
  superseded: { label: "Superseded", tone: "badge-neutral", Icon: Ban },
  expired: { label: "Expired", tone: "badge-pending", Icon: Clock },
  accepted: { label: "Accepted", tone: "badge-confirmed", Icon: CheckCircle2 },
  declined: { label: "Declined", tone: "badge-conflict", Icon: XCircle },
};

export const QuoteStatusBadge: React.FC<{ status: QuoteStatus }> = ({ status }) => {
  const cfg = QUOTE_STATUS_CONFIG[status] ?? {
    label: status,
    tone: "badge-neutral",
    Icon: HelpCircle,
  };
  const { Icon } = cfg;
  return (
    <span className={`badge ${cfg.tone}`}>
      <Icon size={13} aria-hidden="true" />
      <span>{cfg.label}</span>
    </span>
  );
};

const ATTR_CONFIG: Record<
  AttributeStatus,
  { label: string; tone: string; Icon: React.FC<{ size?: number }> }
> = {
  exact: { label: "Exact", tone: "badge-confirmed", Icon: CheckCircle2 },
  converted: { label: "Converted", tone: "badge-primary", Icon: ArrowLeftRight },
  missing: { label: "Missing", tone: "badge-pending", Icon: HelpCircle },
  different: { label: "Different", tone: "badge-conflict", Icon: AlertOctagon },
};

export const AttributeStatusBadge: React.FC<{ status: AttributeStatus }> = ({ status }) => {
  const cfg = ATTR_CONFIG[status] ?? ATTR_CONFIG.missing;
  const { Icon } = cfg;
  return (
    <span className={`badge ${cfg.tone}`}>
      <Icon size={12} aria-hidden="true" />
      <span>{cfg.label}</span>
    </span>
  );
};

export const RfqStatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const map: Record<string, { label: string; tone: string; Icon: React.FC<{ size?: number }> }> = {
    intake: { label: "Intake", tone: "badge-neutral", Icon: Clock },
    reviewing: { label: "In review", tone: "badge-pending", Icon: Eye },
    awaiting_clarification: {
      label: "Awaiting buyer",
      tone: "badge-pending",
      Icon: MessageSquareMore,
    },
    ready_for_quote: { label: "Ready to quote", tone: "badge-confirmed", Icon: CheckCircle2 },
    quoted: { label: "Quoted", tone: "badge-primary", Icon: Send },
  };
  const cfg = map[status] ?? { label: status, tone: "badge-neutral", Icon: HelpCircle };
  const { Icon } = cfg;
  return (
    <span className={`badge ${cfg.tone}`}>
      <Icon size={13} aria-hidden="true" />
      <span>{cfg.label}</span>
    </span>
  );
};
