import { useMemo, useState } from "react";
import { AlertTriangle, ArrowDown, ArrowUp, Building, RefreshCw } from "lucide-react";

import { fetchInsuranceCompanies } from "../../api/insurance.js";
import EChart from "../../components/charts/EChart.jsx";
import { useApi } from "../../hooks/useApi.js";
import { companiesOption } from "./chartOptions.js";
import { fmt } from "./format.js";

// Columns the chart can rank by.
const RANK_BY = ["claimed_amount", "received_amount", "claims_submitted", "denial_rate", "collection_rate", "pending_amount"];

/**
 * One row per insurance company: claims, amounts, denial and collection rates,
 * pending claims and days to remittance. Click a company to filter the trend chart.
 * The table always lists every company; doctor/department filters still apply.
 */
export default function CompanyPerformance({ range, branchId, filters, selected, onToggleCompany }) {
  const [rankKey, setRankKey] = useState("claimed_amount");
  const [sort, setSort] = useState({ key: "claimed_amount", dir: "desc" });
  const { company, ...otherFilters } = filters;     // eslint-disable-line no-unused-vars
  const query = { from: range.from, to: range.to, filters: otherFilters, branchId };
  const res = useApi((signal) => fetchInsuranceCompanies(query, { signal }), JSON.stringify(query));
  const data = res.data;

  const columns = data?.columns ?? [];
  const rankColumn = columns.find((c) => c.key === rankKey);
  const ranked = useMemo(() => {
    if (!data) return [];
    return [...data.rows].sort((a, b) => (b[rankKey] ?? -1) - (a[rankKey] ?? -1));
  }, [data, rankKey]);
  const option = useMemo(
    () => (rankColumn && ranked.length ? companiesOption(ranked, rankColumn, selected) : null),
    [ranked, rankColumn, selected]
  );
  const rows = useMemo(() => {
    if (!data) return [];
    const dir = sort.dir === "asc" ? 1 : -1;
    return [...data.rows].sort((a, b) => {
      const x = a[sort.key], y = b[sort.key];
      if (typeof x === "string" || typeof y === "string") return dir * String(x ?? "").localeCompare(String(y ?? ""));
      return dir * ((x ?? -Infinity) - (y ?? -Infinity));
    });
  }, [data, sort]);

  const sortBy = (key) => setSort((s) => ({ key, dir: s.key === key && s.dir === "desc" ? "asc" : "desc" }));

  return (
    <section className="panel" aria-labelledby="ins-company-heading">
      <header className="panel__header">
        <div>
          <h2 id="ins-company-heading" className="panel__title">Insurance company performance</h2>
          <p className="panel__subtitle">
            <Building size={13} aria-hidden="true" /> Click a company to filter the claims trend · rates use claims remitted in the period
          </p>
        </div>
        <label className="appt-field">
          <span>Rank by</span>
          <select className="appt-select" value={rankKey} onChange={(e) => setRankKey(e.target.value)}>
            {columns.filter((c) => RANK_BY.includes(c.key)).map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
          </select>
        </label>
      </header>

      {res.error ? (
        <div className="appt-message is-error" role="alert">
          <AlertTriangle size={16} aria-hidden="true" /> {res.error.message}
          <button type="button" className="appt-retry" onClick={res.reload}>
            <RefreshCw size={13} aria-hidden="true" /> Retry
          </button>
        </div>
      ) : (
        <div className={res.loading && data ? "is-refreshing" : undefined}>
          <div className="ins-chart" data-export="companies">
            <EChart
              option={option}
              height={Math.max(160, Math.min(ranked.length, 12) * 30 + 20)}
              onEvents={{ click: (p) => onToggleCompany(p.data?.companyId) }}
              ariaLabel="Insurance companies ranked"
            />
            {!data && <div className="appt-chart__placeholder">Loading…</div>}
            {data && !data.rows.length && <div className="appt-chart__placeholder">No insurance claims in this period.</div>}
          </div>

          {data && data.rows.length > 0 && (
            <div className="appt-table-wrap ins-company-table">
              <table className="data-table">
                <thead>
                  <tr>
                    {columns.map((c) => (
                      <th key={c.key} className={c.format === "text" ? undefined : "num"}>
                        <button type="button" className="ins-sort" onClick={() => sortBy(c.key)}>
                          {c.label}
                          {sort.key === c.key && (sort.dir === "desc" ? <ArrowDown size={12} /> : <ArrowUp size={12} />)}
                        </button>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.company_id} className={`is-clickable${selected.includes(r.company_id) ? " is-selected" : ""}`}
                        onClick={() => onToggleCompany(r.company_id)}>
                      {columns.map((c) => (
                        <td key={c.key} className={c.format === "text" ? "strong" : `num${c.key === "denial_rate" && r[c.key] > 15 ? " neg" : ""}`}>
                          {fmt(r[c.key], c.format)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    {columns.map((c) => (
                      <td key={c.key} className={c.format === "text" ? "strong" : "num strong"}>
                        {c.key === "avg_days_to_remittance" ? "" : fmt(data.totals[c.key], c.format)}
                      </td>
                    ))}
                  </tr>
                </tfoot>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
