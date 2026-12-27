import React, { useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { ArrowRight, Search } from "lucide-react";
import { formatCurrency, formatDate } from "../lib/format";
import { useMe, useQuotes } from "../lib/hooks";
import { Link, useRouter } from "../lib/router";
import type { QuoteRecord } from "../types/api";
import { QuoteStatusBadge } from "../components/StatusBadge";

const col = createColumnHelper<QuoteRecord>();

const QUOTE_TABS = [
  { key: "all", label: "All Quotes" },
  { key: "draft", label: "Drafts" },
  { key: "submitted", label: "Pending Approval" },
  { key: "approved", label: "Approved" },
  { key: "issued", label: "Issued" },
];

export const QuotesListPage: React.FC = () => {
  const { navigate } = useRouter();
  const { data: me } = useMe(true);
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const { data: quotes = [], isLoading } = useQuotes(statusFilter);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return quotes;
    return quotes.filter(
      (item) =>
        (item.quote_number ?? "").toLowerCase().includes(q) ||
        (item.customer_name ?? "").toLowerCase().includes(q)
    );
  }, [quotes, search]);

  const timezone = me?.workspace?.timezone ?? "Asia/Kolkata";

  const columns = useMemo(
    () => [
      col.accessor("quote_number", {
        header: "Quote #",
        cell: (info) => (
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Link
              to={`/quotes/${info.row.original._id}`}
              className="mono"
              style={{ fontWeight: 700, color: "var(--color-primary)" }}
            >
              {info.getValue() || `Draft (${info.row.original._id.slice(-6)})`}
            </Link>
            {info.row.original.is_sample && <span className="badge badge-pending">SAMPLE</span>}
          </div>
        ),
      }),
      col.accessor("customer_name", {
        header: "Customer",
        cell: (info) => <span style={{ fontWeight: 600 }}>{info.getValue() || "Buyer"}</span>,
      }),
      col.accessor("status", {
        header: "Status",
        cell: (info) => <QuoteStatusBadge status={info.getValue()} />,
      }),
      col.accessor("current_version", {
        header: "Version",
        cell: (info) => <span className="mono">v{info.getValue()}</span>,
      }),
      col.display({
        id: "grand_total",
        header: () => <div className="num">Grand Total</div>,
        cell: (info) => {
          const q = info.row.original;
          const rev =
            q.revisions?.find((r) => r.version === q.current_version) ?? q.revisions?.[0];
          return (
            <div className="num mono" style={{ fontWeight: 700 }}>
              {rev ? formatCurrency(rev.totals.grand_total, rev.currency) : "—"}
            </div>
          );
        },
      }),
      col.display({
        id: "valid_until",
        header: "Valid Until",
        cell: (info) => {
          const q = info.row.original;
          const rev =
            q.revisions?.find((r) => r.version === q.current_version) ?? q.revisions?.[0];
          return (
            <span className="mono text-muted">
              {rev ? formatDate(rev.valid_until, timezone) : "—"}
            </span>
          );
        },
      }),
      col.display({
        id: "open",
        header: "",
        cell: (info) => (
          <div style={{ textAlign: "right" }}>
            <Link to={`/quotes/${info.row.original._id}`} className="btn btn-secondary btn-sm">
              Open Studio <ArrowRight size={13} aria-hidden="true" />
            </Link>
          </div>
        ),
      }),
    ],
    [timezone]
  );

  const table = useReactTable({
    data: filtered,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div>
        <h1 className="page-title">Quotations</h1>
        <p className="text-sm text-muted" style={{ margin: "4px 0 0" }}>
          Inspect draft, pending-approval, and immutable issued quotation revisions.
        </p>
      </div>

      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          flexWrap: "wrap",
        }}
      >
        <div className="tabs-bar" role="tablist">
          {QUOTE_TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={statusFilter === t.key}
              className={`tab-btn ${statusFilter === t.key ? "active" : ""}`}
              onClick={() => setStatusFilter(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div style={{ position: "relative", minWidth: 240 }}>
          <Search
            size={14}
            aria-hidden="true"
            style={{
              position: "absolute",
              left: 10,
              top: "50%",
              transform: "translateY(-50%)",
              color: "var(--color-ink-muted)",
            }}
          />
          <input
            type="search"
            className="input input-sm"
            placeholder="Search quote # or buyer"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ paddingLeft: 30 }}
          />
        </div>
      </div>

      {isLoading ? (
        <div className="card card-padded" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {[1, 2, 3].map((n) => (
            <div key={n} className="skeleton" style={{ height: 42 }} />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div className="card card-padded" style={{ textAlign: "center", padding: "36px 20px" }}>
          <div style={{ fontWeight: 700, marginBottom: 6 }}>No quotations in this status</div>
          <p className="text-sm text-muted" style={{ margin: "0 0 14px" }}>
            Review lines inside an RFQ Workbench and click “Review quote” to generate a draft.
          </p>
          <Link to="/inbox" className="btn btn-primary">
            Go to RFQ Inbox
          </Link>
        </div>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              {table.getHeaderGroups().map((hg) => (
                <tr key={hg.id}>
                  {hg.headers.map((header) => (
                    <th key={header.id}>
                      {header.isPlaceholder
                        ? null
                        : flexRender(header.column.columnDef.header, header.getContext())}
                    </th>
                  ))}
                </tr>
              ))}
            </thead>
            <tbody>
              {table.getRowModel().rows.map((row) => (
                <tr
                  key={row.id}
                  style={{ cursor: "pointer" }}
                  onClick={(e) => {
                    if ((e.target as HTMLElement).closest("a, button")) return;
                    navigate(`/quotes/${row.original._id}`);
                  }}
                >
                  {row.getVisibleCells().map((cell) => (
                    <td key={cell.id}>
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
