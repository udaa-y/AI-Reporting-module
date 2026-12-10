// Number formatting for the Insurance page. Amounts are always shown in AED.
export const CURRENCY = (import.meta.env.VITE_CURRENCY || "AED").trim() || "AED";

const whole = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const money = new Intl.NumberFormat(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 0 });
const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const oneDp = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });

/** "AED 12,480", "1,240", "87.5%", "23.4" */
export function fmt(value, format) {
  if (value === null || value === undefined || value === "") return "—";
  switch (format) {
    case "currency": return `${CURRENCY} ${money.format(value)}`;
    case "percent": return `${oneDp.format(value)}%`;
    case "decimal": return oneDp.format(value);
    case "number": return whole.format(value);
    default: return String(value);
  }
}

/** Short form for axes and labels: "AED 1.2M", "12K". */
export function fmtShort(value, format) {
  if (value === null || value === undefined) return "—";
  if (format === "percent") return `${oneDp.format(value)}%`;
  return format === "currency" ? `${CURRENCY} ${compact.format(value)}` : compact.format(value);
}
