import { QueryClient, useQuery } from "@tanstack/react-query";
import { api, QuoteAIApiError, setActiveWorkspaceId } from "./api";
import type { AuthMeResponse, Role } from "../types/api";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (failureCount, error) => {
        if (error instanceof QuoteAIApiError && [401, 403, 404].includes(error.status)) {
          return false;
        }
        return failureCount < 1;
      },
      staleTime: 15_000,
      refetchOnWindowFocus: false,
    },
  },
});

export function useMe(enabled = true) {
  return useQuery<AuthMeResponse, QuoteAIApiError>({
    queryKey: ["me"],
    queryFn: async () => {
      const data = await api.me();
      if (data.workspace?._id) {
        setActiveWorkspaceId(data.workspace._id);
      }
      return data;
    },
    enabled,
    staleTime: 30_000,
  });
}

export function useRfqs(status = "all", enabled = true) {
  return useQuery({
    queryKey: ["rfqs", status],
    queryFn: () => api.listRfqs(status),
    enabled,
  });
}

export function useRfqDetail(rfqId: string | undefined) {
  return useQuery({
    queryKey: ["rfq", rfqId],
    queryFn: () => api.getRfq(rfqId!),
    enabled: Boolean(rfqId),
  });
}

export function useQuotes(status = "all", enabled = true) {
  return useQuery({
    queryKey: ["quotes", status],
    queryFn: () => api.listQuotes(status),
    enabled,
  });
}

export function useQuoteDetail(quoteId: string | undefined) {
  return useQuery({
    queryKey: ["quote", quoteId],
    queryFn: () => api.getQuote(quoteId!),
    enabled: Boolean(quoteId),
  });
}

export function useProducts(
  params: { q?: string; family?: string; active_only?: boolean } = {},
  enabled = true
) {
  return useQuery({
    queryKey: ["products", params],
    queryFn: () => api.listProducts(params),
    enabled,
  });
}

export function useCustomers(enabled = true) {
  return useQuery({
    queryKey: ["customers"],
    queryFn: () => api.listCustomers(),
    enabled,
  });
}

export function usePriceBooks(enabled = true) {
  return useQuery({
    queryKey: ["price-books"],
    queryFn: () => api.listPriceBooks(),
    enabled,
  });
}

export function useImportBatches(enabled = true) {
  return useQuery({
    queryKey: ["import-batches"],
    queryFn: () => api.listImportBatches(),
    enabled,
  });
}

export function useIntegrations(enabled = true) {
  return useQuery({
    queryKey: ["integrations"],
    queryFn: () => api.listIntegrations(),
    enabled,
  });
}

export function useAuditEvents(
  params: { record_type?: string; action?: string; limit?: number } = {},
  enabled = true
) {
  return useQuery({
    queryKey: ["audit", params],
    queryFn: () => api.listAudit(params),
    enabled,
  });
}

export function hasAnyRole(roles: Role[] | undefined, ...allowed: Role[]): boolean {
  if (!roles || roles.length === 0) return false;
  return allowed.some((r) => roles.includes(r));
}

export function canManageWorkspaceSettings(roles?: Role[]): boolean {
  return hasAnyRole(roles, "owner");
}

export function canEditCatalog(roles?: Role[]): boolean {
  return hasAnyRole(roles, "owner", "catalog_manager");
}

export function canEditRfqAndQuote(roles?: Role[]): boolean {
  return hasAnyRole(roles, "owner", "sales_rep");
}

export function canApproveQuotes(roles?: Role[]): boolean {
  return hasAnyRole(roles, "owner", "approver");
}

export function canIssueQuotes(roles?: Role[]): boolean {
  return hasAnyRole(roles, "owner", "sales_rep", "approver");
}
