import React, { useEffect, useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { Edit3, History, Plus, RotateCcw, Search, Upload } from "lucide-react";
import { api, QuoteAIApiError } from "../lib/api";
import { formatCurrency, formatDateTime, formatHoursAgo } from "../lib/format";
import {
  canEditCatalog,
  queryClient,
  useImportBatches,
  useMe,
  useProducts,
} from "../lib/hooks";
import { useRouter } from "../lib/router";
import type { Product, ProductFamily } from "../types/api";
import { ImportWizardModal } from "../components/ImportWizardModal";
import { Modal } from "../components/Modal";

const col = createColumnHelper<Product>();

export const CatalogPage: React.FC = () => {
  const { searchParams } = useRouter();
  const { data: me } = useMe(true);
  const canEdit = canEditCatalog(me?.roles);
  const canViewCosts = Boolean(me?.can_view_costs);

  const [tab, setTab] = useState<"products" | "history">("products");
  const [search, setSearch] = useState(searchParams.get("q") ?? "");
  const [family, setFamily] = useState<string>("all");
  const [activeOnly, setActiveOnly] = useState(true);
  const [importOpen, setImportOpen] = useState(false);

  // Add / Edit Product modal
  const [productModalOpen, setProductModalOpen] = useState(false);
  const [editingProduct, setEditingProduct] = useState<Product | null>(null);
  const [prodForm, setProdForm] = useState({
    sku: "",
    mpn: "",
    name: "",
    family: "fastener" as ProductFamily,
    standard: "",
    material: "",
    grade: "",
    selling_unit: "pcs",
    moq: "1",
    pack_multiple: "1",
    standard_price: "0.00",
    cost: "",
    currency: me?.workspace?.default_currency ?? "INR",
    active: true,
  });
  const [modalError, setModalError] = useState<string | null>(null);
  const [savingProd, setSavingProd] = useState(false);

  useEffect(() => {
    const q = searchParams.get("q");
    if (q !== null) setSearch(q);
  }, [searchParams]);

  const { data: products = [], isLoading } = useProducts({
    q: search || undefined,
    family,
    active_only: activeOnly,
  });
  const { data: batches = [] } = useImportBatches(tab === "history");

  const openCreateModal = () => {
    setEditingProduct(null);
    setProdForm({
      sku: "",
      mpn: "",
      name: "",
      family: "fastener",
      standard: "",
      material: "",
      grade: "",
      selling_unit: "pcs",
      moq: "1",
      pack_multiple: "1",
      standard_price: "0.00",
      cost: "",
      currency: me?.workspace?.default_currency ?? "INR",
      active: true,
    });
    setModalError(null);
    setProductModalOpen(true);
  };

  const openEditModal = (p: Product) => {
    setEditingProduct(p);
    setProdForm({
      sku: p.sku,
      mpn: p.mpn ?? "",
      name: p.name,
      family: p.family,
      standard: p.standard ?? "",
      material: p.material ?? "",
      grade: p.grade ?? "",
      selling_unit: p.selling_unit,
      moq: p.moq,
      pack_multiple: p.pack_multiple,
      standard_price: p.standard_price ?? "0.00",
      cost: p.cost ?? "",
      currency: p.currency,
      active: p.active,
    });
    setModalError(null);
    setProductModalOpen(true);
  };

  const handleSaveProduct = async (e: React.FormEvent) => {
    e.preventDefault();
    setModalError(null);
    setSavingProd(true);
    try {
      const payload: Partial<Product> = {
        sku: prodForm.sku.trim(),
        mpn: prodForm.mpn.trim() || null,
        name: prodForm.name.trim(),
        family: prodForm.family,
        standard: prodForm.standard.trim() || null,
        material: prodForm.material.trim() || null,
        grade: prodForm.grade.trim() || null,
        selling_unit: prodForm.selling_unit.trim() || "pcs",
        moq: prodForm.moq.trim() || "1",
        pack_multiple: prodForm.pack_multiple.trim() || "1",
        standard_price: prodForm.standard_price.trim() || "0.00",
        cost: canViewCosts && prodForm.cost.trim() ? prodForm.cost.trim() : undefined,
        currency: prodForm.currency,
        active: prodForm.active,
      };
      if (editingProduct) {
        await api.updateProduct(editingProduct._id, payload);
      } else {
        await api.createProduct(payload);
      }
      await queryClient.invalidateQueries({ queryKey: ["products"] });
      setProductModalOpen(false);
    } catch (err) {
      setModalError(err instanceof QuoteAIApiError ? err.message : "Failed to save product.");
    } finally {
      setSavingProd(false);
    }
  };

  const columns = useMemo(
    () => [
      col.accessor("sku", {
        header: "SKU",
        cell: (info) => (
          <div>
            <span className="mono" style={{ fontWeight: 700 }}>
              {info.getValue()}
            </span>
            {info.row.original.mpn && (
              <div className="text-xs mono text-muted">{info.row.original.mpn}</div>
            )}
          </div>
        ),
      }),
      col.accessor("name", {
        header: "Product",
        cell: (info) => (
          <div>
            <div style={{ fontWeight: 600 }}>{info.getValue()}</div>
            <div className="text-xs text-muted">
              {[info.row.original.family, info.row.original.standard, info.row.original.grade]
                .filter(Boolean)
                .join(" · ")}
            </div>
          </div>
        ),
      }),
      col.accessor("selling_unit", {
        header: "Unit / Pack",
        cell: (info) => (
          <div className="mono text-xs">
            <div>{info.getValue()}</div>
            <div className="text-muted">
              MOQ {info.row.original.moq} · Pack {info.row.original.pack_multiple}
            </div>
          </div>
        ),
      }),
      col.accessor("standard_price", {
        header: () => <div className="num">Std Price</div>,
        cell: (info) => (
          <div className="num mono" style={{ fontWeight: 600 }}>
            {formatCurrency(info.getValue(), info.row.original.currency)}
          </div>
        ),
      }),
      ...(canViewCosts
        ? [
            col.accessor("cost", {
              header: () => <div className="num">Unit Cost</div>,
              cell: (info) => (
                <div className="num mono text-muted">
                  {formatCurrency(info.getValue(), info.row.original.currency)}
                </div>
              ),
            }),
          ]
        : []),
      col.accessor("available_to_promise", {
        header: () => <div className="num">ATP Stock</div>,
        cell: (info) => (
          <div className="num">
            <div className="mono" style={{ fontWeight: 600 }}>
              {info.getValue() ?? "—"}
            </div>
            {info.row.original.stock_captured_at && (
              <div className="text-xs text-muted">
                {formatHoursAgo(info.row.original.stock_captured_at)}
              </div>
            )}
          </div>
        ),
      }),
      ...(canEdit
        ? [
            col.display({
              id: "actions",
              header: "",
              cell: (info) => (
                <div style={{ textAlign: "right" }}>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => openEditModal(info.row.original)}
                  >
                    <Edit3 size={13} aria-hidden="true" /> Edit
                  </button>
                </div>
              ),
            }),
          ]
        : []),
    ],
    [canEdit, canViewCosts]
  );

  const table = useReactTable({
    data: products,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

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
          <h1 className="page-title">Product Catalogue</h1>
          <p className="text-sm text-muted" style={{ margin: "4px 0 0" }}>
            Canonical SKUs, exact unit conversions, MOQ/pack multiples, and stock availability.
          </p>
        </div>
        {canEdit && (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setImportOpen(true)}
            >
              <Upload size={15} aria-hidden="true" />
              Import CSV / XLSX
            </button>
            <button type="button" className="btn btn-primary" onClick={openCreateModal}>
              <Plus size={15} aria-hidden="true" />
              Add SKU
            </button>
          </div>
        )}
      </div>

      <div className="tabs-bar" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "products"}
          className={`tab-btn ${tab === "products" ? "active" : ""}`}
          onClick={() => setTab("products")}
        >
          SKUs ({products.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "history"}
          className={`tab-btn ${tab === "history" ? "active" : ""}`}
          onClick={() => setTab("history")}
        >
          <History size={14} aria-hidden="true" />
          Import History &amp; Rollback
        </button>
      </div>

      {tab === "products" ? (
        <>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
            <div style={{ position: "relative", flex: 1, minWidth: 220, maxWidth: 360 }}>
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
                placeholder="Search SKU, MPN, description, grade..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                style={{ paddingLeft: 30 }}
              />
            </div>

            <select
              aria-label="Filter by product family"
              className="select select-sm"
              style={{ width: "auto" }}
              value={family}
              onChange={(e) => setFamily(e.target.value)}
            >
              <option value="all">All families</option>
              <option value="fastener">Fasteners</option>
              <option value="bearing">Bearings</option>
              <option value="fitting">Fittings</option>
              <option value="hardware">Hardware</option>
            </select>

            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13 }}>
              <input
                type="checkbox"
                checked={activeOnly}
                onChange={(e) => setActiveOnly(e.target.checked)}
              />
              <span>Active SKUs only</span>
            </label>
          </div>

          {isLoading ? (
            <div className="card card-padded" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {[1, 2, 3, 4].map((n) => (
                <div key={n} className="skeleton" style={{ height: 42 }} />
              ))}
            </div>
          ) : products.length === 0 ? (
            <div className="card card-padded" style={{ textAlign: "center", padding: "36px 20px" }}>
              <div style={{ fontWeight: 700, marginBottom: 6 }}>No catalogue items found</div>
              <p className="text-sm text-muted" style={{ margin: "0 0 14px" }}>
                Import a CSV/XLSX product list or add your first industrial SKU.
              </p>
              {canEdit && (
                <button type="button" className="btn btn-primary" onClick={() => setImportOpen(true)}>
                  Import CSV / XLSX
                </button>
              )}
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
                    <tr key={row.id}>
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
        </>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Version</th>
                <th>File</th>
                <th>Status</th>
                <th>Summary</th>
                <th>Imported At</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {batches.map((b) => (
                <tr key={b._id}>
                  <td className="mono" style={{ fontWeight: 700 }}>
                    v{b.version_num}
                  </td>
                  <td>{b.filename}</td>
                  <td>
                    <span
                      className={`badge ${
                        b.status === "committed"
                          ? "badge-confirmed"
                          : b.status === "rolled_back"
                            ? "badge-pending"
                            : "badge-neutral"
                      }`}
                    >
                      {b.status.replace(/_/g, " ")}
                    </span>
                  </td>
                  <td className="mono text-xs">
                    +{b.diff_summary.created ?? b.diff_summary.to_create ?? 0} / ~
                    {b.diff_summary.updated ?? b.diff_summary.to_update ?? 0}
                  </td>
                  <td className="mono text-xs text-muted">
                    {formatDateTime(b.created_at, me?.workspace?.timezone)}
                  </td>
                  <td style={{ textAlign: "right" }}>
                    {canEdit && b.status === "committed" && (
                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        onClick={async () => {
                          if (
                            !window.confirm(
                              `Roll back catalogue import v${b.version_num} (${b.filename})?`
                            )
                          ) {
                            return;
                          }
                          await api.rollbackImportBatch(b._id);
                          await queryClient.invalidateQueries({ queryKey: ["import-batches"] });
                          await queryClient.invalidateQueries({ queryKey: ["products"] });
                        }}
                      >
                        <RotateCcw size={13} aria-hidden="true" />
                        Rollback
                      </button>
                    )}
                  </td>
                </tr>
              ))}
              {batches.length === 0 && (
                <tr>
                  <td colSpan={6} className="text-muted" style={{ textAlign: "center", padding: 24 }}>
                    No catalogue import batches recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      <ImportWizardModal open={importOpen} onClose={() => setImportOpen(false)} />

      {/* Add / Edit Product Modal */}
      <Modal
        open={productModalOpen}
        onClose={() => setProductModalOpen(false)}
        title={editingProduct ? `Edit SKU ${editingProduct.sku}` : "Add Catalogue SKU"}
        footer={
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setProductModalOpen(false)}
            >
              Cancel
            </button>
            <button type="submit" form="product-form" className="btn btn-primary" disabled={savingProd}>
              {savingProd ? "Saving..." : "Save SKU"}
            </button>
          </>
        }
      >
        {modalError && (
          <div className="alert alert-conflict" style={{ marginBottom: 12 }}>
            {modalError}
          </div>
        )}
        <form
          id="product-form"
          onSubmit={handleSaveProduct}
          style={{ display: "flex", flexDirection: "column", gap: 12 }}
        >
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <label className="field">
              <span className="field-label text-xs">SKU (Exact String) *</span>
              <input
                type="text"
                required
                disabled={Boolean(editingProduct)}
                className="input input-sm mono"
                value={prodForm.sku}
                onChange={(e) => setProdForm((f) => ({ ...f, sku: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">MPN</span>
              <input
                type="text"
                className="input input-sm mono"
                value={prodForm.mpn}
                onChange={(e) => setProdForm((f) => ({ ...f, mpn: e.target.value }))}
              />
            </label>
          </div>
          <label className="field">
            <span className="field-label text-xs">Product Name *</span>
            <input
              type="text"
              required
              className="input input-sm"
              value={prodForm.name}
              onChange={(e) => setProdForm((f) => ({ ...f, name: e.target.value }))}
            />
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 10 }}>
            <label className="field">
              <span className="field-label text-xs">Family</span>
              <select
                className="select select-sm"
                value={prodForm.family}
                onChange={(e) =>
                  setProdForm((f) => ({ ...f, family: e.target.value as ProductFamily }))
                }
              >
                <option value="fastener">Fastener</option>
                <option value="bearing">Bearing</option>
                <option value="fitting">Fitting</option>
                <option value="hardware">Hardware</option>
              </select>
            </label>
            <label className="field">
              <span className="field-label text-xs">Grade</span>
              <input
                type="text"
                className="input input-sm mono"
                value={prodForm.grade}
                onChange={(e) => setProdForm((f) => ({ ...f, grade: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Standard</span>
              <input
                type="text"
                className="input input-sm mono"
                value={prodForm.standard}
                onChange={(e) => setProdForm((f) => ({ ...f, standard: e.target.value }))}
              />
            </label>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 10 }}>
            <label className="field">
              <span className="field-label text-xs">Selling Unit</span>
              <input
                type="text"
                className="input input-sm"
                value={prodForm.selling_unit}
                onChange={(e) => setProdForm((f) => ({ ...f, selling_unit: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">MOQ</span>
              <input
                type="text"
                className="input input-sm mono"
                value={prodForm.moq}
                onChange={(e) => setProdForm((f) => ({ ...f, moq: e.target.value }))}
              />
            </label>
            <label className="field">
              <span className="field-label text-xs">Pack Multiple</span>
              <input
                type="text"
                className="input input-sm mono"
                value={prodForm.pack_multiple}
                onChange={(e) => setProdForm((f) => ({ ...f, pack_multiple: e.target.value }))}
              />
            </label>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <label className="field">
              <span className="field-label text-xs">Standard Unit Price</span>
              <input
                type="text"
                className="input input-sm mono"
                value={prodForm.standard_price}
                onChange={(e) => setProdForm((f) => ({ ...f, standard_price: e.target.value }))}
              />
            </label>
            {canViewCosts && (
              <label className="field">
                <span className="field-label text-xs">Unit Cost (RBAC Restricted)</span>
                <input
                  type="text"
                  className="input input-sm mono"
                  value={prodForm.cost}
                  onChange={(e) => setProdForm((f) => ({ ...f, cost: e.target.value }))}
                />
              </label>
            )}
          </div>
        </form>
      </Modal>
    </div>
  );
};
