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
export const downloadInsuranceReport = (format, payload) =>
  downloadFile(`/api/insurance/export/${format}`, payload, `insurance-report.${format}`);

/** POSTs `payload` and saves the file the server sends back. */
async function downloadFile(path, payload, fallbackName) {
  const base = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
  const response = await fetch(`${base}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const detail = await response.json().then((b) => b?.detail).catch(() => null);
    throw new Error(typeof detail === "string" ? detail : `Export failed (${response.status})`);
  }
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "")?.[1] || fallbackName;
  const url = URL.createObjectURL(await response.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ── Reports page (app/api/routes/insurance.py → /api/reports, logic in app/report_controller/) ──

/** Reports this login may open: { reports: [{ key, title, description }] } */
export const fetchReports = ({ signal } = {}) => apiGet("/api/reports", {}, { signal });

/** Runs a report at one drill level. params = the report's filters; drill e.g. { company, network }. */
export const runReport = (key, { params, drill = {}, page = 1, pageSize = 25 }, { signal } = {}) =>
  apiPost(`/api/reports/${key}`, { params, drill, page, page_size: pageSize }, { signal });

/** Excel / PDF of a report. payload: { params, drill, branch_label, images } */
export const downloadReport = (key, format, payload) =>
  downloadFile(`/api/reports/${key}/export/${format}`, payload, `${key}-report.${format}`);

/** Compare Branches: { params, current: {from_date, to_date}, previous: {…}, branch_ids } → tables + charts */
export const compareReport = (key, body, { signal } = {}) =>
  apiPost(`/api/reports/${key}/compare`, body, { signal });

/** AI findings for the same comparison (one small OpenAI call, cached 30 min on the server). */
export const compareInsight = (key, body, { signal } = {}) =>
  apiPost(`/api/reports/${key}/compare/insight`, body, { signal });
