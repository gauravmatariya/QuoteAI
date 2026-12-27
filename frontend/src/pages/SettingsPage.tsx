import React, { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertCircle,
  Building2,
  CheckCircle2,
  Database,
  FileText,
  History,
  Info,
  Link2,
  Plus,
  RefreshCw,
  Save,
  Shield,
  Trash2,
  Upload,
  Users,
} from "lucide-react";
import { api, QuoteAIApiError } from "../lib/api";
import { formatDateTime } from "../lib/format";
import {
  canManageWorkspaceSettings,
  hasAnyRole,
  queryClient,
  useAuditEvents,
  useIntegrations,
  useMe,
} from "../lib/hooks";
import type { Role, WorkspaceInvitation, WorkspaceMember } from "../types/api";

const ALL_ROLES: Role[] = ["owner", "catalog_manager", "sales_rep", "approver", "viewer"];

export const SettingsPage: React.FC = () => {
  const { data: me } = useMe(true);
  const isOwner = canManageWorkspaceSettings(me?.roles);
  const canViewAudit = hasAnyRole(me?.roles, "owner", "approver");
  const ws = me?.workspace;

  const [tab, setTab] = useState<
    "organization" | "team" | "integrations" | "audit" | "retention"
  >("organization");

  const [banner, setBanner] = useState<{ tone: "confirmed" | "conflict"; text: string } | null>(
    null
  );
  const [busy, setBusy] = useState(false);

  // Org profile state
  const [orgForm, setOrgForm] = useState({
    name: "",
    quote_prefix: "QAI",
    default_currency: "INR",
    timezone: "Asia/Kolkata",
    validity_days: 30,
    gstin: "",
    address: "",
    contact_email: "",
    contact_phone: "",
    bank_details: "",
    termsText: "",
    min_margin_pct: "18.00",
    max_discount_pct: "10.00",
    max_auto_quote_total: "250000.00",
    solo_self_approve_allowed: true,
    require_distinct_approver: false,
    require_approval_on_stale_stock: true,
    stock_stale_hours: 48,
    tax_components: [{ name: "CGST", rate_pct: "9.00" }, { name: "SGST", rate_pct: "9.00" }],
    retention_days: 365,
  });

  useEffect(() => {
    if (!ws) return;
    setOrgForm({
      name: ws.name,
      quote_prefix: ws.quote_prefix,
      default_currency: ws.default_currency,
      timezone: ws.timezone,
      validity_days: ws.validity_days,
      gstin: ws.gstin ?? "",
      address: ws.address ?? "",
      contact_email: ws.contact_email ?? "",
      contact_phone: ws.contact_phone ?? "",
      bank_details: ws.bank_details ?? "",
      termsText: (ws.standard_terms ?? []).join("\n"),
      min_margin_pct: ws.approval_policy?.min_margin_pct ?? "18.00",
      max_discount_pct: ws.approval_policy?.max_discount_pct ?? "10.00",
      max_auto_quote_total: ws.approval_policy?.max_auto_quote_total ?? "250000.00",
      solo_self_approve_allowed: ws.approval_policy?.solo_self_approve_allowed ?? true,
      require_distinct_approver: ws.approval_policy?.require_distinct_approver ?? false,
      require_approval_on_stale_stock:
        ws.approval_policy?.require_approval_on_stale_stock ?? true,
      stock_stale_hours: ws.approval_policy?.stock_stale_hours ?? 48,
      tax_components:
        ws.tax_components?.length > 0
          ? ws.tax_components
          : [{ name: "GST", rate_pct: "18.00" }],
      retention_days: (ws as unknown as { retention_days?: number }).retention_days ?? 365,
    });
  }, [ws]);

  // Team
  const { data: membersData } = useQuery({
    queryKey: ["members"],
    queryFn: () => api.listMembers(),
    enabled: tab === "team",
  });
  const members: WorkspaceMember[] = Array.isArray(membersData)
    ? membersData
    : membersData?.members ?? [];
  const invitations: WorkspaceInvitation[] = Array.isArray(membersData)
    ? []
    : membersData?.invitations ?? [];

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<Role>("sales_rep");
  const [inviteExports, setInviteExports] = useState(true);
  const [latestInviteOutbox, setLatestInviteOutbox] = useState<WorkspaceInvitation | null>(null);

  // Integrations
  const { data: integrations = [] } = useIntegrations(tab === "integrations");
  const erpNext = integrations.find((i) => i.provider === "erpnext");
  const [erpForm, setErpForm] = useState({ base_url: "", api_key: "", api_secret: "" });

  // Audit
  const [auditFilterType, setAuditFilterType] = useState("");
  const { data: auditEvents = [] } = useAuditEvents(
    { record_type: auditFilterType || undefined, limit: 100 },
    tab === "audit" && canViewAudit
  );

  const handleSaveOrg = async (e: React.FormEvent) => {
    e.preventDefault();
    setBanner(null);
    setBusy(true);
    try {
      await api.updateCurrentWorkspace({
        name: orgForm.name.trim(),
        quote_prefix: orgForm.quote_prefix.trim().toUpperCase(),
        default_currency: orgForm.default_currency,
        timezone: orgForm.timezone,
        validity_days: Number(orgForm.validity_days),
        gstin: orgForm.gstin.trim() || undefined,
        address: orgForm.address.trim() || undefined,
        contact_email: orgForm.contact_email.trim() || undefined,
        contact_phone: orgForm.contact_phone.trim() || undefined,
        bank_details: orgForm.bank_details.trim() || undefined,
        standard_terms: orgForm.termsText
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        tax_components: orgForm.tax_components,
        approval_policy: {
          min_margin_pct: orgForm.min_margin_pct,
          max_discount_pct: orgForm.max_discount_pct,
          max_auto_quote_total: orgForm.max_auto_quote_total,
          solo_self_approve_allowed: orgForm.solo_self_approve_allowed,
          require_distinct_approver: orgForm.require_distinct_approver,
          require_approval_on_stale_stock: orgForm.require_approval_on_stale_stock,
          stock_stale_hours: Number(orgForm.stock_stale_hours),
        },
      });
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      setBanner({ tone: "confirmed", text: "Organization branding & policy settings updated." });
    } catch (err) {
      setBanner({
        tone: "conflict",
        text: err instanceof QuoteAIApiError ? err.message : "Failed to save settings.",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleSaveRetention = async (e: React.FormEvent) => {
    e.preventDefault();
    setBanner(null);
    setBusy(true);
    try {
      await api.updateCurrentWorkspace({
        retention_days: Number(orgForm.retention_days),
      } as Partial<NonNullable<typeof ws>>);
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      setBanner({ tone: "confirmed", text: `Retention policy set to ${orgForm.retention_days} days.` });
    } catch (err) {
      setBanner({
        tone: "conflict",
        text: err instanceof QuoteAIApiError ? err.message : "Failed to update retention.",
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div>
        <h1 className="page-title">Workspace Settings</h1>
        <p className="text-sm text-muted" style={{ margin: "4px 0 0" }}>
          Manage letterhead branding, RBAC team roles, ERPNext connector, audit history, and data
          retention.
        </p>
      </div>

      {banner && (
        <div className={`alert alert-${banner.tone}`} role="alert">
          {banner.tone === "confirmed" ? (
            <CheckCircle2 size={16} aria-hidden="true" />
          ) : (
            <AlertCircle size={16} aria-hidden="true" />
          )}
          <div>{banner.text}</div>
        </div>
      )}

      <div className="tabs-bar" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "organization"}
          className={`tab-btn ${tab === "organization" ? "active" : ""}`}
          onClick={() => setTab("organization")}
        >
          <Building2 size={14} aria-hidden="true" /> Branding &amp; Policy
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "team"}
          className={`tab-btn ${tab === "team" ? "active" : ""}`}
          onClick={() => setTab("team")}
        >
          <Users size={14} aria-hidden="true" /> Team &amp; Invites
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "integrations"}
          className={`tab-btn ${tab === "integrations" ? "active" : ""}`}
          onClick={() => setTab("integrations")}
        >
          <Link2 size={14} aria-hidden="true" /> ERPNext Connector
        </button>
        {canViewAudit && (
          <button
            type="button"
            role="tab"
            aria-selected={tab === "audit"}
            className={`tab-btn ${tab === "audit" ? "active" : ""}`}
            onClick={() => setTab("audit")}
          >
            <History size={14} aria-hidden="true" /> Audit Log
          </button>
        )}
        <button
          type="button"
          role="tab"
          aria-selected={tab === "retention"}
          className={`tab-btn ${tab === "retention" ? "active" : ""}`}
          onClick={() => setTab("retention")}
        >
          <Database size={14} aria-hidden="true" /> Retention
        </button>
      </div>

      {tab === "organization" && (
        <form onSubmit={handleSaveOrg} style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card card-padded" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
              <h2 className="section-title">Seller Profile &amp; Quote Letterhead</h2>
              <div style={{ display: "flex", gap: 8 }}>
                {isOwner && (
                  <label className="btn btn-secondary btn-sm" style={{ cursor: "pointer" }}>
                    <Upload size={13} aria-hidden="true" /> Upload Logo
                    <input
                      type="file"
                      accept="image/png,image/jpeg"
                      style={{ display: "none" }}
                      onChange={async (e) => {
                        const file = e.target.files?.[0];
                        if (!file) return;
                        try {
                          await api.uploadWorkspaceLogo(file);
                          await queryClient.invalidateQueries({ queryKey: ["me"] });
                          setBanner({ tone: "confirmed", text: "Company logo uploaded." });
                        } catch (err) {
                          setBanner({
                            tone: "conflict",
                            text: err instanceof QuoteAIApiError ? err.message : "Logo upload failed.",
                          });
                        }
                      }}
                    />
                  </label>
                )}
                <a
                  href={api.previewWorkspacePdfUrl()}
                  target="_blank"
                  rel="noreferrer"
                  className="btn btn-secondary btn-sm"
                >
                  <FileText size={13} aria-hidden="true" /> Preview Letterhead PDF
                </a>
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 12 }}>
              <label className="field">
                <span className="field-label text-xs">Business Name</span>
                <input
                  type="text"
                  disabled={!isOwner}
                  className="input input-sm"
                  value={orgForm.name}
                  onChange={(e) => setOrgForm((f) => ({ ...f, name: e.target.value }))}
                />
              </label>
              <label className="field">
                <span className="field-label text-xs">Quote Prefix</span>
                <input
                  type="text"
                  disabled={!isOwner}
                  className="input input-sm mono"
                  value={orgForm.quote_prefix}
                  onChange={(e) => setOrgForm((f) => ({ ...f, quote_prefix: e.target.value }))}
                />
              </label>
              <label className="field">
                <span className="field-label text-xs">Default Currency</span>
                <select
                  disabled={!isOwner}
                  className="select select-sm"
                  value={orgForm.default_currency}
                  onChange={(e) => setOrgForm((f) => ({ ...f, default_currency: e.target.value }))}
                >
                  <option value="INR">INR (₹)</option>
                  <option value="USD">USD ($)</option>
                  <option value="EUR">EUR (€)</option>
                  <option value="GBP">GBP (£)</option>
                  <option value="AED">AED</option>
                </select>
              </label>
              <label className="field">
                <span className="field-label text-xs">Validity (Days)</span>
                <input
                  type="number"
                  disabled={!isOwner}
                  className="input input-sm tabular-nums"
                  value={orgForm.validity_days}
                  onChange={(e) => setOrgForm((f) => ({ ...f, validity_days: Number(e.target.value) }))}
                />
              </label>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 12 }}>
              <label className="field">
                <span className="field-label text-xs">GSTIN / Tax Registration</span>
                <input
                  type="text"
                  disabled={!isOwner}
                  className="input input-sm mono"
                  value={orgForm.gstin}
                  onChange={(e) => setOrgForm((f) => ({ ...f, gstin: e.target.value }))}
                />
              </label>
              <label className="field">
                <span className="field-label text-xs">Sales Email</span>
                <input
                  type="email"
                  disabled={!isOwner}
                  className="input input-sm"
                  value={orgForm.contact_email}
                  onChange={(e) => setOrgForm((f) => ({ ...f, contact_email: e.target.value }))}
                />
              </label>
              <label className="field">
                <span className="field-label text-xs">Phone</span>
                <input
                  type="text"
                  disabled={!isOwner}
                  className="input input-sm mono"
                  value={orgForm.contact_phone}
                  onChange={(e) => setOrgForm((f) => ({ ...f, contact_phone: e.target.value }))}
                />
              </label>
            </div>

            <label className="field">
              <span className="field-label text-xs">Address</span>
              <input
                type="text"
                disabled={!isOwner}
                className="input input-sm"
                value={orgForm.address}
                onChange={(e) => setOrgForm((f) => ({ ...f, address: e.target.value }))}
              />
            </label>

            <label className="field">
              <span className="field-label text-xs">Bank Details</span>
              <input
                type="text"
                disabled={!isOwner}
                className="input input-sm"
                value={orgForm.bank_details}
                onChange={(e) => setOrgForm((f) => ({ ...f, bank_details: e.target.value }))}
              />
            </label>

            <label className="field">
              <span className="field-label text-xs">Standard Terms (one per line)</span>
              <textarea
                className="textarea"
                rows={3}
                disabled={!isOwner}
                value={orgForm.termsText}
                onChange={(e) => setOrgForm((f) => ({ ...f, termsText: e.target.value }))}
              />
            </label>
          </div>

          {/* Tax & Approval Policy */}
          <div className="card card-padded" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <h2 className="section-title">Tax Components &amp; Approval Thresholds</h2>
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {orgForm.tax_components.map((tc, idx) => (
                <div key={idx} style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <input
                    type="text"
                    disabled={!isOwner}
                    className="input input-sm"
                    style={{ maxWidth: 180 }}
                    value={tc.name}
                    onChange={(e) => {
                      const next = [...orgForm.tax_components];
                      next[idx] = { ...next[idx], name: e.target.value };
                      setOrgForm((f) => ({ ...f, tax_components: next }));
                    }}
                  />
                  <input
                    type="text"
                    disabled={!isOwner}
                    className="input input-sm mono"
                    style={{ maxWidth: 110 }}
                    value={tc.rate_pct}
                    onChange={(e) => {
                      const next = [...orgForm.tax_components];
                      next[idx] = { ...next[idx], rate_pct: e.target.value };
                      setOrgForm((f) => ({ ...f, tax_components: next }));
                    }}
                  />
                  <span className="text-xs text-muted">%</span>
                  {isOwner && orgForm.tax_components.length > 1 && (
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() =>
                        setOrgForm((f) => ({
                          ...f,
                          tax_components: f.tax_components.filter((_, i) => i !== idx),
                        }))
                      }
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              ))}
              {isOwner && (
                <div>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() =>
                      setOrgForm((f) => ({
                        ...f,
                        tax_components: [...f.tax_components, { name: "IGST", rate_pct: "0.00" }],
                      }))
                    }
                  >
                    <Plus size={13} /> Add tax line
                  </button>
                </div>
              )}
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 12 }}>
              <label className="field">
                <span className="field-label text-xs">Min Margin Floor (%)</span>
                <input
                  type="text"
                  disabled={!isOwner}
                  className="input input-sm mono"
                  value={orgForm.min_margin_pct}
                  onChange={(e) => setOrgForm((f) => ({ ...f, min_margin_pct: e.target.value }))}
                />
              </label>
              <label className="field">
                <span className="field-label text-xs">Max Auto-Approved Discount (%)</span>
                <input
                  type="text"
                  disabled={!isOwner}
                  className="input input-sm mono"
                  value={orgForm.max_discount_pct}
                  onChange={(e) => setOrgForm((f) => ({ ...f, max_discount_pct: e.target.value }))}
                />
              </label>
              <label className="field">
                <span className="field-label text-xs">Max Auto-Issue Quote Total</span>
                <input
                  type="text"
                  disabled={!isOwner}
                  className="input input-sm mono"
                  value={orgForm.max_auto_quote_total}
                  onChange={(e) =>
                    setOrgForm((f) => ({ ...f, max_auto_quote_total: e.target.value }))
                  }
                />
              </label>
              <label className="field">
                <span className="field-label text-xs">Stale Stock Hours</span>
                <input
                  type="number"
                  disabled={!isOwner}
                  className="input input-sm mono"
                  value={orgForm.stock_stale_hours}
                  onChange={(e) =>
                    setOrgForm((f) => ({ ...f, stock_stale_hours: Number(e.target.value) }))
                  }
                />
              </label>
            </div>

            <div style={{ display: "flex", gap: 18, flexWrap: "wrap" }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                <input
                  type="checkbox"
                  disabled={!isOwner}
                  checked={orgForm.solo_self_approve_allowed}
                  onChange={(e) =>
                    setOrgForm((f) => ({ ...f, solo_self_approve_allowed: e.target.checked }))
                  }
                />
                <span>Allow solo owner self-approval</span>
              </label>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                <input
                  type="checkbox"
                  disabled={!isOwner}
                  checked={orgForm.require_distinct_approver}
                  onChange={(e) =>
                    setOrgForm((f) => ({ ...f, require_distinct_approver: e.target.checked }))
                  }
                />
                <span>Require distinct approver (two-person sign-off)</span>
              </label>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                <input
                  type="checkbox"
                  disabled={!isOwner}
                  checked={orgForm.require_approval_on_stale_stock}
                  onChange={(e) =>
                    setOrgForm((f) => ({
                      ...f,
                      require_approval_on_stale_stock: e.target.checked,
                    }))
                  }
                />
                <span>Require approval when stock snapshot is stale</span>
              </label>
            </div>

            {isOwner && (
              <div>
                <button type="submit" className="btn btn-primary" disabled={busy}>
                  <Save size={15} aria-hidden="true" />
                  {busy ? "Saving..." : "Save Branding & Policy"}
                </button>
              </div>
            )}
          </div>
        </form>
      )}

      {tab === "team" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {isOwner && (
            <div className="card card-padded">
              <h2 className="section-title" style={{ marginBottom: 10 }}>
                Invite Team Member
              </h2>
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  setBanner(null);
                  try {
                    const inv = await api.inviteMember({
                      email: inviteEmail.trim(),
                      roles: [inviteRole],
                      can_download_exports: inviteExports,
                    });
                    setLatestInviteOutbox(inv);
                    setInviteEmail("");
                    await queryClient.invalidateQueries({ queryKey: ["members"] });
                    setBanner({ tone: "confirmed", text: `Invitation created for ${inv.email}.` });
                  } catch (err) {
                    setBanner({
                      tone: "conflict",
                      text: err instanceof QuoteAIApiError ? err.message : "Invite failed.",
                    });
                  }
                }}
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))",
                  gap: 10,
                  alignItems: "end",
                }}
              >
                <label className="field">
                  <span className="field-label text-xs">Colleague Email</span>
                  <input
                    type="email"
                    required
                    className="input input-sm"
                    placeholder="approver@company.in"
                    value={inviteEmail}
                    onChange={(e) => setInviteEmail(e.target.value)}
                  />
                </label>
                <label className="field">
                  <span className="field-label text-xs">Role</span>
                  <select
                    className="select select-sm"
                    value={inviteRole}
                    onChange={(e) => setInviteRole(e.target.value as Role)}
                  >
                    {ALL_ROLES.map((r) => (
                      <option key={r} value={r}>
                        {r.replace(/_/g, " ")}
                      </option>
                    ))}
                  </select>
                </label>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, minHeight: 32 }}>
                  <input
                    type="checkbox"
                    checked={inviteExports}
                    onChange={(e) => setInviteExports(e.target.checked)}
                  />
                  <span>PDF/XLSX exports</span>
                </label>
                <button type="submit" className="btn btn-primary btn-sm">
                  Send Invite
                </button>
              </form>

              {latestInviteOutbox?.dev_outbox?.token && (
                <div className="alert alert-primary" style={{ marginTop: 12 }}>
                  <Info size={16} aria-hidden="true" />
                  <div className="text-xs">
                    <strong>Non-Prod Dev Invite Token:</strong>{" "}
                    <span className="mono">{latestInviteOutbox.dev_outbox.token}</span>
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Member</th>
                  <th>Roles</th>
                  <th>Exports</th>
                  <th>Status</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {members.map((m) => (
                  <tr key={m._id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{m.full_name || m.email}</div>
                      <div className="text-xs text-muted">{m.email}</div>
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                        {m.roles.map((r) => (
                          <span key={r} className="badge badge-neutral">
                            {r.replace(/_/g, " ")}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="text-xs">{m.can_download_exports ? "Allowed" : "Restricted"}</td>
                    <td>
                      <span
                        className={`badge ${
                          m.status === "active" ? "badge-confirmed" : "badge-neutral"
                        }`}
                      >
                        {m.status}
                      </span>
                    </td>
                    <td style={{ textAlign: "right" }}>
                      {isOwner && m.user_id !== me?.user?.id && m.status === "active" && (
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          onClick={async () => {
                            await api.removeMember(m._id);
                            await queryClient.invalidateQueries({ queryKey: ["members"] });
                          }}
                        >
                          Remove
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {invitations.length > 0 && (
            <div className="card card-padded">
              <h3 className="section-title" style={{ marginBottom: 8 }}>
                Pending Invitations
              </h3>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {invitations.map((inv) => (
                  <div
                    key={inv._id}
                    className="text-sm"
                    style={{ display: "flex", justifyContent: "space-between", padding: "4px 0" }}
                  >
                    <span>
                      {inv.email} ({inv.roles.join(", ")})
                    </span>
                    <span className="mono text-xs text-muted">
                      Expires {formatDateTime(inv.expires_at, ws?.timezone)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "integrations" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card card-padded">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 12 }}>
              <div>
                <h2 className="section-title">ERPNext / Frappe Read-Only REST Connector</h2>
                <p className="text-xs text-muted" style={{ margin: "4px 0 0" }}>
                  Syncs `Item`, `Item Price`, `Bin`, and `UOM Conversion Factor` read-only into your
                  tenant catalogue.
                </p>
              </div>
              <span
                className={`badge ${
                  erpNext?.status === "connected"
                    ? "badge-confirmed"
                    : erpNext?.status === "error"
                      ? "badge-conflict"
                      : "badge-pending"
                }`}
              >
                {erpNext?.status === "connected"
                  ? "Connected"
                  : erpNext?.status === "error"
                    ? "Error"
                    : "Setup required"}
              </span>
            </div>

            {isOwner && (
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  setBanner(null);
                  try {
                    await api.connectErpNext(erpForm);
                    await queryClient.invalidateQueries({ queryKey: ["integrations"] });
                    setBanner({ tone: "confirmed", text: "ERPNext connector credentials saved." });
                  } catch (err) {
                    setBanner({
                      tone: "conflict",
                      text: err instanceof QuoteAIApiError ? err.message : "Connection failed.",
                    });
                  }
                }}
                style={{ display: "flex", flexDirection: "column", gap: 12 }}
              >
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 10 }}>
                  <label className="field">
                    <span className="field-label text-xs">ERPNext Base URL</span>
                    <input
                      type="url"
                      required
                      className="input input-sm"
                      placeholder="https://erp.example.com"
                      value={erpForm.base_url}
                      onChange={(e) => setErpForm((f) => ({ ...f, base_url: e.target.value }))}
                    />
                  </label>
                  <label className="field">
                    <span className="field-label text-xs">API Key</span>
                    <input
                      type="text"
                      required
                      className="input input-sm mono"
                      value={erpForm.api_key}
                      onChange={(e) => setErpForm((f) => ({ ...f, api_key: e.target.value }))}
                    />
                  </label>
                  <label className="field">
                    <span className="field-label text-xs">API Secret</span>
                    <input
                      type="password"
                      required
                      className="input input-sm mono"
                      value={erpForm.api_secret}
                      onChange={(e) => setErpForm((f) => ({ ...f, api_secret: e.target.value }))}
                    />
                  </label>
                </div>

                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <button type="submit" className="btn btn-primary btn-sm">
                    Save Credentials
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={async () => {
                      try {
                        const res = await api.testErpNext();
                        setBanner({
                          tone: res.ok ? "confirmed" : "conflict",
                          text: res.message || `Test status: ${res.status}`,
                        });
                      } catch (err) {
                        setBanner({
                          tone: "conflict",
                          text: err instanceof QuoteAIApiError ? err.message : "Test failed.",
                        });
                      }
                    }}
                  >
                    Test Connection
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={async () => {
                      try {
                        const res = (await api.syncErpNext()) as {
                          ok?: boolean;
                          synced_products?: number;
                          synced_items?: number;
                          message?: string;
                        };
                        await queryClient.invalidateQueries({ queryKey: ["products"] });
                        setBanner({
                          tone: "confirmed",
                          text:
                            res.message ||
                            `Synced ${res.synced_products ?? res.synced_items ?? 0} ERPNext items.`,
                        });
                      } catch (err) {
                        setBanner({
                          tone: "conflict",
                          text: err instanceof QuoteAIApiError ? err.message : "Sync failed.",
                        });
                      }
                    }}
                  >
                    <RefreshCw size={13} aria-hidden="true" /> Sync Now
                  </button>
                  {erpNext?.status === "connected" && (
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={async () => {
                        await api.disconnectErpNext();
                        await queryClient.invalidateQueries({ queryKey: ["integrations"] });
                      }}
                    >
                      Disconnect
                    </button>
                  )}
                </div>
              </form>
            )}
          </div>

          <div className="alert alert-primary">
            <Info size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
            <div className="text-xs">
              <strong>Odoo Connector Note:</strong> Odoo External API access is gated behind Odoo’s
              paid Custom/Enterprise plan, so QuoteAI ships an open-source ERPNext read-only REST
              adapter (`$0` API fee) and CSV/XLSX import workflows.
            </div>
          </div>
        </div>
      )}

      {tab === "audit" && canViewAudit && (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
            <select
              aria-label="Filter audit events by record type"
              className="select select-sm"
              style={{ maxWidth: 220 }}
              value={auditFilterType}
              onChange={(e) => setAuditFilterType(e.target.value)}
            >
              <option value="">All record types</option>
              <option value="quote">Quotes</option>
              <option value="rfq">RFQs</option>
              <option value="product">Catalog / Products</option>
              <option value="organization">Workspace</option>
              <option value="membership">Members</option>
            </select>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Timestamp</th>
                  <th>Actor</th>
                  <th>Action</th>
                  <th>Record</th>
                  <th>Request ID</th>
                </tr>
              </thead>
              <tbody>
                {auditEvents.map((ev) => (
                  <tr key={ev._id}>
                    <td className="mono text-xs text-muted">
                      {formatDateTime(ev.created_at, ws?.timezone)}
                    </td>
                    <td className="text-xs">{ev.actor_email || ev.actor_id || "System"}</td>
                    <td>
                      <span className="badge badge-neutral mono">{ev.action}</span>
                    </td>
                    <td className="mono text-xs">
                      {ev.record_type}:{ev.record_id.slice(-8)}
                    </td>
                    <td className="mono text-xs text-muted">{ev.request_id ?? "—"}</td>
                  </tr>
                ))}
                {auditEvents.length === 0 && (
                  <tr>
                    <td colSpan={5} className="text-muted" style={{ textAlign: "center", padding: 24 }}>
                      No audit events match this filter.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "retention" && (
        <form onSubmit={handleSaveRetention} className="card card-padded" style={{ maxWidth: 560, display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Shield size={18} color="var(--color-primary)" />
            <h2 className="section-title">Document &amp; Snapshot Retention Policy</h2>
          </div>
          <p className="text-sm text-muted" style={{ margin: 0 }}>
            Configure how long uploaded buyer RFQs, extracted document blobs, and historical drafts
            are retained in private tenant storage (minimum 30 days, maximum 3,650 days).
          </p>
          <label className="field">
            <span className="field-label text-xs">Retention Period (Days)</span>
            <input
              type="number"
              min={30}
              max={3650}
              disabled={!isOwner}
              className="input input-sm mono"
              value={orgForm.retention_days}
              onChange={(e) => setOrgForm((f) => ({ ...f, retention_days: Number(e.target.value) }))}
            />
          </label>
          {isOwner && (
            <div>
              <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
                <Save size={14} aria-hidden="true" />
                Save Retention Policy
              </button>
            </div>
          )}
        </form>
      )}
    </div>
  );
};
