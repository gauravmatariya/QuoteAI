import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

interface RouterState {
  pathname: string;
  search: string;
  hash: string;
}

type UnsavedGuardFn = () => boolean;

interface RouterContextValue extends RouterState {
  navigate: (to: string, options?: { replace?: boolean }) => void;
  setUnsavedGuard: (id: string, isDirtyFn: UnsavedGuardFn | null) => void;
  searchParams: URLSearchParams;
}

const RouterContext = createContext<RouterContextValue | null>(null);

function readLocation(): RouterState {
  if (typeof window === "undefined") {
    return { pathname: "/", search: "", hash: "" };
  }
  return {
    pathname: window.location.pathname || "/",
    search: window.location.search || "",
    hash: window.location.hash || "",
  };
}

export const RouterProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [loc, setLoc] = useState<RouterState>(readLocation);
  const guardsRef = useRef<Map<string, UnsavedGuardFn>>(new Map());

  const hasUnsavedChanges = useCallback((): boolean => {
    for (const fn of guardsRef.current.values()) {
      if (fn()) return true;
    }
    return false;
  }, []);

  useEffect(() => {
    const onPop = () => {
      setLoc(readLocation());
    };
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (hasUnsavedChanges()) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("popstate", onPop);
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => {
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("beforeunload", onBeforeUnload);
    };
  }, [hasUnsavedChanges]);

  const setUnsavedGuard = useCallback((id: string, fn: UnsavedGuardFn | null) => {
    if (!fn) {
      guardsRef.current.delete(id);
    } else {
      guardsRef.current.set(id, fn);
    }
  }, []);

  const navigate = useCallback(
    (to: string, options?: { replace?: boolean }) => {
      if (typeof window === "undefined") return;
      const targetUrl = new URL(to, window.location.origin);
      const samePath =
        targetUrl.pathname === window.location.pathname &&
        targetUrl.search === window.location.search;
      if (!samePath && hasUnsavedChanges()) {
        const proceed = window.confirm(
          "You have unsaved changes. Leave this screen and discard unsaved edits?"
        );
        if (!proceed) return;
      }
      if (options?.replace) {
        window.history.replaceState({}, "", targetUrl.pathname + targetUrl.search + targetUrl.hash);
      } else {
        window.history.pushState({}, "", targetUrl.pathname + targetUrl.search + targetUrl.hash);
      }
      setLoc({
        pathname: targetUrl.pathname,
        search: targetUrl.search,
        hash: targetUrl.hash,
      });
      if (!targetUrl.hash) {
        window.scrollTo(0, 0);
      }
    },
    [hasUnsavedChanges]
  );

  const searchParams = useMemo(() => new URLSearchParams(loc.search), [loc.search]);

  const value = useMemo<RouterContextValue>(
    () => ({
      ...loc,
      navigate,
      setUnsavedGuard,
      searchParams,
    }),
    [loc, navigate, setUnsavedGuard, searchParams]
  );

  return <RouterContext.Provider value={value}>{children}</RouterContext.Provider>;
};

export function useRouter(): RouterContextValue {
  const ctx = useContext(RouterContext);
  if (!ctx) {
    throw new Error("useRouter must be used inside RouterProvider");
  }
  return ctx;
}

export function useUnsavedChangesGuard(id: string, isDirty: boolean): void {
  const { setUnsavedGuard } = useRouter();
  const dirtyRef = useRef(isDirty);
  dirtyRef.current = isDirty;

  useEffect(() => {
    setUnsavedGuard(id, () => dirtyRef.current);
    return () => setUnsavedGuard(id, null);
  }, [id, setUnsavedGuard]);
}

export function matchRoutePath(
  pattern: string,
  pathname: string
): Record<string, string> | null {
  const pParts = pattern.replace(/\/+$/, "").split("/").filter(Boolean);
  const aParts = pathname.replace(/\/+$/, "").split("/").filter(Boolean);
  if (pParts.length !== aParts.length) return null;
  const params: Record<string, string> = {};
  for (let i = 0; i < pParts.length; i++) {
    const seg = pParts[i];
    if (seg.startsWith(":")) {
      params[seg.slice(1)] = decodeURIComponent(aParts[i]);
    } else if (seg !== aParts[i]) {
      return null;
    }
  }
  return params;
}

interface LinkProps extends React.AnchorHTMLAttributes<HTMLAnchorElement> {
  to: string;
  replace?: boolean;
}

export const Link: React.FC<LinkProps> = ({ to, replace, onClick, children, ...rest }) => {
  const { navigate } = useRouter();
  return (
    <a
      href={to}
      onClick={(e) => {
        onClick?.(e);
        if (
          e.defaultPrevented ||
          e.metaKey ||
          e.ctrlKey ||
          e.shiftKey ||
          e.altKey ||
          rest.target === "_blank"
        ) {
          return;
        }
        if (to.startsWith("#")) return;
        e.preventDefault();
        navigate(to, { replace });
      }}
      {...rest}
    >
      {children}
    </a>
  );
};
