import React, { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Info, Loader2, MailCheck } from "lucide-react";
import { api, QuoteAIApiError, setActiveWorkspaceId } from "../lib/api";
import { queryClient } from "../lib/hooks";
import { Link, useRouter } from "../lib/router";
import type { DevOutboxItem } from "../types/api";
import { Logo } from "../components/Logo";

import { useQuery } from "@tanstack/react-query";
import { apiRequest } from "../lib/api";
import { Eye, EyeOff } from "lucide-react";
import { Fastener } from "../components/Fastener";

function PasswordField(props:React.InputHTMLAttributes<HTMLInputElement>){
  const [show,toggle]=useState(false);
  return <span className="qa-field"><input {...props} type={show?"text":"password"}/>
    <button type="button" onClick={()=>toggle(v=>!v)} aria-label={show?"Hide password":"Show password"} aria-pressed={show}>
      {show?<EyeOff size={18}/>:<Eye size={18}/>}
    </button></span>
}

function AuthAccess({children}:{children:React.ReactNode}) {
  const {pathname}=useRouter();
  const status=useQuery({queryKey:["availability"],queryFn:()=>apiRequest<{workspace:boolean;registration:boolean}>("/availability"),staleTime:30000});
  const registration=pathname==="/register"||pathname==="/forgot-password";
  if(status.isPending)return <p role="status">Checking workspace availability…</p>;
  if(status.data && (!status.data.workspace || (registration && !status.data.registration)))return <>
    <div role="status" className="alert alert-pending">{!status.data.workspace?"Workspaces are temporarily unavailable. You can still try the sample quote calculator.":"Email delivery is unavailable. Account creation and password resets are paused."}</div>
    <Link to="/estimate" className="btn btn-primary">Try the sample calculator</Link>{" "}
    <button type="button" className="btn btn-secondary" disabled={status.isFetching} onClick={()=>void status.refetch()}>Retry</button>
  </>;
  return <>{children}</>;
}

const AuthLayout: React.FC<{title:string;subtitle:string;children:React.ReactNode}> = ({ title,subtitle,children }) => (
  <div className="qa-auth">
    <main className="qa-auth-panel">
      <div className="qa-auth-header">
        <Link to="/" aria-label="QuoteAI home"><Logo variant="wordmark" size={33}/></Link>
        <Link to="/sample" className="text-sm">Try sample RFQ ↗</Link>
      </div>
      <h1 className="page-title">{title}</h1>
      <p className="text-sm text-muted" style={{margin:"0 0 24px",lineHeight:1.6}}>{subtitle}</p>
      <AuthAccess>{children}</AuthAccess>
    </main>
    <aside className="qa-auth-art"><Fastener/><div className="qa-kicker"><i/>QuoteAI for distributors</div>
      <h2>Check the part.<br/>Then quote the price.</h2>
      <p>Keep the buyer’s request, catalogue match and pricing decisions together from enquiry to approval.</p>
    </aside>
  </div>
);

export const LoginPage: React.FC = () => {
  const { navigate, searchParams } = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [needsVerification, setNeedsVerification] = useState(false);
  const [resendCooldown, setResendCooldown] = useState(0);
  const [resendInfo, setResendInfo] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (resendCooldown <= 0) return;
    const t = window.setTimeout(() => setResendCooldown((c) => c - 1), 1000);
    return () => window.clearTimeout(t);
  }, [resendCooldown]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNeedsVerification(false);
    setSubmitting(true);
    try {
      await api.login({ email: email.trim(), password });
      setActiveWorkspaceId(null);
      queryClient.clear();
      sessionStorage.removeItem("quoteai_sample_reply");
      const me = await queryClient.fetchQuery({
        queryKey: ["me"],
        queryFn: () => api.me(),
      });
      const next = searchParams.get("next");
      setActiveWorkspaceId(me.workspace?._id ?? null);
      if (!me.workspace) {
        navigate("/onboarding", { replace: true });
      } else if (next && /^\/(inbox|catalog|customers|rfqs|quotes|approvals|settings|accept-invite)(?:[/?#]|$)/.test(next)) {
        navigate(next, { replace: true });
      } else {
        navigate("/inbox", { replace: true });
      }
    } catch (err) {
      if (err instanceof QuoteAIApiError) {
        setError(err.message);
        if (err.code === "EMAIL_NOT_VERIFIED") {
          setNeedsVerification(true);
        }
      } else {
        setError("Unable to sign in. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleResend = async () => {
    if (!email.trim() || resendCooldown > 0) return;
    try {
      const res = await api.resendVerification(email.trim());
      setResendCooldown(60);
      if (["setup_required","delivery_failed"].includes(res.email_delivery_status || "")) {
        throw new Error("Email delivery unavailable");
      }
      setResendInfo(res.message ?? "Verification email dispatched if account exists.");
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Could not resend verification.");
    }
  };

  return (
    <AuthLayout
      title="Sign in to QuoteAI"
      subtitle="Access your organization's RFQ workbench, product catalogue, and quotes."
    >
      {error && (
        <div className="alert alert-conflict" role="alert" style={{ marginBottom: 14 }}>
          <AlertCircle size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>
            <div>{error}</div>
            {needsVerification && (
              <div style={{ marginTop: 8 }}>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={resendCooldown > 0}
                  onClick={handleResend}
                >
                  {resendCooldown > 0
                    ? `Resend verification in ${resendCooldown}s`
                    : "Resend verification email"}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {resendInfo && (
        <div className="alert alert-confirmed" style={{ marginBottom: 14 }}>
          <MailCheck size={16} aria-hidden="true" />
          <div>{resendInfo}</div>
        </div>
      )}

      <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <label className="field">
          <span className="field-label">Work Email</span>
          <input
            type="email"
            required
            autoComplete="email"
            className="input"
            placeholder="sales@company.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>

        <label className="field">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span className="field-label">Password</span>
            <Link to="/forgot-password" className="text-xs">
              Forgot password?
            </Link>
          </div>
          <PasswordField
            required
            autoComplete="current-password"
            className="input"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>

        <button type="submit" className="btn btn-primary btn-lg" disabled={submitting}>
          {submitting ? (
            <>
              <Loader2 size={16} aria-hidden="true" />
              Signing in...
            </>
          ) : (
            "Sign in"
          )}
        </button>
      </form>

      <div
        className="text-sm text-muted"
        style={{
          marginTop: 18,
          paddingTop: 16,
          borderTop: "1px solid var(--color-border)",
          textAlign: "center",
        }}
      >
        New to QuoteAI?{" "}
        <Link to="/register" style={{ fontWeight: 600 }}>
          Create workspace
        </Link>
      </div>
    </AuthLayout>
  );
};

export const RegisterPage: React.FC = () => {
  const { navigate } = useRouter();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [registered, setRegistered] = useState(false);
  const [setupRequired, setSetupRequired] = useState(false);
  const [devOutbox, setDevOutbox] = useState<DevOutboxItem | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password.length < 8) {
      setError("Password must be at least 8 characters long.");
      return;
    }
    setSubmitting(true);
    try {
      const res = await api.register({
        full_name: fullName.trim(),
        email: email.trim(),
        password,
      });
      setRegistered(true);
      setSetupRequired(Boolean(res.setup_required));
      if (res.dev_outbox) {
        setDevOutbox(res.dev_outbox);
      }
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Registration failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthLayout
      title="Create your QuoteAI workspace"
      subtitle="Set up your team account, verify your work email, and configure quote branding."
    >
      {error && (
        <div className="alert alert-conflict" role="alert" style={{ marginBottom: 14 }}>
          <AlertCircle size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>{error}</div>
        </div>
      )}

      {registered ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="alert alert-confirmed">
            <CheckCircle2 size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
            <div>
              <strong>Account created for {email}.</strong> {setupRequired ? "Email verification is pending." : "Check your inbox for the verification link before signing in."}
            </div>
          </div>

          {setupRequired && (
            <div className="alert alert-pending">
              <Info size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                <strong>Email delivery setup required:</strong> Transactional email provider
                (`RESEND_API_KEY`) is not configured in this environment. Contact your workspace
                administrator to verify or configure email delivery.
              </div>
            </div>
          )}

          {devOutbox && (
            <div className="alert alert-primary" data-testid="dev-outbox-notice">
              <Info size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
              <div style={{ wordBreak: "break-word" }}>
                <div style={{ fontWeight: 700, marginBottom: 4 }}>
                  Non-Prod Dev Outbox Notice
                </div>
                <div className="text-xs text-muted" style={{ marginBottom: 6 }}>
                  Subject: {devOutbox.subject}
                </div>
                {devOutbox.token && (
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() =>
                      navigate(`/verify-email?token=${encodeURIComponent(devOutbox.token!)}`)
                    }
                  >
                    Open verification token
                  </button>
                )}
              </div>
            </div>
          )}

          <Link to="/verify-email" className="btn btn-secondary">
            Go to email verification
          </Link>
        </div>
      ) : (
        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <label className="field">
            <span className="field-label">Full Name</span>
            <input
              type="text"
              required
              autoComplete="name"
              className="input"
              placeholder="Aarav Mehta"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
            />
          </label>

          <label className="field">
            <span className="field-label">Work Email</span>
            <input
              type="email"
              required
              autoComplete="email"
              className="input"
              placeholder="aarav@kestrelfasteners.in"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>

          <label className="field">
            <span className="field-label">Password (minimum 8 characters)</span>
            <PasswordField
              required
              minLength={8}
              autoComplete="new-password"
              className="input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>

          <button type="submit" className="btn btn-primary btn-lg" disabled={submitting}>
            {submitting ? "Creating account..." : "Create account"}
          </button>
        </form>
      )}

      <div
        className="text-sm text-muted"
        style={{
          marginTop: 18,
          paddingTop: 16,
          borderTop: "1px solid var(--color-border)",
          textAlign: "center",
        }}
      >
        Already have an account?{" "}
        <Link to="/login" style={{ fontWeight: 600 }}>
          Sign in
        </Link>
      </div>
    </AuthLayout>
  );
};

export const VerifyEmailPage: React.FC = () => {
  const { searchParams, navigate } = useRouter();
  const initialToken = searchParams.get("token") ?? "";
  const [token, setToken] = useState(initialToken);
  const [resendEmail, setResendEmail] = useState("");
  const [cooldown, setCooldown] = useState(0);
  const [status, setStatus] = useState<"idle" | "verifying" | "verified" | "error">("idle");
  const [message, setMessage] = useState<string | null>(null);

  const verifying = React.useRef("");
  useEffect(() => {
    if (!initialToken || verifying.current === initialToken) return;
    verifying.current = initialToken;
    setStatus("verifying");
    api
      .verifyEmail(initialToken)
      .then(() => {
        setStatus("verified");
        setMessage("Your email has been verified. You can now sign in and set up your workspace.");
      })
      .catch((err) => {
        setStatus("error");
        setMessage(err instanceof QuoteAIApiError ? err.message : "Invalid or expired token.");
      });
  }, [initialToken]);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = window.setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => window.clearTimeout(t);
  }, [cooldown]);

  const handleManualVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token.trim()) return;
    setStatus("verifying");
    try {
      await api.verifyEmail(token.trim());
      setStatus("verified");
      setMessage("Email verified successfully.");
    } catch (err) {
      setStatus("error");
      setMessage(err instanceof QuoteAIApiError ? err.message : "Verification failed.");
    }
  };

  return (
    <AuthLayout
      title="Verify your email"
      subtitle="Confirm your email address to activate workspace access."
    >
      {status === "verified" && (
        <div className="alert alert-confirmed" style={{ marginBottom: 16 }}>
          <CheckCircle2 size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>{message}</div>
        </div>
      )}

      {status === "error" && message && (
        <div className="alert alert-conflict" style={{ marginBottom: 16 }}>
          <AlertCircle size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <div>{message}</div>
        </div>
      )}

      {status === "verified" ? (
        <button
          type="button"
          className="btn btn-primary btn-lg"
          style={{ width: "100%" }}
          onClick={() => navigate("/login")}
        >
          Continue to sign in
        </button>
      ) : (
        <form
          onSubmit={handleManualVerify}
          style={{ display: "flex", flexDirection: "column", gap: 14 }}
        >
          <label className="field">
            <span className="field-label">Verification Token</span>
            <input
              type="text"
              className="input mono"
              placeholder="Paste verification token from your email"
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
          </label>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={status === "verifying" || token.trim().length < 8}
          >
            {status === "verifying" ? "Verifying..." : "Verify email"}
          </button>
        </form>
      )}

      <div
        style={{
          marginTop: 20,
          paddingTop: 16,
          borderTop: "1px solid var(--color-border)",
          display: "flex",
          flexDirection: "column",
          gap: 10,
        }}
      >
        <div className="field-label text-xs">Need a new verification link?</div>
        <div style={{ display: "flex", gap: 8 }}>
          <input
            type="email"
            className="input input-sm"
            placeholder="you@company.com"
            value={resendEmail}
            onChange={(e) => setResendEmail(e.target.value)}
          />
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={cooldown > 0 || !resendEmail.trim()}
            onClick={async () => {
              const res = await api.resendVerification(resendEmail.trim());
              setCooldown(60);
              setMessage(res.message ?? "Verification resent if account exists.");
            }}
          >
            {cooldown > 0 ? `${cooldown}s` : "Resend"}
          </button>
        </div>
      </div>
    </AuthLayout>
  );
};

export const ForgotPasswordPage: React.FC = () => {
  const { navigate } = useRouter();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [devOutbox, setDevOutbox] = useState<DevOutboxItem | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res = await api.forgotPassword(email.trim());
      if (res.setup_required || res.email_delivery_status === "delivery_failed") {
        throw new Error("Email delivery unavailable");
      }
      setSent(true);
      if (res.dev_outbox) setDevOutbox(res.dev_outbox);
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Could not request password reset.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthLayout
      title="Reset your password"
      subtitle="Enter your work email and we will send a single-use reset link."
    >
      {error && (
        <div className="alert alert-conflict" style={{ marginBottom: 14 }}>
          <AlertCircle size={16} aria-hidden="true" />
          <div>{error}</div>
        </div>
      )}

      {sent ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="alert alert-confirmed">
            <MailCheck size={16} aria-hidden="true" />
            <div>
              If an account exists for <strong>{email}</strong>, a password reset instruction has
              been dispatched.
            </div>
          </div>

          {devOutbox?.token && (
            <div className="alert alert-primary">
              <Info size={16} aria-hidden="true" />
              <div>
                <div style={{ fontWeight: 700, marginBottom: 6 }}>
                  Non-Prod Dev Outbox Reset Notice
                </div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() =>
                    navigate(`/reset-password?token=${encodeURIComponent(devOutbox.token!)}`)
                  }
                >
                  Continue to password reset
                </button>
              </div>
            </div>
          )}

          <Link to="/reset-password" className="btn btn-secondary">
            Enter reset token manually
          </Link>
        </div>
      ) : (
        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <label className="field">
            <span className="field-label">Work Email</span>
            <input
              type="email"
              required
              className="input"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? "Sending..." : "Send reset instructions"}
          </button>
        </form>
      )}

      <div style={{ marginTop: 16, textAlign: "center" }} className="text-sm">
        <Link to="/login">Back to sign in</Link>
      </div>
    </AuthLayout>
  );
};

export const ResetPasswordPage: React.FC = () => {
  const { searchParams, navigate } = useRouter();
  const [token, setToken] = useState(searchParams.get("token") ?? "");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (newPassword.length < 8) {
      setError("New password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      await api.resetPassword({ token: token.trim(), new_password: newPassword });
      setDone(true);
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Reset failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthLayout title="Choose a new password" subtitle="Set a new password for your QuoteAI account.">
      {error && (
        <div className="alert alert-conflict" style={{ marginBottom: 14 }}>
          <AlertCircle size={16} aria-hidden="true" />
          <div>{error}</div>
        </div>
      )}

      {done ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="alert alert-confirmed">
            <CheckCircle2 size={16} aria-hidden="true" />
            <div>Password updated. Prior sessions have been signed out.</div>
          </div>
          <button type="button" className="btn btn-primary" onClick={() => navigate("/login")}>
            Sign in with new password
          </button>
        </div>
      ) : (
        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <label className="field">
            <span className="field-label">Reset Token</span>
            <input
              type="text"
              required
              className="input mono"
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
          </label>
          <label className="field">
            <span className="field-label">New Password</span>
            <PasswordField
              required
              minLength={8}
              className="input"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
          </label>
          <label className="field">
            <span className="field-label">Confirm Password</span>
            <PasswordField
              required
              minLength={8}
              className="input"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
            />
          </label>
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? "Updating..." : "Update password"}
          </button>
        </form>
      )}
    </AuthLayout>
  );
};

export const AcceptInvitePage: React.FC = () => {
  const { searchParams, navigate } = useRouter();
  const [token, setToken] = useState(searchParams.get("token") ?? "");
  const [status, setStatus] = useState<"idle" | "loading" | "done" | "error">("idle");
  const [message, setMessage] = useState<string | null>(null);

  const handleAccept = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!token.trim()) return;
    setStatus("loading");
    try {
      await api.acceptInvite(token.trim());
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      setStatus("done");
      setMessage("Invitation accepted! Entering workspace...");
      window.setTimeout(() => navigate("/inbox"), 700);
    } catch (err) {
      setStatus("error");
      setMessage(
        err instanceof QuoteAIApiError
          ? err.message
          : "Sign in with the invited email first, then accept the invite."
      );
    }
  };

  return (
    <AuthLayout
      title="Accept Workspace Invitation"
      subtitle="Join your team's QuoteAI organization."
    >
      {message && (
        <div
          className={`alert ${status === "done" ? "alert-confirmed" : "alert-conflict"}`}
          style={{ marginBottom: 14 }}
        >
          <div>{message}</div>
        </div>
      )}
      <form onSubmit={handleAccept} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <label className="field">
          <span className="field-label">Invitation Token</span>
          <input
            type="text"
            className="input mono"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            required
          />
        </label>
        <button type="submit" className="btn btn-primary" disabled={status === "loading"}>
          {status === "loading" ? "Joining..." : "Accept invitation"}
        </button>
      </form>
    </AuthLayout>
  );
};
