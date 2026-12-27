import React, { useEffect, useRef, useState } from "react";
import {
  CheckSquare,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  FileText,
  HelpCircle,
  Inbox,
  LogOut,
  Menu,
  Package,
  Plus,
  RotateCcw,
  Search,
  Settings,
  ShieldAlert,
  Users,
  X,
} from "lucide-react";
import { api, setActiveWorkspaceId } from "../lib/api";
import { queryClient, useMe } from "../lib/hooks";
import { Link, useRouter } from "../lib/router";
import { Logo } from "./Logo";
import { NewRfqModal } from "./NewRfqModal";

interface AppShellProps {
  children: React.ReactNode;
  onOpenShortcuts: () => void;
  title?: string;
}

const NAV_ITEMS = [
  { label: "RFQ Inbox", to: "/inbox", Icon: Inbox, match: ["/inbox", "/rfqs"] },
  { label: "Quotes", to: "/quotes", Icon: FileText, match: ["/quotes"] },
  { label: "Approvals", to: "/approvals", Icon: CheckSquare, match: ["/approvals"] },
  { label: "Catalogue", to: "/catalog", Icon: Package, match: ["/catalog"] },
  { label: "Customers", to: "/customers", Icon: Users, match: ["/customers"] },
  { label: "Settings", to: "/settings", Icon: Settings, match: ["/settings"] },
];

export const AppShell: React.FC<AppShellProps> = ({ children, onOpenShortcuts }) => {
  const { pathname, navigate } = useRouter();
  const { data: me } = useMe(true);
  const [collapsed, setCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [wsOpen, setWsOpen] = useState(false);
  const [newRfqOpen, setNewRfqOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [resettingSample, setResettingSample] = useState(false);
  const searchInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setDrawerOpen(false);
  }, [pathname]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);
      if (inInput) return;

      if (e.key === "/" && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        searchInputRef.current?.focus();
      } else if (e.key === "?" && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        onOpenShortcuts();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onOpenShortcuts]);

  const handleGlobalSearch = (e: React.FormEvent) => {
    e.preventDefault();
    const q = searchQuery.trim();
    if (!q) return;
    navigate(`/catalog?q=${encodeURIComponent(q)}`);
  };

  const handleResetSample = async () => {
    setResettingSample(true);
    try {
      const res = await api.resetSample();
      await queryClient.invalidateQueries();
      if (res.rfq?._id) {
        navigate(`/rfqs/${res.rfq._id}?sample=1`);
      }
    } finally {
      setResettingSample(false);
    }
  };

  const handleSignOut = async () => {
    try {
      await api.logout();
    } catch {
      // ignore
    }
    setActiveWorkspaceId(null);
    queryClient.clear();
    navigate("/login");
  };

  const workspace = me?.workspace;
  const isSample = Boolean(me?.is_sample || workspace?.is_sample);

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      {drawerOpen && (
        <div
          className="tablet-drawer-backdrop"
          onClick={() => setDrawerOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside
        className={`app-rail ${collapsed ? "collapsed" : ""} ${drawerOpen ? "drawer-open" : ""}`}
        aria-label="Primary navigation"
      >
        <div className="app-rail-header">
          <Link
            to="/inbox"
            style={{
              display: "flex",
              alignItems: "center",
              gap: 10,
              color: "#FFFFFF",
              textDecoration: "none",
              minWidth: 0,
            }}
          >
            <Logo variant={collapsed ? "mark" : "wordmark"} size={30} />
          </Link>
          <button
            type="button"
            className="btn btn-ghost btn-sm desktop-only"
            onClick={() => setCollapsed((c) => !c)}
            aria-label={collapsed ? "Expand navigation rail" : "Collapse navigation rail"}
            style={{ color: "#cbd5e1", padding: "0 6px" }}
          >
            {collapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm mobile-only"
            onClick={() => setDrawerOpen(false)}
            aria-label="Close navigation menu"
            style={{ color: "#cbd5e1" }}
          >
            <X size={18} />
          </button>
        </div>

        {/* Workspace Switcher */}
        <div style={{ padding: "10px 10px 4px", position: "relative" }}>
          <button
            type="button"
            onClick={() => setWsOpen((o) => !o)}
            style={{
              width: "100%",
              display: "flex",
              alignItems: "center",
              justifyContent: collapsed ? "center" : "space-between",
              gap: 8,
              padding: "8px 10px",
              borderRadius: "var(--radius-md)",
              border: "1px solid rgba(255,255,255,0.12)",
              background: "rgba(255,255,255,0.06)",
              color: "#FFFFFF",
              fontSize: 13,
              fontWeight: 600,
              textAlign: "left",
            }}
            title={workspace?.name ?? "Select workspace"}
          >
            {collapsed ? (
              <span className="mono">{(workspace?.quote_prefix ?? "Q").slice(0, 2)}</span>
            ) : (
              <>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div
                    style={{
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {workspace?.name ?? "Workspace"}
                  </div>
                  <div style={{ fontSize: 11, color: "#94a3b8" }} className="mono">
                    {workspace?.quote_prefix ?? "QAI"} · {workspace?.default_currency ?? "INR"}
                  </div>
                </div>
                <ChevronDown size={15} aria-hidden="true" />
              </>
            )}
          </button>

          {wsOpen && !collapsed && (
            <div
              className="card"
              style={{
                position: "absolute",
                left: 10,
                right: 10,
                top: "100%",
                marginTop: 6,
                zIndex: 60,
                padding: 6,
                color: "var(--color-ink)",
                boxShadow: "var(--shadow-md)",
              }}
            >
              <div className="text-xs text-muted" style={{ padding: "4px 8px", fontWeight: 600 }}>
                Switch Workspace
              </div>
              {(me?.workspaces ?? (workspace ? [workspace] : [])).map((ws) => (
                <button
                  key={ws._id}
                  type="button"
                  className="btn btn-ghost btn-sm"
                  style={{
                    width: "100%",
                    justifyContent: "space-between",
                    background: ws._id === workspace?._id ? "var(--color-primary-soft)" : undefined,
                  }}
                  onClick={() => {
                    setActiveWorkspaceId(ws._id);
                    setWsOpen(false);
                    navigate("/inbox", { replace: true });
                    void queryClient.resetQueries();
                  }}
                >
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{ws.name}</span>
                  <span className="mono text-xs">{ws.quote_prefix}</span>
                </button>
              ))}
              {!isSample && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  style={{ width: "100%", justifyContent: "flex-start", color: "var(--color-primary)" }}
                  onClick={() => {
                    setWsOpen(false);
                    navigate("/onboarding?new=1");
                  }}
                >
                  <Plus size={14} /> Create workspace
                </button>
              )}
            </div>
          )}
        </div>

        {/* Navigation Links */}
        <nav className="app-rail-nav">
          {NAV_ITEMS.map(({ label, to, Icon, match }) => {
            const active = match.some((m) => pathname === m || pathname.startsWith(`${m}/`));
            return (
              <Link
                key={to}
                to={to}
                className={`rail-link ${active ? "active" : ""}`}
                title={collapsed ? label : undefined}
              >
                <Icon size={18} aria-hidden="true" style={{ flexShrink: 0 }} />
                {!collapsed && <span>{label}</span>}
              </Link>
            );
          })}
        </nav>

        {/* User Footer */}
        <div
          style={{
            padding: 12,
            borderTop: "1px solid rgba(255,255,255,0.08)",
            display: "flex",
            flexDirection: "column",
            gap: 8,
          }}
        >
          {!collapsed && me?.user && (
            <div style={{ fontSize: 12.5 }}>
              <div style={{ fontWeight: 600, color: "#FFFFFF" }}>{me.user.full_name}</div>
              <div
                style={{
                  color: "#94a3b8",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                {me.user.email}
              </div>
              <div style={{ marginTop: 4, display: "flex", flexWrap: "wrap", gap: 4 }}>
                {(me.roles ?? []).map((r) => (
                  <span
                    key={r}
                    style={{
                      fontSize: 10.5,
                      padding: "1px 6px",
                      borderRadius: 4,
                      background: "rgba(255,255,255,0.12)",
                      color: "#e2e8f0",
                    }}
                  >
                    {r.replace(/_/g, " ")}
                  </span>
                ))}
              </div>
            </div>
          )}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={handleSignOut}
            style={{
              justifyContent: collapsed ? "center" : "flex-start",
              color: "#cbd5e1",
              width: "100%",
            }}
            title="Sign out"
          >
            <LogOut size={15} aria-hidden="true" />
            {!collapsed && <span>{isSample ? "Exit sample" : "Sign out"}</span>}
          </button>
        </div>
      </aside>

      <div className="app-main-col">
        <header className="app-topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 10, flex: 1, minWidth: 0 }}>
            <button
              type="button"
              className="btn btn-ghost btn-sm mobile-touch-target tablet-and-mobile-only"
              onClick={() => setDrawerOpen(true)}
              aria-label="Open navigation menu"
            >
              <Menu size={19} aria-hidden="true" />
            </button>

            <form
              onSubmit={handleGlobalSearch}
              style={{ flex: 1, maxWidth: 380, position: "relative" }}
            >
              <Search
                size={15}
                aria-hidden="true"
                style={{
                  position: "absolute",
                  left: 11,
                  top: "50%",
                  transform: "translateY(-50%)",
                  color: "var(--color-ink-muted)",
                  pointerEvents: "none",
                }}
              />
              <input
                ref={searchInputRef}
                type="search"
                className="input input-sm"
                placeholder="Search SKU, part code, or press /"
                aria-label="Search catalog SKUs and part codes"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                style={{ paddingLeft: 32 }}
              />
            </form>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
            {isSample ? (
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <span className="badge badge-pending" title="Isolated fictional walkthrough workspace">
                  <ShieldAlert size={13} aria-hidden="true" />
                  <span>SAMPLE</span>
                </span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm desktop-only"
                  onClick={handleResetSample}
                  disabled={resettingSample}
                >
                  <RotateCcw size={13} aria-hidden="true" />
                  {resettingSample ? "Resetting..." : "Reset sample"}
                </button>
                <Link to="/register" className="btn btn-navy btn-sm desktop-only">
                  Create workspace
                </Link>
              </div>
            ) : (
              workspace && (
                <span className="badge badge-neutral desktop-only mono">
                  {workspace.default_currency} · {workspace.timezone}
                </span>
              )
            )}

            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => setNewRfqOpen(true)}
            >
              <Plus size={15} aria-hidden="true" />
              <span>New RFQ</span>
            </button>

            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onOpenShortcuts}
              aria-label="Keyboard shortcuts and help"
              title="Keyboard shortcuts (?)"
            >
              <HelpCircle size={16} aria-hidden="true" />
            </button>
          </div>
        </header>

        <main id="main-content" className="app-content">
          {children}
        </main>
      </div>

      <NewRfqModal
        open={newRfqOpen}
        onClose={() => setNewRfqOpen(false)}
        defaultCurrency={workspace?.default_currency ?? "INR"}
      />
    </div>
  );
};
