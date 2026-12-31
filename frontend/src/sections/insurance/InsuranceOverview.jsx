import { useEffect, useRef, useState } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";

import { downloadInsuranceReport, fetchInsuranceKpis, fetchInsuranceMeta } from "../../api/insurance.js";
import KpiGrid from "../../components/kpi/KpiGrid.jsx";
import { useApi } from "../../hooks/useApi.js";
import { rootLevel } from "../appointments/drill.js";
import ClaimStatusCharts from "./ClaimStatusCharts.jsx";
import ClaimsTrend from "./ClaimsTrend.jsx";
import CompanyPerformance from "./CompanyPerformance.jsx";
import ExportMenu, { chartImages } from "./ExportMenu.jsx";
import "../appointments/AppointmentsSection.css";
import "./Insurance.css";

const NULL_TOKEN = "__null__";     // "Not specified" (no insurance company) — matches the backend

/**
 * Insurance → KPIs & insurance company performance.
 * Everything follows the page date range and the branch picked in the top bar.
 */
export default function InsuranceOverview({ range, branchId, branchLabel }) {
  const rootRef = useRef(null);
  const [metric, setMetric] = useState(null);
  const [filters, setFilters] = useState({});
  const [breakdown, setBreakdown] = useState("");
  const [compare, setCompare] = useState(range.compare ?? "period");
  const [levels, setLevels] = useState(() => [rootLevel(range)]);
  const [view, setView] = useState("bar");

  useEffect(() => {
    setLevels([rootLevel(range)]);
    setCompare(range.compare ?? "period");
  }, [range.from, range.to, range.compare]);

  // Another branch has other doctors: clear filters; "Break down by Branch" needs All branches.
  useEffect(() => {
    setFilters({});
    if (branchId !== null) setBreakdown((b) => (b === "branch" ? "" : b));
  }, [branchId]);

  const kpis = useApi(
    (signal) => fetchInsuranceKpis({ ...range, branchId }, { signal }),
    JSON.stringify([range.from, range.to, range.compare, branchId])
  );
  const meta = useApi((signal) => fetchInsuranceMeta(branchId, { signal }), `ins-meta:${branchId}`);
  const activeMetric = metric ?? meta.data?.default_metric ?? "claims_submitted";

  const selectedCompanies = (filters.company ?? []).map((v) => (v === NULL_TOKEN ? -1 : v));
  const toggleCompany = (id) => {
    if (id === undefined) return;
    const value = id === -1 ? NULL_TOKEN : id;
    setFilters((f) => {
      const current = f.company ?? [];
      const next = current.includes(value) ? current.filter((v) => v !== value) : [...current, value];
      // Keep only networks that still belong to a picked company (none picked → no network filter).
      const options = meta.data?.filters.find((x) => x.key === "network")?.options ?? [];
      const network = (f.network ?? []).filter((n) => options.some(
        (o) => o.value === n && (n === NULL_TOKEN ? next.length > 0 : next.includes(o.parent))));
      return { ...f, company: next, network };
    });
    setLevels((ls) => ls.slice(0, 1).map((l) => (l.granularity === "list" ? rootLevel(range) : l)));
    document.getElementById("ins-trend")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  // Network row of the company table: trend filtered to that company + network (click again to undo).
  const filterNetwork = (id, network) => {
    const company = id === -1 ? NULL_TOKEN : id;
    const net = network ?? NULL_TOKEN;
    setFilters((f) => {
      const same = f.company?.length === 1 && f.company[0] === company && f.network?.length === 1 && f.network[0] === net;
      return same ? { ...f, network: [] } : { ...f, company: [company], network: [net] };
    });
    setLevels((ls) => ls.slice(0, 1).map((l) => (l.granularity === "list" ? rootLevel(range) : l)));
    document.getElementById("ins-trend")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const exportReport = (format) => {
    const level = levels[levels.length - 1];
    const filterLabels = {};
    for (const f of meta.data?.filters ?? []) {
      const chosen = filters[f.key] ?? [];
      if (chosen.length) {
        filterLabels[f.label] = chosen.map((v) => f.options.find((o) => o.value === v)?.label ?? String(v));
      }
    }
    return downloadInsuranceReport(format, {
      from_date: range.from,
      to_date: range.to,
      compare,
      branch_id: branchId,
      branch_label: branchLabel,
      filters,
      filter_labels: filterLabels,
      metric: activeMetric,
      breakdown: breakdown || null,
      level_from: level.from,
      level_to: level.to,
      granularity: level.granularity,
      images: chartImages(rootRef.current),
    });
  };

  return (
    <div ref={rootRef}>
      <section aria-labelledby="ins-kpi-heading">
        <div className="section-heading">
          <h2 id="ins-kpi-heading">Key indicators</h2>
          <ExportMenu onExport={exportReport} />
        </div>
        {kpis.error && (
          <div className="home-alert" role="alert">
            <AlertTriangle size={18} aria-hidden="true" />
            <span>{kpis.error.message}</span>
            <button type="button" className="home-alert__retry" onClick={kpis.reload}>
              <RefreshCw size={14} aria-hidden="true" /> Retry
            </button>
          </div>
        )}
        {!(kpis.error && !kpis.data) && (
          <KpiGrid kpis={kpis.data?.kpis} loading={kpis.loading} compare={kpis.data?.previous_range.compare}
                   skeletonCount={13} />
        )}
      </section>

      <ClaimStatusCharts kpis={kpis.data} />

      <ClaimsTrend
        branchId={branchId}
        meta={meta.data}
        state={{ metric: activeMetric, filters, breakdown, compare, levels, view }}
        set={{ metric: setMetric, filters: setFilters, breakdown: setBreakdown, compare: setCompare, levels: setLevels, view: setView }}
      />
      {meta.error && <p className="appt-message is-error">Filters unavailable: {meta.error.message}</p>}

      <CompanyPerformance range={range} branchId={branchId} filters={filters}
                          selected={selectedCompanies} onToggleCompany={toggleCompany} onFilterNetwork={filterNetwork} />
    </div>
  );
}
