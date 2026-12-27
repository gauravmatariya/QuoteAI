import React, { useState } from "react";
import { AlertCircle, CheckCircle2, FileText, Loader2, Upload } from "lucide-react";
import { api, QuoteAIApiError, setActiveWorkspaceId } from "../lib/api";
import { formatCurrency } from "../lib/format";
import { queryClient } from "../lib/hooks";
import { Link, useRouter } from "../lib/router";
import { Logo } from "../components/Logo";

export const OnboardingPage: React.FC = () => {
  const { navigate } = useRouter();

  const [name, setName] = useState("");
  const [quotePrefix, setQuotePrefix] = useState("QAI");
  const [defaultCurrency, setDefaultCurrency] = useState("INR");
  const [timezone, setTimezone] = useState("Asia/Kolkata");
  const [validityDays, setValidityDays] = useState(30);
  const [gstin, setGstin] = useState("");
  const [address, setAddress] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [bankDetails, setBankDetails] = useState("");
  const [termsText, setTermsText] = useState(
    "Prices ex-works unless freight line included.\nPayment due Net 30 days from invoice date."
  );
  const [logoFile, setLogoFile] = useState<File | null>(null);
  const [logoPreviewUrl, setLogoPreviewUrl] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [createdId, setCreatedId] = useState<string | null>(null);

  const handleLogoChange = (file: File | null) => {
    setLogoFile(file);
    if (file) {
      setLogoPreviewUrl(URL.createObjectURL(file));
    } else {
      setLogoPreviewUrl(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (name.trim().length < 2) {
      setError("Enter your business name (at least 2 characters).");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const ws = await api.createWorkspace({
        name: name.trim(),
        quote_prefix: quotePrefix.trim().toUpperCase() || "QAI",
        default_currency: defaultCurrency,
        timezone,
        validity_days: Number(validityDays) || 30,
      });
      setActiveWorkspaceId(ws._id);

      const standardTerms = termsText
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean);

      if (
        gstin ||
        address ||
        contactEmail ||
        contactPhone ||
        bankDetails ||
        standardTerms.length > 0
      ) {
        await api.updateCurrentWorkspace({
          gstin: gstin.trim() || undefined,
          address: address.trim() || undefined,
          contact_email: contactEmail.trim() || undefined,
          contact_phone: contactPhone.trim() || undefined,
          bank_details: bankDetails.trim() || undefined,
          standard_terms: standardTerms,
        });
      }

      if (logoFile) {
        await api.uploadWorkspaceLogo(logoFile);
      }

      await queryClient.invalidateQueries({ queryKey: ["me"] });
      await queryClient.refetchQueries({ queryKey: ["me"] });
      setCreatedId(ws._id);
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Could not create workspace.");
    } finally {
      setSubmitting(false);
    }
  };

  const cleanPrefix = (quotePrefix || "QAI").toUpperCase().replace(/[^A-Z0-9-]/g, "");
  const previewValidUntil = new Date(Date.now() + (Number(validityDays) || 30) * 86400000)
    .toISOString()
    .slice(0, 10);

  return (
    <div style={{ minHeight: "100dvh", background: "var(--color-canvas)" }}>
      <header className="public-header">
        <div className="public-container public-nav-inner">
          <Link to="/" style={{ color: "var(--color-ink)", textDecoration: "none" }}>
            <Logo variant="wordmark" size={30} />
          </Link>
          <span className="badge badge-primary">Workspace Onboarding</span>
        </div>
      </header>

      <main className="public-container" style={{ padding: "28px 20px 48px" }}>
        <div style={{ marginBottom: 20 }}>
          <h1 className="page-title">Configure your quoting workspace</h1>
          <p className="text-muted" style={{ margin: "6px 0 0" }}>
            Set your numbering prefix, currency, validity window, and seller letterhead. Preview
            updates live on the right before you finish.
          </p>
        </div>

        <div className="studio-split">
          {/* Form */}
          <div className="card card-padded">
            {error && (
              <div className="alert alert-conflict" role="alert" style={{ marginBottom: 14 }}>
                <AlertCircle size={16} aria-hidden="true" />
                <div>{error}</div>
              </div>
            )}

            {createdId ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                <div className="alert alert-confirmed">
                  <CheckCircle2 size={18} aria-hidden="true" />
                  <div>
                    <strong>Workspace ready!</strong> Your seller profile and quote numbering (
                    <span className="mono">{cleanPrefix}-0001</span>) are active.
                  </div>
                </div>
                <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => navigate("/inbox")}
                  >
                    Enter QuoteAI Workspace
                  </button>
                  <a
                    href={api.previewWorkspacePdfUrl()}
                    target="_blank"
                    rel="noreferrer"
                    className="btn btn-secondary"
                  >
                    <FileText size={15} aria-hidden="true" />
                    Open Server Example PDF
                  </a>
                </div>
              </div>
            ) : (
              <form
                onSubmit={handleSubmit}
                style={{ display: "flex", flexDirection: "column", gap: 14 }}
              >
                <label className="field">
                  <span className="field-label">Business / Legal Name *</span>
                  <input
                    type="text"
                    required
                    className="input"
                    placeholder="e.g. Apex Precision Fasteners Pvt Ltd"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                </label>

                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
                    gap: 12,
                  }}
                >
                  <label className="field">
                    <span className="field-label">Quote Prefix *</span>
                    <input
                      type="text"
                      required
                      maxLength={12}
                      className="input mono"
                      value={quotePrefix}
                      onChange={(e) => setQuotePrefix(e.target.value.toUpperCase())}
                    />
                  </label>

                  <label className="field">
                    <span className="field-label">Default Currency</span>
                    <select
                      className="select"
                      value={defaultCurrency}
                      onChange={(e) => setDefaultCurrency(e.target.value)}
                    >
                      <option value="INR">INR (₹)</option>
                      <option value="USD">USD ($)</option>
                      <option value="EUR">EUR (€)</option>
                      <option value="GBP">GBP (£)</option>
                      <option value="AED">AED</option>
                    </select>
                  </label>

                  <label className="field">
                    <span className="field-label">Validity (Days)</span>
                    <input
                      type="number"
                      min={1}
                      max={365}
                      className="input tabular-nums"
                      value={validityDays}
                      onChange={(e) => setValidityDays(Number(e.target.value))}
                    />
                  </label>
                </div>

                <label className="field">
                  <span className="field-label">Timezone</span>
                  <select
                    className="select"
                    value={timezone}
                    onChange={(e) => setTimezone(e.target.value)}
                  >
                    <option value="Asia/Kolkata">Asia/Kolkata (IST)</option>
                    <option value="Asia/Dubai">Asia/Dubai (GST)</option>
                    <option value="Europe/London">Europe/London (GMT/BST)</option>
                    <option value="America/New_York">America/New_York (ET)</option>
                    <option value="UTC">UTC</option>
                  </select>
                </label>

                <details style={{ marginTop: 4 }} open>
                  <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 14 }}>
                    Seller Branding, Tax &amp; Terms (Optional)
                  </summary>
                  <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 12 }}>
                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                        gap: 12,
                      }}
                    >
                      <label className="field">
                        <span className="field-label">GSTIN / Tax ID</span>
                        <input
                          type="text"
                          className="input mono"
                          placeholder="27AAACK1234F1Z5"
                          value={gstin}
                          onChange={(e) => setGstin(e.target.value.toUpperCase())}
                        />
                      </label>
                      <label className="field">
                        <span className="field-label">Sales Email</span>
                        <input
                          type="email"
                          className="input"
                          placeholder="quotes@company.in"
                          value={contactEmail}
                          onChange={(e) => setContactEmail(e.target.value)}
                        />
                      </label>
                    </div>

                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                        gap: 12,
                      }}
                    >
                      <label className="field">
                        <span className="field-label">Contact Phone</span>
                        <input
                          type="text"
                          className="input mono"
                          placeholder="+91 20 4120 8800"
                          value={contactPhone}
                          onChange={(e) => setContactPhone(e.target.value)}
                        />
                      </label>
                      <label className="field">
                        <span className="field-label">Company Logo (PNG/JPG)</span>
                        <label className="btn btn-secondary btn-sm" style={{ justifyContent: "flex-start" }}>
                          <Upload size={14} aria-hidden="true" />
                          <span>{logoFile ? logoFile.name : "Upload logo"}</span>
                          <input
                            type="file"
                            accept="image/png,image/jpeg"
                            style={{ display: "none" }}
                            onChange={(e) => handleLogoChange(e.target.files?.[0] ?? null)}
                          />
                        </label>
                      </label>
                    </div>

                    <label className="field">
                      <span className="field-label">Registered Address</span>
                      <input
                        type="text"
                        className="input"
                        placeholder="Plot B-14, MIDC Bhosari, Pune 411026"
                        value={address}
                        onChange={(e) => setAddress(e.target.value)}
                      />
                    </label>

                    <label className="field">
                      <span className="field-label">Bank Details (Printed in Footer)</span>
                      <input
                        type="text"
                        className="input"
                        placeholder="HDFC Bank · A/C 50200011223344 · IFSC HDFC0000148"
                        value={bankDetails}
                        onChange={(e) => setBankDetails(e.target.value)}
                      />
                    </label>

                    <label className="field">
                      <span className="field-label">Default Quotation Terms (one per line)</span>
                      <textarea
                        className="textarea"
                        rows={3}
                        value={termsText}
                        onChange={(e) => setTermsText(e.target.value)}
                      />
                    </label>
                  </div>
                </details>

                <button type="submit" className="btn btn-primary btn-lg" disabled={submitting}>
                  {submitting ? (
                    <>
                      <Loader2 size={16} aria-hidden="true" />
                      Saving workspace...
                    </>
                  ) : (
                    "Create workspace & finish setup"
                  )}
                </button>
              </form>
            )}
          </div>

          {/* Live Example PDF Sheet Preview */}
          <div className="a4-sheet-frame" aria-label="Live example quotation preview">
            <div className="a4-paper" style={{ minHeight: 620, padding: "28px 30px" }}>
              <div className="a4-watermark">PREVIEW</div>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "flex-start",
                  borderBottom: "2px solid var(--color-navy)",
                  paddingBottom: 14,
                  marginBottom: 16,
                  gap: 12,
                }}
              >
                <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
                  {logoPreviewUrl ? (
                    <img
                      src={logoPreviewUrl}
                      alt="Company logo preview"
                      style={{ height: 42, maxWidth: 110, objectFit: "contain" }}
                    />
                  ) : (
                    <Logo variant="mark" size={38} />
                  )}
                  <div>
                    <div style={{ fontWeight: 750, fontSize: 16 }}>
                      {name.trim() || "Your Business Name Pvt Ltd"}
                    </div>
                    <div className="text-xs text-muted">
                      {address.trim() || "Industrial Estate Address"}
                    </div>
                    {(gstin || contactEmail || contactPhone) && (
                      <div className="text-xs mono text-muted" style={{ marginTop: 2 }}>
                        {gstin ? `GSTIN: ${gstin} · ` : ""}
                        {contactEmail} {contactPhone}
                      </div>
                    )}
                  </div>
                </div>
                <div style={{ textAlign: "right" }}>
                  <div style={{ fontWeight: 800, fontSize: 15, letterSpacing: "0.04em" }}>
                    QUOTATION
                  </div>
                  <div className="mono text-xs" style={{ fontWeight: 700, marginTop: 4 }}>
                    {cleanPrefix}-0001
                  </div>
                  <div className="text-xs text-muted mono">Valid until: {previewValidUntil}</div>
                </div>
              </div>

              <div className="table-wrap" style={{ marginBottom: 14 }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>SKU &amp; Item</th>
                      <th className="num">Qty</th>
                      <th className="num">Unit Rate</th>
                      <th className="num">Net</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td className="mono">1</td>
                      <td>
                        <div className="mono" style={{ fontWeight: 700 }}>
                          FST-HEX-M8-40-316
                        </div>
                        <div className="text-xs text-muted">
                          Hex Bolt M8 x 40 SS 316 (DIN 933)
                        </div>
                      </td>
                      <td className="num mono">100 pcs</td>
                      <td className="num mono">{formatCurrency("8.40", defaultCurrency)}</td>
                      <td className="num mono">{formatCurrency("840.00", defaultCurrency)}</td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 16 }}>
                <div style={{ width: 230, fontSize: 12.5 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "3px 0" }}>
                    <span className="text-muted">Net Subtotal</span>
                    <span className="mono">{formatCurrency("840.00", defaultCurrency)}</span>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", padding: "3px 0" }}>
                    <span className="text-muted">Tax (18%)</span>
                    <span className="mono">{formatCurrency("151.20", defaultCurrency)}</span>
                  </div>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      padding: "6px 0 0",
                      marginTop: 4,
                      borderTop: "1.5px solid var(--color-navy)",
                      fontWeight: 700,
                    }}
                  >
                    <span>Grand Total</span>
                    <span className="mono">{formatCurrency("991.20", defaultCurrency)}</span>
                  </div>
                </div>
              </div>

              <div style={{ borderTop: "1px solid var(--color-border)", paddingTop: 10 }}>
                <div className="text-xs" style={{ fontWeight: 700, marginBottom: 4 }}>
                  Terms &amp; Conditions
                </div>
                <ul style={{ margin: 0, paddingLeft: 16, fontSize: 11.5, color: "var(--color-ink-secondary)" }}>
                  {termsText
                    .split("\n")
                    .map((t) => t.trim())
                    .filter(Boolean)
                    .map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                </ul>
                {bankDetails && (
                  <div className="text-xs text-muted mono" style={{ marginTop: 8 }}>
                    Bank: {bankDetails}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
};
