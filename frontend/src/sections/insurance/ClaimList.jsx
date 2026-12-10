import { useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";

import { fetchInsuranceList } from "../../api/insurance.js";
import { useApi } from "../../hooks/useApi.js";
import { formatDate } from "../../utils/format.js";
import { fmt } from "./format.js";

const PAGE_SIZE = 25;
const DATE_KEYS = new Set(["date", "settlement_date"]);

/** Deepest drill level: the claims / bills / remittance lines behind the chart. */
export default function ClaimList({ from, to, filters, metric, branchId }) {
  const [page, setPage] = useState(1);
  const query = { from, to, filters, metric, page, pageSize: PAGE_SIZE, branchId };
  const { data, loading, error } = useApi((signal) => fetchInsuranceList(query, { signal }), JSON.stringify(query));

  if (error) return <p className="appt-message is-error">{error.message}</p>;
  if (!data) return <p className="appt-message">Loading claims…</p>;
  if (data.total === 0) return <p className="appt-message">Nothing matches these filters.</p>;

  const pages = Math.ceil(data.total / data.page_size);
  const cell = (key, value) => {
    if (value == null || value === "") return "—";
    if (DATE_KEYS.has(key)) return formatDate(String(value).slice(0, 10));
    if (key === "amount") return fmt(value, "currency");
    return value;
  };

  return (
    <div className={`appt-list${loading ? " is-refreshing" : ""}`}>
      <div className="appt-table-wrap">
        <table className="data-table">
          <thead>
            <tr>{data.columns.map((c) => <th key={c.key} className={c.key === "amount" ? "num" : undefined}>{c.label}</th>)}</tr>
          </thead>
          <tbody>
            {data.rows.map((row, i) => (
              <tr key={`${row.claim_id}-${i}`}>
                {data.columns.map((c) => (
                  <td key={c.key} className={c.key === "amount" ? "num" : c.key === "denial_code" && row[c.key] ? "ins-denied" : undefined}>
                    {cell(c.key, row[c.key])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="appt-pager">
        <span>
          {((page - 1) * data.page_size + 1).toLocaleString()}–
          {Math.min(page * data.page_size, data.total).toLocaleString()} of {data.total.toLocaleString()}
        </span>
        <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page">
          <ChevronLeft size={16} />
        </button>
        <button type="button" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label="Next page">
          <ChevronRight size={16} />
        </button>
      </div>
    </div>
  );
}
