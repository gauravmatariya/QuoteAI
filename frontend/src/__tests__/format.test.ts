import { describe, expect, it } from "vitest";
import {
  computeLinePreviewMath,
  formatCurrency,
  formatNumber,
  roundHalfUpDecimalString,
} from "../lib/format";

describe("Decimal & Currency Formatting", () => {
  it("formats Indian Rupees with exact xx,xx,xxx.xx grouping without float precision loss", () => {
    expect(formatCurrency("840.00", "INR")).toBe("₹840.00");
    expect(formatCurrency("12500.5", "INR")).toBe("₹12,500.50");
    expect(formatCurrency("100000", "INR")).toBe("₹1,00,000.00");
    expect(formatCurrency("1234567.89", "INR")).toBe("₹12,34,567.89");
    expect(formatCurrency("1234567890.15", "INR")).toBe("₹1,23,45,67,890.15");
    expect(formatCurrency("-5310.00", "INR")).toBe("-₹5,310.00");
  });

  it("formats international currencies with western grouping", () => {
    expect(formatCurrency("1234567.89", "USD")).toBe("$1,234,567.89");
    expect(formatCurrency("9850.5", "EUR")).toBe("€9,850.50");
  });

  it("applies exact ROUND_HALF_UP quantization", () => {
    expect(roundHalfUpDecimalString("10.005", 2)).toBe("10.01");
    expect(roundHalfUpDecimalString("10.004", 2)).toBe("10.00");
    expect(roundHalfUpDecimalString("10.015", 2)).toBe("10.02");
    expect(formatNumber("1000.50", 2)).toBe("1,000.5");
  });

  it("computes line preview gross, discount, net, tax, and total accurately", () => {
    const res = computeLinePreviewMath({
      qty: "100",
      unitPrice: "8.40",
      discountPct: "10.00",
      taxRatesPct: ["9.00", "9.00"],
    });
    expect(res.gross).toBe("840.00");
    expect(res.discountAmt).toBe("84.00");
    expect(res.net).toBe("756.00");
    expect(res.taxAmt).toBe("136.08");
    expect(res.total).toBe("892.08");
  });
});
