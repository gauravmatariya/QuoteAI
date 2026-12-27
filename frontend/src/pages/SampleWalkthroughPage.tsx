import React, { useEffect, useState } from "react";
import { AlertCircle, Loader2, RefreshCw } from "lucide-react";
import { QuickQuote } from "./QuickQuote";
import { apiRequest, api, QuoteAIApiError, setActiveWorkspaceId } from "../lib/api";
import { queryClient } from "../lib/hooks";
import { Link, useRouter } from "../lib/router";
import { Logo } from "../components/Logo";

export const SampleWalkthroughPage: React.FC = () => {
  const { navigate } = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  const [offline,setOffline] = useState(false);
  const pending = React.useRef<ReturnType<typeof api.bootstrapSample> | null>(null);
  useEffect(() => {
    let active = true;
    setError(null);
    pending.current ??= apiRequest<{workspace:boolean}>("/availability").then(status=>{
      if(!status.workspace) throw new QuoteAIApiError({code:"DB_UNAVAILABLE",message:"Workspace unavailable",status:503});
      return api.bootstrapSample();
    });
    pending.current
      .then(async (res) => {
        if (!active) return;
        queryClient.clear();
        setActiveWorkspaceId(null);
        if (res.workspace?._id) {
          setActiveWorkspaceId(res.workspace._id);
        }
        if (res.fictional_buyer_reply) {
          sessionStorage.setItem("quoteai_sample_reply", res.fictional_buyer_reply);
        }
        await queryClient.invalidateQueries({ queryKey: ["me"] });
        if (res.rfq?._id) {
          navigate(`/rfqs/${res.rfq._id}?sample=1`, { replace: true });
        } else {
          navigate("/inbox?sample=1", { replace: true });
        }
      })
      .catch((err) => {
        if (!active) return;
        pending.current = null;
        if(err instanceof QuoteAIApiError && err.code==="DB_UNAVAILABLE"){setOffline(true);return;}
        setError(
          err instanceof QuoteAIApiError
            ? err.message
            : "Could not initialize the isolated sample workspace."
        );
      });

    return () => {
      active = false;
    };
  }, [attempt, navigate]);

  if(offline)return <QuickQuote offline/>;
  return (
    <div
      style={{
        minHeight: "100dvh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 20,
      }}
    >
      <div className="card card-padded" style={{ maxWidth: 480, width: "100%", textAlign: "center" }}>
        <div style={{ display: "flex", justifyContent: "center", marginBottom: 16 }}>
          <Logo variant="wordmark" size={34} />
        </div>

        {error ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div className="alert alert-conflict" style={{ textAlign: "left" }}>
              <AlertCircle size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                <strong>Sample workspace unavailable.</strong> {error}
              </div>
            </div>
            <div style={{ display: "flex", gap: 10, justifyContent: "center" }}>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setAttempt((n) => n + 1)}
              >
                <RefreshCw size={15} aria-hidden="true" />
                Retry sample setup
              </button>
              <Link to="/" className="btn btn-secondary">
                Back to home
              </Link>
            </div>
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 10 }}>
            <Loader2 size={26} color="var(--color-primary)" aria-hidden="true" />
            <h1 className="section-title">Preparing isolated sample RFQ...</h1>
            <p className="text-sm text-muted" style={{ margin: 0 }}>
              Loading fictional Kestrel Fasteners &amp; Hardware Pvt Ltd catalogue, multi-format RFQ
              lines, and sample pricing rules.
            </p>
          </div>
        )}
      </div>
    </div>
  );
};
