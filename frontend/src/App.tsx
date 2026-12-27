import React, { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { apiRequest, onSessionExpired } from "./lib/api";
import { useMe } from "./lib/hooks";
import { matchRoutePath, useRouter } from "./lib/router";
import { AppShell } from "./components/AppShell";
import { KeyboardShortcutsModal } from "./components/KeyboardShortcutsModal";
import { SessionExpiredModal } from "./components/SessionExpiredModal";
const ApprovalsPage = React.lazy(()=>import("./pages/ApprovalsPage").then(module=>({default:module.ApprovalsPage})));
import {
  AcceptInvitePage,
  ForgotPasswordPage,
  LoginPage,
  RegisterPage,
  ResetPasswordPage,
  VerifyEmailPage,
} from "./pages/AuthPages";
const CatalogPage = React.lazy(()=>import("./pages/CatalogPage").then(module=>({default:module.CatalogPage})));
const CustomersPage = React.lazy(()=>import("./pages/CustomersPage").then(module=>({default:module.CustomersPage})));
import { QuickQuote } from "./pages/QuickQuote";
import { HomePage } from "./pages/HomePage";
const InboxPage = React.lazy(()=>import("./pages/InboxPage").then(module=>({default:module.InboxPage})));
const OnboardingPage = React.lazy(()=>import("./pages/OnboardingPage").then(module=>({default:module.OnboardingPage})));
const QuoteStudioPage = React.lazy(()=>import("./pages/QuoteStudioPage").then(module=>({default:module.QuoteStudioPage})));
import { QuotesListPage } from "./pages/QuotesListPage";
const RfqWorkbenchPage = React.lazy(()=>import("./pages/RfqWorkbenchPage").then(module=>({default:module.RfqWorkbenchPage})));
import { SampleWalkthroughPage } from "./pages/SampleWalkthroughPage";
const SettingsPage = React.lazy(()=>import("./pages/SettingsPage").then(module=>({default:module.SettingsPage})));

const PUBLIC_PATHS = new Set([
  "/",
  "/sample",
  "/estimate",
  "/login",
  "/register",
  "/verify-email",
  "/forgot-password",
  "/reset-password",
  "/accept-invite",
]);

const ProtectedRoute: React.FC<{
  children: React.ReactNode;
  onOpenShortcuts: () => void;
}> = ({ children, onOpenShortcuts }) => {
  const { pathname, search, navigate } = useRouter();
  const { data: me, isLoading, isFetching, isError, error, refetch } = useMe(true);

  useEffect(() => {
    if (isError && error?.status !== 401) return;
    if (!isLoading && (isError || !me)) {
      navigate(`/login?next=${encodeURIComponent(pathname + search)}`, { replace: true });
    } else if (!isLoading && !isFetching && me && !me.workspace && pathname !== "/onboarding") {
      navigate("/onboarding", { replace: true });
    }
  }, [isLoading, isFetching, isError, error, me, pathname, search, navigate]);

  if (isLoading) {
    return (
      <div
        style={{
          minHeight: "100dvh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          gap: 10,
        }}
      >
        <Loader2 size={22} color="var(--color-primary)" />
        <span className="text-sm text-muted">Loading QuoteAI workspace...</span>
      </div>
    );
  }

  if (isError && error?.status !== 401) return <main className="qa-offline">
    <h1>Workspace unavailable</h1><p>Couldn’t load this workspace. Check your connection and try again.</p>
    <button className="btn btn-primary" onClick={()=>void refetch()}>Retry</button> <a href="/">Back to home</a>
  </main>;
  if (!me || !me.workspace) return null;

  return <AppShell onOpenShortcuts={onOpenShortcuts}>{children}</AppShell>;
};

export const App: React.FC = () => {
  const { pathname, navigate } = useRouter();
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [sessionExpiredOpen, setSessionExpiredOpen] = useState(false);

  useEffect(() => {
    return onSessionExpired(() => {
      if (!PUBLIC_PATHS.has(pathname)) {
        setSessionExpiredOpen(true);
      }
    });
  }, [pathname]);

  // Global `?` shortcut on public pages too
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);
      if (!inInput && e.key === "?" && PUBLIC_PATHS.has(pathname)) {
        e.preventDefault();
        setShortcutsOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pathname]);

  const service = useQuery({
    queryKey:["availability"], enabled:pathname==="/",
    queryFn:()=>apiRequest<{workspace:boolean;registration:boolean}>("/availability"),
    staleTime:30000,
  });
  let content: React.ReactNode = null;

  if (pathname === "/") {
    content = <HomePage availability={service.data} onOpenShortcuts={() => setShortcutsOpen(true)} />;
  } else if (pathname === "/estimate") {
    content = <QuickQuote />;
  } else if (pathname === "/sample") {
    content = <SampleWalkthroughPage />;
  } else if (pathname === "/login") {
    content = <LoginPage />;
  } else if (pathname === "/register") {
    content = <RegisterPage />;
  } else if (pathname === "/verify-email") {
    content = <VerifyEmailPage />;
  } else if (pathname === "/forgot-password") {
    content = <ForgotPasswordPage />;
  } else if (pathname === "/reset-password") {
    content = <ResetPasswordPage />;
  } else if (pathname === "/accept-invite") {
    content = <AcceptInvitePage />;
  } else if (pathname === "/onboarding") {
    content = <OnboardingPage />;
  } else {
    const rfqMatch = matchRoutePath("/rfqs/:id", pathname);
    const quoteMatch = matchRoutePath("/quotes/:id", pathname);

    let inner: React.ReactNode;
    if (pathname === "/inbox") {
      inner = <InboxPage />;
    } else if (rfqMatch) {
      inner = <RfqWorkbenchPage rfqId={rfqMatch.id} />;
    } else if (pathname === "/quotes") {
      inner = <QuotesListPage />;
    } else if (quoteMatch) {
      inner = <QuoteStudioPage quoteId={quoteMatch.id} />;
    } else if (pathname === "/catalog") {
      inner = <CatalogPage />;
    } else if (pathname === "/customers") {
      inner = <CustomersPage />;
    } else if (pathname === "/approvals") {
      inner = <ApprovalsPage />;
    } else if (pathname === "/settings") {
      inner = <SettingsPage />;
    } else {
      inner = (
        <div className="card card-padded" style={{ maxWidth: 480, margin: "40px auto", textAlign: "center" }}>
          <h1 className="section-title" style={{ marginBottom: 8 }}>Page not found</h1>
          <p className="text-sm text-muted" style={{ margin: "0 0 16px" }}>
            The requested path <span className="mono">{pathname}</span> does not exist.
          </p>
          <button type="button" className="btn btn-primary" onClick={() => navigate("/inbox")}>
            Go to RFQ Inbox
          </button>
        </div>
      );
    }

    content = (
      <ProtectedRoute onOpenShortcuts={() => setShortcutsOpen(true)}>
        {inner}
      </ProtectedRoute>
    );
  }

  return (
    <>
      <React.Suspense fallback={<div className="qa-wait" role="status"><Loader2 size={23}/> Loading workspace…</div>}>
        {content}
      </React.Suspense>
      <KeyboardShortcutsModal open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />
      <SessionExpiredModal open={sessionExpiredOpen} onClose={() => setSessionExpiredOpen(false)} />
    </>
  );
};

export default App;
