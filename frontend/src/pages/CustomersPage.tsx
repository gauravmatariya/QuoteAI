import React, { useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { BookOpen, Plus, Search, Tag } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api, QuoteAIApiError } from "../lib/api";
import { formatCurrency } from "../lib/format";
import {
  canEditRfqAndQuote,
  queryClient,
  useCustomers,
  useMe,
  usePriceBooks,
  useProducts,
} from "../lib/hooks";
import type { Customer } from "../types/api";
import { Modal } from "../components/Modal";

const col = createColumnHelper<Customer>();

export const CustomersPage: React.FC = () => {
  const { data: me } = useMe(true);
  const canEdit = canEditRfqAndQuote(me?.roles);
  const { data: customers = [], isLoading } = useCustomers();
  const { data: priceBooks = [] } = usePriceBooks();
  const { data: products = [] } = useProducts({ active_only: true }, true);

  const [tab, setTab] = useState<"customers" | "pricebooks">("customers");
  const [search, setSearch] = useState("");
  const [customerModalOpen, setCustomerModalOpen] = useState(false);
  const [selectedCustomer, setSelectedCustomer] = useState<Customer | null>(null);
  const [custForm, setCustForm] = useState({
    customer_code: "",
    name: "",
    contact_name: "",
    contact_email: "",
    preferred_currency: me?.workspace?.default_currency ?? "INR",
    payment_terms: "Net 30 days",
    delivery_terms: "Ex-Works",
    bill_to: "",
    ship_to: "",
    price_book_id: "",
  });
  const [aliasText, setAliasText] = useState("");
  const [aliasProductId, setAliasProductId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const { data: aliases = [] } = useQuery({
    queryKey: ["customer-aliases", selectedCustomer?._id],
    queryFn: () => api.listCustomerAliases(selectedCustomer!._id),
    enabled: Boolean(selectedCustomer?._id),
  });

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return customers;
    return customers.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.customer_code.toLowerCase().includes(q) ||
        (c.contact_email ?? "").toLowerCase().includes(q)
    );
  }, [customers, search]);

  const columns = useMemo(
    () => [
      col.accessor("customer_code", {
        header: "Code",
        cell: (info) => <span className="mono" style={{ fontWeight: 700 }}>{info.getValue()}</span>,
      }),
      col.accessor("name", {
        header: "Buyer / Organization",
        cell: (info) => (
          <div>
            <div style={{ fontWeight: 600 }}>{info.getValue()}</div>
            {info.row.original.contact_email && (
              <div className="text-xs text-muted">{info.row.original.contact_email}</div>
            )}
          </div>
        ),
      }),
      col.accessor("preferred_currency", {
        header: "Currency",
        cell: (info) => <span className="mono">{info.getValue()}</span>,
      }),
      col.accessor("payment_terms", {
        header: "Payment & Delivery",
        cell: (info) => (
          <div className="text-xs">
            <div>{info.getValue()}</div>
            <div className="text-muted">{info.row.original.delivery_terms}</div>
          </div>
        ),
      }),
      col.display({
        id: "aliases",
        header: "",
        cell: (info) => (
          <div style={{ textAlign: "right" }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setSelectedCustomer(info.row.original)}
            >
              <Tag size={13} aria-hidden="true" />
              Aliases &amp; Terms
            </button>
          </div>
        ),
      }),
    ],
    []
  );

  const table = useReactTable({
    data: filtered,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  const handleCreateCustomer = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSaving(true);
    try {
      await api.createCustomer({
        ...custForm,
        price_book_id: custForm.price_book_id || null,
      });
      await queryClient.invalidateQueries({ queryKey: ["customers"] });
      setCustomerModalOpen(false);
    } catch (err) {
      setError(err instanceof QuoteAIApiError ? err.message : "Could not save customer.");
    } finally {
      setSaving(false);
    }
  };

  const handleAddAlias = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCustomer || !aliasText.trim() || !aliasProductId) return;
    await api.createCustomerAlias(selectedCustomer._id, {
      alias_text: aliasText.trim(),
      product_id: aliasProductId,
      approved: true,
    });
    setAliasText("");
    await queryClient.invalidateQueries({ queryKey: ["customer-aliases", selectedCustomer._id] });
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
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
          <h1 className="page-title">Customers &amp; Price Books</h1>
          <p className="text-sm text-muted" style={{ margin: "4px 0 0" }}>
            Buyer agreements, default commercial terms, and approved SKU phrase aliases.
          </p>
        </div>
        {canEdit && (
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              setError(null);
              setCustomerModalOpen(true);
            }}
          >
            <Plus size={15} aria-hidden="true" /> Add Customer
          </button>
        )}
      </div>

      <div className="tabs-bar" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "customers"}
          className={`tab-btn ${tab === "customers" ? "active" : ""}`}
          onClick={() => setTab("customers")}
        >
          Customers ({customers.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "pricebooks"}
          className={`tab-btn ${tab === "pricebooks" ? "active" : ""}`}
          onClick={() => setTab("pricebooks")}
        >
          <BookOpen size={14} aria-hidden="true" />
          Price Books ({priceBooks.length})
        </button>
      </div>

      {tab === "customers" ? (
        <>
          <div style={{ position: "relative", maxWidth: 340 }}>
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
              placeholder="Search buyer code, name, or email"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ paddingLeft: 30 }}
            />
          </div>

          {isLoading ? (
            <div className="skeleton" style={{ height: 180 }} />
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
                    <tr key={row.id}>
                      {row.getVisibleCells().map((cell) => (
                        <td key={cell.id}>
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </td>
                      ))}
                    </tr>
                  ))}
                  {filtered.length === 0 && (
                    <tr>
                      <td colSpan={5} className="text-muted" style={{ textAlign: "center", padding: 24 }}>
                        No customers added yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14 }}>
          {priceBooks.map((pb) => (
            <div key={pb._id} className="card card-padded">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                <span style={{ fontWeight: 700 }}>{pb.name}</span>
                <span className="badge badge-primary mono">{pb.currency}</span>
              </div>
              <div className="text-xs text-muted" style={{ marginBottom: 10 }}>
                Kind: {pb.kind.replace(/_/g, " ")} · {pb.rules.length} pricing rules
                {pb.reference_code ? ` · Ref: ${pb.reference_code}` : ""}
              </div>
              {pb.rules.slice(0, 4).map((r, i) => (
                <div
                  key={i}
                  className="text-xs mono"
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    padding: "4px 0",
                    borderTop: "1px solid var(--color-border)",
                  }}
                >
                  <span>
                    {r.sku} (min {r.min_qty})
                  </span>
                  <span style={{ fontWeight: 700 }}>{formatCurrency(r.unit_price, pb.currency)}</span>
                </div>
              ))}
            </div>
          ))}
          {priceBooks.length === 0 && (
            <div className="card card-padded text-muted text-sm">
              No custom price books configured yet. Standard catalogue prices are active.
            </div>
          )}
        </div>
      )}

      {/* Add Customer Modal */}
      <Modal
        open={customerModalOpen}
        onClose={() => setCustomerModalOpen(false)}
        title="Add Buyer Account"
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setCustomerModalOpen(false)}
            >
              Cancel
            </button>
            <button type="submit" form="create-customer-form" className="btn btn-primary" disabled={saving}>
              {saving ? "Saving..." : "Create Customer"}
            </button>
          </>
        }
      >
        {error && (
          <div className="alert alert-conflict" style={{ marginBottom: 12 }}>
            {error}
          </div>
        )}
        <form
          id="create-customer-form"
          onSubmit={handleCreateCustomer}
          style={{ display: "flex", flexDirection: "column", gap: 12 }}
        >
          <div style={{ display: "grid", gridTemplateColumns: "1fr 2fr", gap: 10 }}>
            <label className="field">
              <span className="field-label text-xs">Customer Code *</span>
              <input
                type="text"
                required
                className="input input-sm mono"
                placeholder="CUST-001"
                value={custForm.customer_code}
                onChange={(e) => setCustForm((f) => ({ ...f, customer_code: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Company Name *</span>
              <input
                type="text"
                required
                className="input input-sm"
                placeholder="Bharat Valves & Controls Ltd"
                value={custForm.name}
                onChange={(e) => setCustForm((f) => ({ ...f, name: e.target.value }))}
              />
            </label>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <label className="field">
              <span className="field-label text-xs">Contact Email</span>
              <input
                type="email"
                className="input input-sm"
                value={custForm.contact_email}
                onChange={(e) => setCustForm((f) => ({ ...f, contact_email: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Preferred Currency</span>
              <select
                className="select select-sm"
                value={custForm.preferred_currency}
                onChange={(e) =>
                  setCustForm((f) => ({ ...f, preferred_currency: e.target.value }))
                }
              >
                <option value="INR">INR (₹)</option>
                <option value="USD">USD ($)</option>
                <option value="EUR">EUR (€)</option>
                <option value="GBP">GBP (£)</option>
                <option value="AED">AED</option>
              </select>
            </label>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <label className="field">
              <span className="field-label text-xs">Payment Terms</span>
              <input
                type="text"
                className="input input-sm"
                value={custForm.payment_terms}
                onChange={(e) => setCustForm((f) => ({ ...f, payment_terms: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Delivery Terms</span>
              <input
                type="text"
                className="input input-sm"
                value={custForm.delivery_terms}
                onChange={(e) => setCustForm((f) => ({ ...f, delivery_terms: e.target.value }))}
              />
            </label>
          </div>
          <label className="field">
            <span className="field-label text-xs">Price Book</span>
            <select
              className="select select-sm"
              value={custForm.price_book_id}
              onChange={(e) => setCustForm((f) => ({ ...f, price_book_id: e.target.value }))}
            >
              <option value="">Workspace Standard Pricing</option>
              {priceBooks.map((pb) => (
                <option key={pb._id} value={pb._id}>
                  {pb.name} ({pb.currency})
                </option>
              ))}
            </select>
          </label>
        </form>
      </Modal>

      {/* Customer Aliases Drawer Modal */}
      <Modal
        open={Boolean(selectedCustomer)}
        onClose={() => setSelectedCustomer(null)}
        title={selectedCustomer?.name ?? "Customer Aliases"}
        subtitle={`Customer Code: ${selectedCustomer?.customer_code ?? ""} · Approved buyer phrase mappings`}
        size="lg"
        footer={
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setSelectedCustomer(null)}
          >
            Done
          </button>
        }
      >
        {selectedCustomer && (
          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Buyer Phrase / Internal Code</th>
                    <th>Mapped SKU</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {aliases.map((al) => (
                    <tr key={al._id}>
                      <td>{al.alias_text}</td>
                      <td className="mono" style={{ fontWeight: 700 }}>
                        {al.sku}
                      </td>
                      <td>
                        <span className="badge badge-confirmed">
                          {al.approved ? "Approved" : "Pending"}
                        </span>
                      </td>
                    </tr>
                  ))}
                  {aliases.length === 0 && (
                    <tr>
                      <td colSpan={3} className="text-muted" style={{ textAlign: "center" }}>
                        No approved SKU aliases recorded for this customer yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            {canEdit && (
              <form
                onSubmit={handleAddAlias}
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr 1fr auto",
                  gap: 8,
                  alignItems: "end",
                }}
              >
                <label className="field">
                  <span className="field-label text-xs">Buyer Phrase / Code</span>
                  <input
                    type="text"
                    required
                    className="input input-sm"
                    placeholder="e.g. BV-BOLT-840-A4"
                    value={aliasText}
                    onChange={(e) => setAliasText(e.target.value)}
                  />
                </label>
                <label className="field">
                  <span className="field-label text-xs">Catalogue SKU</span>
                  <select
                    required
                    className="select select-sm"
                    value={aliasProductId}
                    onChange={(e) => setAliasProductId(e.target.value)}
                  >
                    <option value="">Select SKU...</option>
                    {products.map((p) => (
                      <option key={p._id} value={p._id}>
                        {p.sku} — {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <button type="submit" className="btn btn-primary btn-sm">
                  Add Alias
                </button>
              </form>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
};
