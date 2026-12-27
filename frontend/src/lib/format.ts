const CURRENCY_SYMBOLS: Record<string, string> = {
  INR: "₹",
  USD: "$",
  EUR: "€",
  GBP: "£",
  AED: "AED ",
  SGD: "S$",
  JPY: "¥",
};

/**
 * Parse a decimal string into exact scaled BigInt (half-up rounding) without IEEE-754 floats.
 */
export function roundHalfUpDecimalString(
  raw: string | number | null | undefined,
  decimals = 2
): string {
  if (raw === null || raw === undefined) return decimals > 0 ? `0.${"0".repeat(decimals)}` : "0";
  const cleaned = String(raw).trim().replace(/,/g, "");
  if (!cleaned || !/^[+-]?(\d+(\.\d*)?|\.\d+)$/.test(cleaned)) {
    return decimals > 0 ? `0.${"0".repeat(decimals)}` : "0";
  }

  const negative = cleaned.startsWith("-");
  const unsigned = cleaned.replace(/^[+-]/, "");
  const [intRaw = "0", fracRaw = ""] = unsigned.split(".");
  const intDigits = intRaw.replace(/^0+(?=\d)/, "") || "0";

  if (decimals <= 0) {
    const firstFrac = Number(fracRaw[0] ?? "0");
    let intVal = BigInt(intDigits);
    if (firstFrac >= 5) intVal += 1n;
    return (negative && intVal > 0n ? "-" : "") + intVal.toString();
  }

  const paddedFrac = fracRaw.padEnd(decimals + 1, "0");
  const keptFrac = paddedFrac.slice(0, decimals);
  const roundDigit = Number(paddedFrac[decimals] ?? "0");

  let scaled = BigInt(intDigits + keptFrac);
  if (roundDigit >= 5) {
    scaled += 1n;
  }

  const divisor = 10n ** BigInt(decimals);
  const outInt = (scaled / divisor).toString();
  const outFrac = (scaled % divisor).toString().padStart(decimals, "0");
  const sign = negative && scaled > 0n ? "-" : "";
  return `${sign}${outInt}.${outFrac}`;
}

function groupIndianDigits(intDigits: string): string {
  if (intDigits.length <= 3) return intDigits;
  const lastThree = intDigits.slice(-3);
  const rest = intDigits.slice(0, -3);
  const groupedRest = rest.replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${groupedRest},${lastThree}`;
}

function groupWesternDigits(intDigits: string): string {
  return intDigits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

/**
 * Format decimal string in Indian (xx,xx,xxx.xx) or international grouping without float loss.
 */
export function formatCurrency(
  amount: string | number | null | undefined,
  currency = "INR"
): string {
  if (amount === null || amount === undefined || String(amount).trim() === "") {
    return "—";
  }
  const code = (currency || "INR").toUpperCase();
  const normalized = roundHalfUpDecimalString(amount, 2);
  const negative = normalized.startsWith("-");
  const unsigned = negative ? normalized.slice(1) : normalized;
  const [intPart, fracPart] = unsigned.split(".");

  const grouped =
    code === "INR" ? groupIndianDigits(intPart) : groupWesternDigits(intPart);
  const symbol = CURRENCY_SYMBOLS[code] ?? `${code} `;
  return `${negative ? "-" : ""}${symbol}${grouped}.${fracPart}`;
}

export function formatNumber(
  value: string | number | null | undefined,
  maxDecimals = 2
): string {
  if (value === null || value === undefined || String(value).trim() === "") {
    return "—";
  }
  const raw = String(value).trim();
  if (!/^[+-]?(\d+(\.\d*)?|\.\d+)$/.test(raw)) return raw;
  const rounded = roundHalfUpDecimalString(raw, maxDecimals);
  const [intPart, fracPart] = rounded.split(".");
  const trimmedFrac = fracPart ? fracPart.replace(/0+$/, "") : "";
  const neg = intPart.startsWith("-");
  const absInt = neg ? intPart.slice(1) : intPart;
  const grouped = groupIndianDigits(absInt);
  return `${neg ? "-" : ""}${grouped}${trimmedFrac ? `.${trimmedFrac}` : ""}`;
}

export function formatPercent(value: string | number | null | undefined): string {
  if (value === null || value === undefined || String(value).trim() === "") {
    return "—";
  }
  return `${roundHalfUpDecimalString(value, 2)}%`;
}

/**
 * Exact scaled Decimal calculation helper for interactive UI preview (unit_price * qty, discount, tax).
 */
export function computeLinePreviewMath(params: {
  qty: string;
  unitPrice: string;
  discountPct: string;
  taxRatesPct: string[];
}): {
  gross: string;
  discountAmt: string;
  net: string;
  taxAmt: string;
  total: string;
} {
  const qtyScaled = toScaledBigInt(params.qty, 4);
  const priceScaled = toScaledBigInt(params.unitPrice, 4);
  const discPctScaled = toScaledBigInt(params.discountPct, 4);

  // gross = (qty * price) / 10^8 -> quantize to 2 decimals
  const grossRaw = divRoundHalfUp(qtyScaled * priceScaled, 10n ** 6n);
  const discRaw = divRoundHalfUp(grossRaw * discPctScaled, 100n * 10000n);
  const netRaw = grossRaw - discRaw;

  let taxRaw = 0n;
  for (const r of params.taxRatesPct) {
    const rateScaled = toScaledBigInt(r, 4);
    taxRaw += divRoundHalfUp(netRaw * rateScaled, 100n * 10000n);
  }
  const totalRaw = netRaw + taxRaw;

  return {
    gross: fromCentsBigInt(grossRaw),
    discountAmt: fromCentsBigInt(discRaw),
    net: fromCentsBigInt(netRaw),
    taxAmt: fromCentsBigInt(taxRaw),
    total: fromCentsBigInt(totalRaw),
  };
}

function toScaledBigInt(raw: string | undefined, scale: number): bigint {
  const s = roundHalfUpDecimalString(raw ?? "0", scale);
  const neg = s.startsWith("-");
  const clean = s.replace(/^[+-]/, "").replace(".", "");
  const val = BigInt(clean || "0");
  return neg ? -val : val;
}

function divRoundHalfUp(numerator: bigint, denominator: bigint): bigint {
  if (denominator === 0n) return 0n;
  const neg = numerator < 0n !== denominator < 0n;
  const absN = numerator < 0n ? -numerator : numerator;
  const absD = denominator < 0n ? -denominator : denominator;
  const q = absN / absD;
  const r = absN % absD;
  const rounded = r * 2n >= absD ? q + 1n : q;
  return neg ? -rounded : rounded;
}

function fromCentsBigInt(cents: bigint): string {
  const neg = cents < 0n;
  const abs = neg ? -cents : cents;
  const intPart = (abs / 100n).toString();
  const fracPart = (abs % 100n).toString().padStart(2, "0");
  return `${neg ? "-" : ""}${intPart}.${fracPart}`;
}

export function formatDate(
  iso: string | null | undefined,
  timezone = "Asia/Kolkata"
): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return new Intl.DateTimeFormat("en-IN", {
      timeZone: timezone,
      year: "numeric",
      month: "short",
      day: "2-digit",
    }).format(d);
  } catch {
    return d.toISOString().slice(0, 10);
  }
}

export function formatDateTime(
  iso: string | null | undefined,
  timezone = "Asia/Kolkata"
): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return new Intl.DateTimeFormat("en-IN", {
      timeZone: timezone,
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    }).format(d);
  } catch {
    return d.toISOString().slice(0, 16).replace("T", " ");
  }
}

export function formatHoursAgo(iso: string | null | undefined): string {
  if (!iso) return "Unknown";
  const ms = Date.now() - new Date(iso).getTime();
  if (Number.isNaN(ms)) return "Unknown";
  const hrs = Math.max(0, Math.floor(ms / 3600000));
  if (hrs < 1) return "Just now";
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}
