import { apiGet, apiPost } from "./client.js";

// See app/api/routes/insurance.py (served under /api/insurance) — all SQL is in app/insurance/queries.py

const body = (q) => ({
  from_date: q.from,
  to_date: q.to,
  branch_id: q.branchId ?? null,
  filters: q.filters || {},
});

export const fetchInsuranceKpis = ({ from, to, compare = "period", branchId = null }, { signal } = {}) =>
  apiGet("/api/insurance/kpis", { from_date: from, to_date: to, compare, branch_id: branchId }, { signal });

export const fetchInsuranceMeta = (branchId = null, { signal } = {}) =>
  apiGet("/api/insurance/meta", { branch_id: branchId }, { signal });

export const fetchInsuranceSeries = (q, { signal } = {}) =>
  apiPost("/api/insurance/series", {
    ...body(q),
    metric: q.metric,
    granularity: q.granularity || "auto",
    breakdown: q.breakdown || null,
    compare: q.compare || "period",
  }, { signal });

export const fetchInsuranceList = (q, { signal } = {}) =>
  apiPost("/api/insurance/list", { ...body(q), metric: q.metric, page: q.page || 1, page_size: q.pageSize || 25 }, { signal });

export const fetchInsuranceCompanies = (q, { signal } = {}) =>
  apiPost("/api/insurance/companies", body(q), { signal });

/** Downloads the Excel / PDF report (format: "xlsx" | "pdf"). */
export async function downloadInsuranceReport(format, payload) {
  const base = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
  const response = await fetch(`${base}/api/insurance/export/${format}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const detail = await response.json().then((b) => b?.detail).catch(() => null);
    throw new Error(typeof detail === "string" ? detail : `Export failed (${response.status})`);
  }
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "")?.[1]
    || `insurance-report.${format}`;
  const url = URL.createObjectURL(await response.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
