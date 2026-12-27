import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "../lib/router";
import { RfqWorkbenchPage } from "../pages/RfqWorkbenchPage";
import { QuoteStudioPage } from "../pages/QuoteStudioPage";
import * as apiModule from "../lib/api";
import type { AuthMeResponse, QuoteRecord, RfqDetailResponse } from "../types/api";

const MOCK_ME: AuthMeResponse = {
  user: {
    id: "u1",
    email: "owner@kestrel.in",
    full_name: "Kestrel Owner",
    email_verified: true,
  },
  workspace: {
    _id: "org1",
    name: "Kestrel Fasteners & Hardware Pvt Ltd",
    slug: "kestrel",
    quote_prefix: "KFH",
    default_currency: "INR",
    timezone: "Asia/Kolkata",
    validity_days: 30,
    fulfilment_locations: ["Pune"],
    standard_terms: ["Net 30 days"],
    approval_policy: {
      solo_self_approve_allowed: true,
      require_distinct_approver: false,
      min_margin_pct: "18.00",
      max_discount_pct: "10.00",
      max_auto_quote_total: "250000.00",
      require_approval_on_stale_stock: true,
      stock_stale_hours: 48,
    },
    tax_components: [
      { name: "CGST", rate_pct: "9.00" },
      { name: "SGST", rate_pct: "9.00" },
    ],
    is_sample: true,
  },
  workspaces: [],
  roles: ["owner"],
  can_download_exports: true,
  can_view_costs: true,
  is_sample: true,
};

const MOCK_RFQ_DETAIL: RfqDetailResponse = {
  rfq: {
    _id: "rfq1",
    org_id: "org1",
    rfq_number: "RFQ-2026-001",
    customer_id: "cust1",
    customer_name: "Vanguard Pumps Pvt Ltd",
    status: "reviewing",
    received_at: "2026-12-27T04:00:00Z",
    due_date: "2026-12-30T00:00:00Z",
    currency: "INR",
    line_count_raw: 2,
    line_count_active: 2,
    reviewed_count: 1,
    unresolved_count: 1,
    confirmed_subtotal: "840.00",
    lock_version: 1,
    created_at: "2026-12-27T04:00:00Z",
  },
  lines: [
    {
      _id: "line1",
      org_id: "org1",
      rfq_id: "rfq1",
      line_no: 1,
      raw_text: "M8 x 40 SS 316 hex bolt, 2 boxes",
      source_location: { page: 1 },
      extraction_method: "email",
      requires_ocr_confirmation: false,
      extracted: {
        description: "M8 x 40 SS 316 hex bolt",
        qty: "2",
        unit: "boxes",
        grade: "SS 316",
      },
      match_state: "confirmed",
      candidates: [
        {
          product_id: "p1",
          sku: "FST-HEX-M8-40-316",
          name: "Hex Bolt M8 x 40 SS 316",
          family: "fastener",
          rank: 1,
          score: 0.98,
          match_channel: "exact_spec_gate",
          blocked: false,
          block_reasons: [],
          missing_fields: [],
          reason_codes: ["EXACT"],
          attribute_comparisons: [
            {
              attribute: "grade",
              requested_value: "SS 316",
              candidate_value: "SS 316",
              status: "exact",
            },
          ],
          converted_pieces: "100",
          unit_conversion_note: "2 boxes = 100 pcs",
          feature_contributions: {},
        },
      ],
      missing_fields: [],
      conflicts: [],
      confirmed_product_id: "p1",
      confirmed_sku: "FST-HEX-M8-40-316",
      confirmed_qty: "100",
      confirmed_unit: "pcs",
      lock_version: 1,
    },
    {
      _id: "line2",
      org_id: "org1",
      rfq_id: "rfq1",
      line_no: 2,
      raw_text: "6205-2RS bearing, 10 pcs (scanned sheet)",
      source_location: { page: 1, bbox: [12, 44, 300, 62] },
      extraction_method: "ocr",
      ocr_confidence: "0.71",
      requires_ocr_confirmation: true,
      extracted: {
        description: "6205-2RS bearing",
        qty: "10",
        unit: "pcs",
      },
      match_state: "needs_confirmation",
      candidates: [
        {
          product_id: "p2",
          sku: "BRG-6205-2RS",
          name: "6205-2RS Deep Groove Ball Bearing",
          family: "bearing",
          rank: 1,
          score: 0.94,
          match_channel: "mpn_exact",
          blocked: false,
          block_reasons: [],
          missing_fields: [],
          reason_codes: [],
          attribute_comparisons: [
            {
              attribute: "seal",
              requested_value: "2RS",
              candidate_value: "2RS",
              status: "exact",
            },
          ],
          feature_contributions: {},
        },
      ],
      missing_fields: [],
      conflicts: [],
      lock_version: 1,
    },
  ],
  documents: [],
  clarifications: [],
};

const MOCK_QUOTE: QuoteRecord = {
  _id: "q1",
  org_id: "org1",
  rfq_id: "rfq1",
  customer_id: "cust1",
  customer_name: "Vanguard Pumps Pvt Ltd",
  quote_number: "KFH-0001",
  current_version: 1,
  status: "draft",
  is_sample: true,
  lock_version: 1,
  revisions: [
    {
      _id: "rev1",
      quote_id: "q1",
      version: 1,
      status: "draft",
      currency: "INR",
      valid_until: "2027-01-26T23:59:59Z",
      is_partial: false,
      excluded_lines: [],
      lines: [
        {
          line_no: 1,
          rfq_line_id: "line1",
          product_id: "p1",
          sku: "FST-HEX-M8-40-316",
          description: "Hex Bolt M8 x 40 SS 316",
          requested_qty: "100",
          quoted_qty: "150",
          selling_unit: "pcs",
          unit_price: "8.40",
          price_source: "standard",
          gross_amount: "1260.00",
          discount_pct: "0.00",
          discount_amount: "0.00",
          net_amount: "1260.00",
          tax_amount: "226.80",
          line_total: "1486.80",
          unit_cost_snapshot: "5.20",
          margin_pct: "38.10",
          moq_suggested_qty: "150",
          qty_change_confirmed: false,
        },
      ],
      charges: [],
      totals: {
        gross_subtotal: "1260.00",
        discount_total: "0.00",
        net_subtotal: "1260.00",
        tax_breakdown: [
          { name: "CGST", rate_pct: "9.00", amount: "113.40" },
          { name: "SGST", rate_pct: "9.00", amount: "113.40" },
        ],
        tax_total: "226.80",
        charges_total: "0.00",
        grand_total: "1486.80",
        margin_pct: "38.10",
      },
      policy_flags: [],
      approval_records: [],
      customer_terms: ["Net 30 days"],
      lock_version: 1,
    },
  ],
};

function renderWithProviders(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <RouterProvider>{ui}</RouterProvider>
    </QueryClientProvider>
  );
}

describe("RFQ Workbench & Quote Studio Guards", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(apiModule.api, "me").mockResolvedValue(MOCK_ME);
    vi.spyOn(apiModule.api, "getRfq").mockResolvedValue(MOCK_RFQ_DETAIL);
    vi.spyOn(apiModule.api, "getQuote").mockResolvedValue(MOCK_QUOTE);
    vi.spyOn(apiModule.api, "listProducts").mockResolvedValue([]);
  });

  it("enforces OCR manual confirmation guard and partial quote label in RfqWorkbenchPage", async () => {
    renderWithProviders(<RfqWorkbenchPage rfqId="rfq1" />);

    await waitFor(() => {
      expect(screen.getByText(/RFQ-2026-001/i)).toBeInTheDocument();
    });

    // Unresolved line 2 is auto-selected and has requires_ocr_confirmation=true
    expect(screen.getByText(/Manual OCR Verification Required/i)).toBeInTheDocument();
    const confirmBtn = screen.getByRole("button", { name: /Confirm match/i });
    expect(confirmBtn).toBeDisabled();

    // Checking OCR manual verification enables Confirm match
    const ocrCheckbox = screen.getByRole("checkbox", {
      name: /I have verified the scanned text/i,
    });
    fireEvent.click(ocrCheckbox);
    expect(confirmBtn).not.toBeDisabled();

    // Summary bar labels subtotal explicitly as partial while unresolved > 0
    expect(screen.getByText(/Confirmed items subtotal \(partial\)/i)).toBeInTheDocument();

    // Clicking Review quote opens Partial Quote confirmation modal instead of silent issue
    fireEvent.click(screen.getByRole("button", { name: /Review quote/i }));
    expect(
      screen.getByText(/Unresolved Lines Remaining — Create Partial Quote\?/i)
    ).toBeInTheDocument();
  });

  it("toggles Customer View to hide margins, guards MOQ qty confirmation, and opens Decimal breakdown", async () => {
    renderWithProviders(<QuoteStudioPage quoteId="q1" />);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "KFH-0001" })).toBeInTheDocument();
    });

    // Margin column & summary visible initially for owner
    expect(screen.getByText(/Est\. Margin: 38\.10%/i)).toBeInTheDocument();

    // Issue quote blocked while qty_change_confirmed is false
    const issueBtn = screen.getByRole("button", { name: /Issue quote/i });
    expect(issueBtn).toBeDisabled();

    // Confirming qty adjustment enables Issue quote
    const qtyCheckbox = screen.getByRole("checkbox", { name: /Confirm qty/i });
    fireEvent.click(qtyCheckbox);
    expect(issueBtn).not.toBeDisabled();

    // Toggling Customer View hides internal margin & internal notes
    fireEvent.click(screen.getByTestId("customer-view-toggle"));
    expect(screen.queryByText(/Est\. Margin: 38\.10%/i)).not.toBeInTheDocument();

    // Clicking totals card opens Decimal calculation breakdown modal
    fireEvent.click(screen.getByTestId("quote-totals-breakdown-trigger"));
    expect(
      screen.getByRole("heading", { name: /^Decimal Calculation Breakdown$/i })
    ).toBeInTheDocument();
    expect(screen.getByText(/CGST \(9\.00%\)/i)).toBeInTheDocument();

    // Pressing Esc closes modal cleanly
    fireEvent.keyDown(window, { key: "Escape" });
    expect(
      screen.queryByRole("heading", { name: /^Decimal Calculation Breakdown$/i })
    ).not.toBeInTheDocument();
  });

  it("displays 409 stale version conflict recovery banner when saving stale draft", async () => {
    vi.spyOn(apiModule.api, "updateQuoteRevision").mockRejectedValueOnce(
      new apiModule.QuoteAIApiError({
        status: 409,
        code: "STALE_VERSION",
        message: "Quote revision lock_version mismatch",
      })
    );

    renderWithProviders(<QuoteStudioPage quoteId="q1" />);
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "KFH-0001" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("checkbox", { name: /Confirm qty/i }));
    fireEvent.click(screen.getByRole("button", { name: /Save draft\*/i }));

    await waitFor(() => {
      expect(screen.getByText(/Reload latest revision/i)).toBeInTheDocument();
    });
  });
});
