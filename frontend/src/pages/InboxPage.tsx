import React, { useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import {
  ArrowRight,
  CheckCircle2,
  FilePlus2,
  Package,
  Play,
  Plus,
  Search,
  Users,
} from "lucide-react";
import { formatCurrency, formatDate } from "../lib/format";
import { useCustomers, useMe, useProducts, useRfqs } from "../lib/hooks";
import { Link, useRouter } from "../lib/router";
import type { Rfq } from "../types/api";
import { NewRfqModal } from "../components/NewRfqModal";
import { RfqStatusBadge } from "../components/StatusBadge";

const col = createColumnHelper<Rfq>();

const STATUS_TABS = [
  { key: "all", label: "All RFQs" },
  { key: "reviewing", label: "Needs Review" },
  { key: "awaiting_clarification", label: "Awaiting Buyer" },
  { key: "ready_for_quote", label: "Ready to Quote" },
  { key: "quoted", label: "Quoted" },
];

export const InboxPage: React.FC = () => {
  const { navigate } = useRouter();
  const { data: me } = useMe(true);
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [newRfqOpen, setNewRfqOpen] = useState(false);

  const { data: rfqs = [], isLoading } = useRfqs(statusFilter);
  const { data: products = [] } = useProducts({}, Boolean(me?.workspace));
  const { data: customers = [] } = useCustomers(Boolean(me?.workspace));

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return rfqs;
    return rfqs.filter(
      (r) =>
        r.rfq_number.toLowerCase().includes(q) ||
        (r.customer_name ?? "").toLowerCase().includes(q) ||
        (r.destination ?? "").toLowerCase().includes(q)
    );
  }, [rfqs, search]);

  const timezone = me?.workspace?.timezone ?? "Asia/Kolkata";

  const columns = useMemo(
    () => [
      col.accessor("rfq_number", {
        header: "RFQ #",
        cell: (info) => (
          <Link
            to={`/rfqs/${info.row.original._id}`}
            className="mono"
            style={{ fontWeight: 700, color: "var(--color-primary)" }}
          >
            {info.getValue()}
          </Link>
        ),
      }),
      col.accessor("customer_name", {
        header: "Customer",
        cell: (info) => (
          <div>
            <div style={{ fontWeight: 600 }}>{info.getValue() || "Walk-in / Unassigned"}</div>
            {info.row.original.destination && (
              <div className="text-xs text-muted">{info.row.original.destination}</div>
            )}
          </div>
        ),
      }),
      col.accessor("status", {
        header: "Status",
        cell: (info) => <RfqStatusBadge status={info.getValue()} />,
      }),
      col.display({
        id: "progress",
        header: "Line Progress",
        cell: (info) => {
          const r = info.row.original;
          const total = r.line_count_active ?? 0;
          const reviewed = r.reviewed_count ?? 0;
          const unresolved = r.unresolved_count ?? Math.max(0, total - reviewed);
          return (
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span className="mono" style={{ fontWeight: 600 }}>
                {reviewed}/{total}
              </span>
              {unresolved > 0 && (
                <span className="badge badge-pending">{unresolved} unresolved</span>
              )}
            </div>
          );
        },
      }),
      col.accessor("confirmed_subtotal", {
        header: () => <div className="num">Confirmed Subtotal</div>,
        cell: (info) => (
          <div className="num mono" style={{ fontWeight: 600 }}>
            {info.getValue()
              ? formatCurrency(info.getValue(), info.row.original.currency)
              : "—"}
          </div>
        ),
      }),
      col.accessor("due_date", {
        header: "Due Date",
        cell: (info) => (
          <span className="mono text-muted">
            {formatDate(info.getValue() ?? info.row.original.received_at, timezone)}
          </span>
        ),
      }),
      col.display({
        id: "open",
        header: "",
        cell: (info) => (
          <div style={{ textAlign: "right" }}>
            <Link
              to={`/rfqs/${info.row.original._id}`}
              className="btn btn-secondary btn-sm"
            >
              Review <ArrowRight size={13} aria-hidden="true" />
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

  const showOnboardingChecklist =
    !isLoading && !me?.is_sample && (products.length === 0 || rfqs.length === 0);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <div
        style={{
          display: "flex",
          alignItems: "flex-end",
          justifyContent: "space-between",
          gap: 12,
          flexWrap: "wrap",
        }}
      >
        <div>
          <h1 className="page-title">RFQ Inbox</h1>
          <p className="text-sm text-muted" style={{ margin: "4px 0 0" }}>
            Review incoming buyer enquiries, resolve technical conflicts, and issue verified
            quotations.
          </p>
        </div>
        <button type="button" className="btn btn-primary" onClick={() => setNewRfqOpen(true)}>
          <Plus size={16} aria-hidden="true" />
          New RFQ
        </button>
      </div>

      {/* Onboarding Checklist for new workspaces */}
      {showOnboardingChecklist && (
        <section className="card card-padded" aria-label="Workspace setup checklist">
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
              flexWrap: "wrap",
              marginBottom: 14,
            }}
          >
            <div>
              <h2 className="section-title">Get your quoting workflow ready</h2>
              <p className="text-xs text-muted" style={{ margin: "4px 0 0" }}>
                Complete these steps to start matching buyer enquiries against your SKUs.
              </p>
            </div>
            <Link to="/sample" className="btn btn-secondary btn-sm">
              <Play size={14} aria-hidden="true" />
              Try 90-sec sample RFQ
            </Link>
          </div>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: 12,
            }}
          >
            <Link
              to="/catalog"
              className="card card-padded"
              style={{
                textDecoration: "none",
                color: "inherit",
                background: products.length > 0 ? "var(--color-confirmed-soft)" : "var(--color-canvas)",
                borderColor:
                  products.length > 0 ? "var(--color-confirmed-border)" : "var(--color-border)",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                {products.length > 0 ? (
                  <CheckCircle2 size={16} color="var(--color-confirmed)" />
                ) : (
                  <Package size={16} color="var(--color-primary)" />
                )}
                <span style={{ fontWeight: 700, fontSize: 14 }}>
                  1. Import SKU catalogue
                </span>
              </div>
              <div className="text-xs text-muted">
                {products.length > 0
                  ? `${products.length} products indexed`
                  : "Upload CSV/XLSX with grades, units, MOQ & prices"}
              </div>
            </Link>

            <Link
              to="/customers"
              className="card card-padded"
              style={{
                textDecoration: "none",
                color: "inherit",
                background:
                  customers.length > 0 ? "var(--color-confirmed-soft)" : "var(--color-canvas)",
                borderColor:
                  customers.length > 0 ? "var(--color-confirmed-border)" : "var(--color-border)",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                {customers.length > 0 ? (
                  <CheckCircle2 size={16} color="var(--color-confirmed)" />
                ) : (
                  <Users size={16} color="var(--color-primary)" />
                )}
                <span style={{ fontWeight: 700, fontSize: 14 }}>2. Add buyers &amp; terms</span>
              </div>
              <div className="text-xs text-muted">
                {customers.length > 0
                  ? `${customers.length} customers active`
                  : "Configure payment terms, currency & price books"}
              </div>
            </Link>

            <button
              type="button"
              onClick={() => setNewRfqOpen(true)}
              className="card card-padded"
              style={{
                textAlign: "left",
                background: rfqs.length > 0 ? "var(--color-confirmed-soft)" : "var(--color-canvas)",
                borderColor:
                  rfqs.length > 0 ? "var(--color-confirmed-border)" : "var(--color-border)",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                <FilePlus2 size={16} color="var(--color-primary)" />
                <span style={{ fontWeight: 700, fontSize: 14 }}>3. Ingest first RFQ</span>
              </div>
              <div className="text-xs text-muted">
                Paste buyer text or upload PDF, Excel, or scan image
              </div>
            </button>
          </div>
        </section>
      )}

      {/* Filter Bar */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          flexWrap: "wrap",
        }}
      >
        <div className="tabs-bar" role="tablist" aria-label="Filter RFQs by status">
          {STATUS_TABS.map((tab) => (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={statusFilter === tab.key}
              className={`tab-btn ${statusFilter === tab.key ? "active" : ""}`}
              onClick={() => setStatusFilter(tab.key)}
            >
              {tab.label}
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
            placeholder="Filter by RFQ #, buyer, location"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ paddingLeft: 30 }}
          />
        </div>
      </div>

      {/* RFQ Table */}
      {isLoading ? (
        <div className="card card-padded" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {[1, 2, 3, 4].map((n) => (
            <div key={n} className="skeleton" style={{ height: 42, width: "100%" }} />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div className="card card-padded" style={{ textAlign: "center", padding: "40px 20px" }}>
          <div style={{ fontWeight: 700, fontSize: 16, marginBottom: 6 }}>No RFQs match this view</div>
          <p className="text-sm text-muted" style={{ margin: "0 0 16px" }}>
            Create a new RFQ from an email, spreadsheet, or PDF, or inspect the interactive sample
            RFQ.
          </p>
          <div style={{ display: "flex", justifyContent: "center", gap: 10, flexWrap: "wrap" }}>
            <button type="button" className="btn btn-primary" onClick={() => setNewRfqOpen(true)}>
              <Plus size={15} aria-hidden="true" />
              New RFQ
            </button>
            <Link to="/sample" className="btn btn-secondary">
              Try sample RFQ
            </Link>
          </div>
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
                    navigate(`/rfqs/${row.original._id}`);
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

      <NewRfqModal
        open={newRfqOpen}
        onClose={() => setNewRfqOpen(false)}
        defaultCurrency={me?.workspace?.default_currency ?? "INR"}
      />
    </div>
  );
};
