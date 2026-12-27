import type {
  AuditEvent,
  AuthActionResponse,
  AuthMeResponse,
  CatalogBatch,
  CatalogImportPreview,
  ClarificationRecord,
  Customer,
  CustomerAlias,
  DevOutboxItem,
  IntegrationStatus,
  JobRecord,
  PriceBook,
  Product,
  QuoteRecord,
  Rfq,
  RfqDetailResponse,
  RfqLine,
  Role,
  SampleBootstrapResponse,
  StockSnapshot,
  Workspace,
  WorkspaceInvitation,
  WorkspaceMember,
} from "../types/api";

const API_BASE = "/api/v1";

export class QuoteAIApiError extends Error {
  status: number;
  code: string;
  requestId: string;
  details: Record<string, unknown>;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    requestId?: string;
    details?: Record<string, unknown>;
  }) {
    super(params.message);
    this.name = "QuoteAIApiError";
    this.status = params.status;
    this.code = params.code;
    this.requestId = params.requestId ?? "req_unknown";
    this.details = params.details ?? {};
  }
}

let activeWorkspaceId: string | null = null;
let inFlightRefresh: Promise<boolean> | null = null;
const sessionExpiredListeners = new Set<() => void>();

export function setActiveWorkspaceId(orgId: string | null): void {
  activeWorkspaceId = orgId;
}

export function getActiveWorkspaceId(): string | null {
  return activeWorkspaceId;
}

export function onSessionExpired(listener: () => void): () => void {
  sessionExpiredListeners.add(listener);
  return () => {
    sessionExpiredListeners.delete(listener);
  };
}

function notifySessionExpired(): void {
  sessionExpiredListeners.forEach((fn) => fn());
}

export function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const cookies = document.cookie ? document.cookie.split(";") : [];
  for (const raw of cookies) {
    const idx = raw.indexOf("=");
    if (idx === -1) continue;
    const key = raw.slice(0, idx).trim();
    if (key === name) {
      return decodeURIComponent(raw.slice(idx + 1).trim());
    }
  }
  return null;
}

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

async function parseErrorResponse(res: Response): Promise<QuoteAIApiError> {
  let payload: unknown = null;
  try {
    const text = await res.text();
    if (text) payload = JSON.parse(text);
  } catch {
    // Non-JSON response
  }

  if (payload && typeof payload === "object" && "error" in payload) {
    const errObj = (payload as { error: Record<string, unknown> }).error;
    return new QuoteAIApiError({
      status: res.status,
      code: String(errObj.code ?? `HTTP_${res.status}`),
      message: String(errObj.message ?? res.statusText ?? "Request failed"),
      requestId: String(errObj.request_id ?? "req_unknown"),
      details:
        errObj.details && typeof errObj.details === "object"
          ? (errObj.details as Record<string, unknown>)
          : {},
    });
  }

  return new QuoteAIApiError({
    status: res.status,
    code: `HTTP_${res.status}`,
    message: res.statusText || `Request failed with status ${res.status}`,
  });
}

async function attemptTokenRefresh(): Promise<boolean> {
  if (inFlightRefresh) return inFlightRefresh;
  inFlightRefresh = (async () => {
    try {
      const headers = new Headers();
      const csrf = readCookie("quoteai_csrf");
      if (csrf) headers.set("X-CSRF-Token", csrf);
      const res = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
        headers,
      });
      return res.ok;
    } catch {
      return false;
    } finally {
      inFlightRefresh = null;
    }
  })();
  return inFlightRefresh;
}

const NO_REFRESH_PATHS = new Set([
  "/auth/login",
  "/auth/register",
  "/auth/refresh",
  "/auth/verify-email",
  "/auth/forgot-password",
  "/auth/reset-password",
  "/sample/bootstrap",
]);

export async function apiRequest<T>(
  path: string,
  options: RequestInit & { skipAuthRedirect?: boolean } = {}
): Promise<T> {
  const method = (options.method ?? "GET").toUpperCase();
  const makeRequest = async (): Promise<Response> => {
    const headers = new Headers(options.headers);
    if (!SAFE_METHODS.has(method)) {
      const csrf = readCookie("quoteai_csrf");
      if (csrf) {
        headers.set("X-CSRF-Token", csrf);
      }
    }
    if (activeWorkspaceId && !headers.has("X-Workspace-Id")) {
      headers.set("X-Workspace-Id", activeWorkspaceId);
    }
    const isFormData =
      typeof FormData !== "undefined" && options.body instanceof FormData;
    if (!isFormData && options.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    return fetch(`${API_BASE}${path}`, {
      ...options,
      method,
      headers,
      credentials: "include",
    });
  };

  let res = await makeRequest();
  if (res.status === 401 && !NO_REFRESH_PATHS.has(path)) {
    const refreshed = await attemptTokenRefresh();
    if (refreshed) {
      res = await makeRequest();
    } else if (!options.skipAuthRedirect && path !== "/me") {
      notifySessionExpired();
    }
  }

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  const contentType = res.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    return (await res.json()) as T;
  }
  return (await res.text()) as unknown as T;
}

export async function apiFetchBlob(path: string): Promise<{ blob: Blob; filename: string | null }> {
  const makeRequest = () => {
    const headers = new Headers();
    if (activeWorkspaceId) headers.set("X-Workspace-Id", activeWorkspaceId);
    return fetch(`${API_BASE}${path}`, {
      method: "GET",
      headers,
      credentials: "include",
    });
  };

  let res = await makeRequest();
  if (res.status === 401) {
    const refreshed = await attemptTokenRefresh();
    if (refreshed) res = await makeRequest();
    else notifySessionExpired();
  }

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }

  const disp = res.headers.get("content-disposition") ?? "";
  const match = disp.match(/filename="?([^"]+)"?/i);
  const blob = await res.blob();
  return { blob, filename: match?.[1] ?? null };
}

export function triggerBlobDownload(blob: Blob, fallbackName: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/** Normalize list endpoints that return either `T[]` or `{ items: T[] }` or `{ <key>: T[] }` */
function unwrapList<T>(res: T[] | { items?: T[] } | Record<string, unknown>, key?: string): T[] {
  if (Array.isArray(res)) return res;
  if (key && Array.isArray((res as Record<string, unknown>)[key])) {
    return (res as Record<string, unknown>)[key] as T[];
  }
  if (Array.isArray((res as { items?: T[] }).items)) {
    return (res as { items: T[] }).items;
  }
  return [];
}

/** Normalize single-resource endpoints that return either `T` or `{ <key>: T }` */
function unwrapOne<T>(res: T | Record<string, unknown>, key: string): T {
  if (res && typeof res === "object" && key in res) {
    return (res as Record<string, unknown>)[key] as T;
  }
  return res as T;
}

function normalizeCatalogPreview(raw: Record<string, unknown>): CatalogImportPreview {
  const ds = (raw.diff_summary ?? {}) as Record<string, unknown>;
  const toCreate = Number(ds.to_create ?? ds.creates ?? 0);
  const toUpdate = Number(ds.to_update ?? ds.updates ?? 0);
  const unchanged = Number(ds.unchanged ?? 0);
  const errorsArr = Array.isArray(raw.errors) ? raw.errors : [];
  const dupArr = Array.isArray(raw.duplicates)
    ? raw.duplicates
        .map((d) =>
          typeof d === "string" ? d : String((d as Record<string, unknown>).sku ?? "")
        )
        .filter(Boolean)
    : Array.isArray(ds.duplicate_skus)
      ? (ds.duplicate_skus as string[])
      : [];
  return {
    batch_id: String(raw.batch_id ?? ""),
    filename: String(raw.filename ?? "import"),
    sheets: (raw.sheets ?? raw.available_sheets ?? []) as string[],
    selected_sheet: (raw.selected_sheet as string | null | undefined) ?? null,
    detected_columns: (raw.detected_columns ?? []) as string[],
    column_mapping: (raw.column_mapping ?? raw.applied_column_mapping ?? {}) as Record<
      string,
      string
    >,
    diff_summary: {
      to_create: toCreate,
      to_update: toUpdate,
      unchanged,
      errors_count: Number(ds.errors_count ?? ds.error_count ?? errorsArr.length),
      duplicate_skus: dupArr,
    },
    sample_rows: (raw.sample_rows ?? raw.diff_items ?? []) as Array<Record<string, unknown>>,
    errors: errorsArr.map((e) => {
      const obj = e as Record<string, unknown>;
      return {
        row: Number(obj.row ?? obj.row_no ?? 0),
        field: obj.field ? String(obj.field) : undefined,
        message: String(obj.message ?? "Invalid row"),
      };
    }),
  };
}

function normalizeBatch(raw: Record<string, unknown>): CatalogBatch {
  const b = (raw.batch ? raw.batch : raw) as Record<string, unknown>;
  const ds = (b.diff_summary ?? {}) as Record<string, unknown>;
  return {
    ...(b as unknown as CatalogBatch),
    _id: String(b._id ?? b.batch_id ?? ""),
    version_num: Number(b.version_num ?? 1),
    diff_summary: {
      ...(ds as CatalogBatch["diff_summary"]),
      created: Number(b.created_products ?? ds.created ?? ds.creates ?? ds.to_create ?? 0),
      updated: Number(b.updated_products ?? ds.updated ?? ds.updates ?? ds.to_update ?? 0),
    },
  };
}

export const api = {
  // Auth
  me: () => apiRequest<AuthMeResponse>("/me", { skipAuthRedirect: true }),
  register: (data: { email: string; password: string; full_name: string }) =>
    apiRequest<AuthActionResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  verifyEmail: (token: string) =>
    apiRequest<AuthActionResponse>("/auth/verify-email", {
      method: "POST",
      body: JSON.stringify({ token }),
    }),
  resendVerification: (email: string) =>
    apiRequest<AuthActionResponse>("/auth/resend-verification", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  login: (data: { email: string; password: string }) =>
    apiRequest<AuthActionResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  logout: () =>
    apiRequest<{ ok: boolean }>("/auth/logout", {
      method: "POST",
    }),
  forgotPassword: (email: string) =>
    apiRequest<AuthActionResponse>("/auth/forgot-password", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  resetPassword: (data: { token: string; new_password: string }) =>
    apiRequest<AuthActionResponse>("/auth/reset-password", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  getDevOutbox: (email?: string) =>
    apiRequest<{ messages?: DevOutboxItem[]; items?: DevOutboxItem[] } | DevOutboxItem[]>(
      `/dev/outbox${email ? `?to_email=${encodeURIComponent(email)}` : ""}`
    ).then((r) => unwrapList<DevOutboxItem>(r, "messages")),

  // Sample 90-second walkthrough
  bootstrapSample: async () => {
    try {
      return await apiRequest<SampleBootstrapResponse>("/sample/bootstrap", {
        method: "GET",
      });
    } catch (err) {
      if (err instanceof QuoteAIApiError && err.status === 405) {
        return apiRequest<SampleBootstrapResponse>("/sample/bootstrap", {
          method: "POST",
        });
      }
      throw err;
    }
  },
  resetSample: () =>
    apiRequest<SampleBootstrapResponse>("/sample/reset", {
      method: "POST",
    }),

  // Workspaces
  listWorkspaces: () =>
    apiRequest<Workspace[] | { workspaces?: Workspace[]; items?: Workspace[] }>("/workspaces").then(
      (r) => unwrapList<Workspace>(r, "workspaces")
    ),
  createWorkspace: (data: {
    name: string;
    quote_prefix: string;
    default_currency: string;
    timezone: string;
    validity_days: number;
  }) =>
    apiRequest<Workspace | { workspace: Workspace }>("/workspaces", {
      method: "POST",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<Workspace>(r, "workspace")),
  updateCurrentWorkspace: (data: Partial<Workspace>) =>
    apiRequest<Workspace | { workspace: Workspace }>("/workspaces/current", {
      method: "PATCH",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<Workspace>(r, "workspace")),
  uploadWorkspaceLogo: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return apiRequest<{ logo_blob_key?: string; workspace?: Workspace }>(
      "/workspaces/current/logo",
      {
        method: "POST",
        body: fd,
      }
    ).then((r) => ({
      logo_blob_key: r.logo_blob_key ?? r.workspace?.logo_blob_key ?? "",
    }));
  },
  previewWorkspacePdfUrl: () => `${API_BASE}/workspaces/current/preview-pdf`,

  // Members
  listMembers: () =>
    apiRequest<{ members: WorkspaceMember[]; invitations?: WorkspaceInvitation[] } | WorkspaceMember[]>(
      "/members"
    ),
  inviteMember: (data: { email: string; roles: Role[]; can_download_exports: boolean }) =>
    apiRequest<
      WorkspaceInvitation | { invitation: WorkspaceInvitation; dev_outbox?: DevOutboxItem }
    >("/members/invite", {
      method: "POST",
      body: JSON.stringify(data),
    }).then((r) =>
      "invitation" in r ? { ...r.invitation, dev_outbox: r.dev_outbox } : (r as WorkspaceInvitation)
    ),
  acceptInvite: (token: string) =>
    apiRequest<{ ok?: boolean; workspace?: Workspace }>("/members/accept-invite", {
      method: "POST",
      body: JSON.stringify({ token }),
    }),
  updateMember: (memberId: string, data: { roles?: Role[]; can_download_exports?: boolean }) =>
    apiRequest<WorkspaceMember>(`/members/${memberId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  removeMember: (memberId: string) =>
    apiRequest<{ ok?: boolean; removed?: boolean }>(`/members/${memberId}`, {
      method: "DELETE",
    }),

  // Products & Catalog Imports
  listProducts: (params?: { q?: string; family?: string; active_only?: boolean }) => {
    const qs = new URLSearchParams();
    if (params?.q) qs.set("q", params.q);
    if (params?.family && params.family !== "all") qs.set("family", params.family);
    if (params?.active_only !== undefined) qs.set("active", String(params.active_only));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<Product[] | { products?: Product[]; items?: Product[] }>(
      `/products${suffix}`
    ).then((r) => unwrapList<Product>(r, "products"));
  },
  createProduct: (data: Partial<Product>) =>
    apiRequest<Product | { product: Product }>("/products", {
      method: "POST",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<Product>(r, "product")),
  updateProduct: (id: string, data: Partial<Product>) =>
    apiRequest<Product | { product: Product }>(`/products/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<Product>(r, "product")),
  previewCatalogImport: (formData: FormData) =>
    apiRequest<Record<string, unknown>>("/imports/preview", {
      method: "POST",
      body: formData,
    }).then(normalizeCatalogPreview),
  commitCatalogImport: (batchId: string) =>
    apiRequest<Record<string, unknown>>("/imports/commit", {
      method: "POST",
      body: JSON.stringify({ batch_id: batchId }),
    }).then(normalizeBatch),
  listImportBatches: () =>
    apiRequest<CatalogBatch[] | { batches?: CatalogBatch[]; items?: CatalogBatch[] }>(
      "/imports/batches"
    ).then((r) => unwrapList<CatalogBatch>(r, "batches").map((b) => normalizeBatch(b as unknown as Record<string, unknown>))),
  rollbackImportBatch: (batchId: string) =>
    apiRequest<Record<string, unknown>>(`/imports/batches/${batchId}/rollback`, {
      method: "POST",
    }).then(normalizeBatch),
  listStock: () =>
    apiRequest<StockSnapshot[] | { snapshots?: StockSnapshot[]; items?: StockSnapshot[] }>(
      "/stock"
    ).then((r) => unwrapList<StockSnapshot>(r, "snapshots")),
  listPriceBooks: () =>
    apiRequest<PriceBook[] | { price_books?: PriceBook[]; items?: PriceBook[] }>(
      "/price-books"
    ).then((r) => unwrapList<PriceBook>(r, "price_books")),
  createPriceBook: (data: Partial<PriceBook>) =>
    apiRequest<PriceBook | { price_book: PriceBook }>("/price-books", {
      method: "POST",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<PriceBook>(r, "price_book")),

  // Customers
  listCustomers: () =>
    apiRequest<Customer[] | { customers?: Customer[]; items?: Customer[] }>("/customers").then(
      (r) => unwrapList<Customer>(r, "customers")
    ),
  createCustomer: (data: Partial<Customer>) =>
    apiRequest<Customer | { customer: Customer }>("/customers", {
      method: "POST",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<Customer>(r, "customer")),
  updateCustomer: (id: string, data: Partial<Customer>) =>
    apiRequest<Customer | { customer: Customer }>(`/customers/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<Customer>(r, "customer")),
  listCustomerAliases: (customerId: string) =>
    apiRequest<CustomerAlias[] | { aliases?: CustomerAlias[]; items?: CustomerAlias[] }>(
      `/customers/${customerId}/aliases`
    ).then((r) => unwrapList<CustomerAlias>(r, "aliases")),
  createCustomerAlias: (
    customerId: string,
    data: { alias_text: string; product_id: string; approved?: boolean }
  ) =>
    apiRequest<CustomerAlias | { alias: CustomerAlias }>(`/customers/${customerId}/aliases`, {
      method: "POST",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<CustomerAlias>(r, "alias")),

  // RFQs & Lines
  listRfqs: (status?: string) => {
    const qs = status && status !== "all" ? `?status=${encodeURIComponent(status)}` : "";
    return apiRequest<Rfq[] | { rfqs?: Rfq[]; items?: Rfq[] }>(`/rfqs${qs}`).then((r) =>
      unwrapList<Rfq>(r, "rfqs")
    );
  },
  createRfq: (formData: FormData) =>
    apiRequest<{ rfq: Rfq; job_id?: string | null; lines?: RfqLine[] }>("/rfqs", {
      method: "POST",
      body: formData,
    }),
  getRfq: (id: string) => apiRequest<RfqDetailResponse>(`/rfqs/${id}`),
  uploadRfqDocuments: (id: string, formData: FormData) =>
    apiRequest<{ rfq?: Rfq; job_id?: string | null; lines?: RfqLine[] }>(`/rfqs/${id}/documents`, {
      method: "POST",
      body: formData,
    }),
  rematchRfq: (id: string) =>
    apiRequest<RfqDetailResponse>(`/rfqs/${id}/rematch`, {
      method: "POST",
    }),
  correctRfqLine: (
    rfqId: string,
    lineId: string,
    data: {
      description?: string | null;
      part_code?: string | null;
      qty?: string | null;
      unit?: string | null;
      material?: string | null;
      grade?: string | null;
      standard?: string | null;
      dimensions_raw?: string | null;
      head_style?: string | null;
      finish?: string | null;
      ocr_confirmed?: boolean;
      reason: string;
      lock_version?: number;
    }
  ) =>
    apiRequest<RfqLine | { line: RfqLine }>(`/rfqs/${rfqId}/lines/${lineId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<RfqLine>(r, "line")),
  splitMergeRfqLines: (
    rfqId: string,
    data: {
      action: "split" | "merge";
      line_ids: string[];
      split_texts?: string[];
      reason: string;
    }
  ) =>
    apiRequest<RfqDetailResponse>(`/rfqs/${rfqId}/lines/split-merge`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  confirmRfqLine: (
    rfqId: string,
    lineId: string,
    data: {
      product_id: string;
      confirmed_qty?: string | null;
      confirmed_unit?: string | null;
      reason?: string | null;
      propose_customer_alias?: boolean;
      lock_version?: number;
    }
  ) =>
    apiRequest<RfqLine | { line: RfqLine }>(`/rfqs/${rfqId}/lines/${lineId}/confirm`, {
      method: "POST",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<RfqLine>(r, "line")),
  bulkConfirmRfqLines: (rfqId: string, lineIds?: string[]) =>
    apiRequest<{ confirmed_count: number; lines?: RfqLine[] }>(
      `/rfqs/${rfqId}/lines/bulk-confirm`,
      {
        method: "POST",
        body: JSON.stringify({ line_ids: lineIds }),
      }
    ),
  excludeRfqLine: (
    rfqId: string,
    lineId: string,
    data: { reason: string; lock_version?: number }
  ) =>
    apiRequest<RfqLine | { line: RfqLine }>(`/rfqs/${rfqId}/lines/${lineId}/exclude`, {
      method: "POST",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<RfqLine>(r, "line")),
  draftClarification: (rfqId: string, lineIds: string[]) =>
    apiRequest<ClarificationRecord | { clarification: ClarificationRecord }>(
      `/rfqs/${rfqId}/clarifications/draft`,
      {
        method: "POST",
        body: JSON.stringify({ line_ids: lineIds }),
      }
    ).then((r) => unwrapOne<ClarificationRecord>(r, "clarification")),
  recordClarificationReply: (
    rfqId: string,
    clarificationId: string,
    data: { reply_text: string; reply_source: string; reply_actor?: string }
  ) =>
    apiRequest<{ clarification: ClarificationRecord; rfq?: Rfq; lines?: RfqLine[] }>(
      `/rfqs/${rfqId}/clarifications/${clarificationId}/reply`,
      {
        method: "POST",
        body: JSON.stringify(data),
      }
    ),

  // Jobs
  getJob: (jobId: string) =>
    apiRequest<JobRecord | { job: JobRecord }>(`/jobs/${jobId}`).then((r) =>
      unwrapOne<JobRecord>(r, "job")
    ),
  retryJob: (jobId: string) =>
    apiRequest<JobRecord | { job: JobRecord }>(`/jobs/${jobId}/retry`, { method: "POST" }).then(
      (r) => unwrapOne<JobRecord>(r, "job")
    ),
  cancelJob: (jobId: string) =>
    apiRequest<JobRecord | { job: JobRecord }>(`/jobs/${jobId}/cancel`, { method: "POST" }).then(
      (r) => unwrapOne<JobRecord>(r, "job")
    ),

  // Quotes
  listQuotes: (status?: string) => {
    const qs = status && status !== "all" ? `?status=${encodeURIComponent(status)}` : "";
    return apiRequest<QuoteRecord[] | { quotes?: QuoteRecord[]; items?: QuoteRecord[] }>(
      `/quotes${qs}`
    ).then((r) => unwrapList<QuoteRecord>(r, "quotes"));
  },
  createQuote: (data: {
    rfq_id: string;
    allow_partial: boolean;
    partial_reason?: string;
    currency?: string;
    discount_pct_default?: string;
  }) =>
    apiRequest<QuoteRecord | { quote: QuoteRecord }>("/quotes", {
      method: "POST",
      body: JSON.stringify(data),
    }).then((r) => unwrapOne<QuoteRecord>(r, "quote")),
  getQuote: (id: string) =>
    apiRequest<QuoteRecord | { quote: QuoteRecord }>(`/quotes/${id}`).then((r) =>
      unwrapOne<QuoteRecord>(r, "quote")
    ),
  updateQuoteRevision: (
    quoteId: string,
    version: number,
    data: {
      lock_version: number;
      lines?: Array<{
        rfq_line_id?: string | null;
        product_id?: string | null;
        sku: string;
        description: string;
        requested_qty: string;
        quoted_qty: string;
        selling_unit: string;
        unit_price?: string | null;
        discount_pct: string;
        qty_change_confirmed?: boolean;
      }>;
      charges?: Array<{ label: string; amount: string; taxable: boolean }>;
      customer_terms?: string[];
      valid_until?: string;
      internal_notes?: string;
      allow_partial?: boolean;
      partial_reason?: string;
    }
  ) =>
    apiRequest<QuoteRecord | { quote: QuoteRecord }>(
      `/quotes/${quoteId}/revisions/${version}`,
      {
        method: "PATCH",
        body: JSON.stringify(data),
      }
    ).then((r) => unwrapOne<QuoteRecord>(r, "quote")),
  submitQuoteRevision: (quoteId: string, version: number, lockVersion?: number) =>
    apiRequest<QuoteRecord | { quote: QuoteRecord }>(
      `/quotes/${quoteId}/revisions/${version}/submit`,
      {
        method: "POST",
        body: JSON.stringify({ lock_version: lockVersion }),
      }
    ).then((r) => unwrapOne<QuoteRecord>(r, "quote")),
  approveQuoteRevision: (
    quoteId: string,
    version: number,
    data?: { comment?: string; lock_version?: number }
  ) =>
    apiRequest<QuoteRecord | { quote: QuoteRecord }>(
      `/quotes/${quoteId}/revisions/${version}/approve`,
      {
        method: "POST",
        body: JSON.stringify(data ?? {}),
      }
    ).then((r) => unwrapOne<QuoteRecord>(r, "quote")),
  requestChangesQuoteRevision: (
    quoteId: string,
    version: number,
    data: { comment: string; lock_version?: number }
  ) =>
    apiRequest<QuoteRecord | { quote: QuoteRecord }>(
      `/quotes/${quoteId}/revisions/${version}/request-changes`,
      {
        method: "POST",
        body: JSON.stringify(data),
      }
    ).then((r) => unwrapOne<QuoteRecord>(r, "quote")),
  issueQuoteRevision: (quoteId: string, version: number, lockVersion?: number) =>
    apiRequest<QuoteRecord | { quote: QuoteRecord }>(
      `/quotes/${quoteId}/revisions/${version}/issue`,
      {
        method: "POST",
        body: JSON.stringify({ lock_version: lockVersion }),
      }
    ).then((r) => unwrapOne<QuoteRecord>(r, "quote")),
  acceptQuoteRevision: (quoteId: string, version: number) =>
    apiRequest<QuoteRecord | { quote: QuoteRecord }>(
      `/quotes/${quoteId}/revisions/${version}/accept`,
      {
        method: "POST",
        body: JSON.stringify({}),
      }
    ).then((r) => unwrapOne<QuoteRecord>(r, "quote")),
  declineQuoteRevision: (quoteId: string, version: number, reason?: string) =>
    apiRequest<QuoteRecord | { quote: QuoteRecord }>(
      `/quotes/${quoteId}/revisions/${version}/decline`,
      {
        method: "POST",
        body: JSON.stringify({ note: reason }),
      }
    ).then((r) => unwrapOne<QuoteRecord>(r, "quote")),
  createQuoteRevision: (quoteId: string) =>
    apiRequest<QuoteRecord | { quote: QuoteRecord }>(`/quotes/${quoteId}/revisions`, {
      method: "POST",
      body: JSON.stringify({}),
    }).then((r) => unwrapOne<QuoteRecord>(r, "quote")),
  quotePreviewPdfUrl: (quoteId: string, version: number, customerView = false) =>
    `${API_BASE}/quotes/${quoteId}/revisions/${version}/preview-pdf?customer_view=${
      customerView ? "true" : "false"
    }`,

  // Integrations & Audit
  listIntegrations: () =>
    apiRequest<
      IntegrationStatus[] | { integrations?: IntegrationStatus[]; items?: IntegrationStatus[] }
    >("/integrations").then((r) => unwrapList<IntegrationStatus>(r, "integrations")),
  connectErpNext: (data: { base_url: string; api_key: string; api_secret: string }) =>
    apiRequest<IntegrationStatus>("/integrations/erpnext/connect", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  testErpNext: () =>
    apiRequest<{ ok: boolean; status: string; message?: string }>("/integrations/erpnext/test", {
      method: "POST",
    }),
  syncErpNext: () =>
    apiRequest<{ ok: boolean; synced_items?: number; message?: string }>(
      "/integrations/erpnext/sync",
      { method: "POST" }
    ),
  disconnectErpNext: () =>
    apiRequest<{ ok: boolean }>("/integrations/erpnext", {
      method: "DELETE",
    }),
  listAudit: (params?: { record_type?: string; action?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.record_type) qs.set("record_type", params.record_type);
    if (params?.action) qs.set("action", params.action);
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<AuditEvent[] | { events?: AuditEvent[]; items?: AuditEvent[] }>(
      `/audit${suffix}`
    ).then((r) => unwrapList<AuditEvent>(r, "events"));
  },
};
