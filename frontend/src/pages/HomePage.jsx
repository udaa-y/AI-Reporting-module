import { useState } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";

import DateRangeFilter from "../components/filters/DateRangeFilter.jsx";
import PageHero from "../components/layout/PageHero.jsx";
import KpiGrid from "../components/kpi/KpiGrid.jsx";
import { useDashboardKpis } from "../hooks/useDashboardKpis.js";
import AppointmentsSection from "../sections/appointments/AppointmentsSection.jsx";
import { COMPARE_LABELS, DEFAULT_PRESET, rangeForPreset } from "../utils/dateRanges.js";
import { formatRange } from "../utils/format.js";
import { useBranch } from "../branch/BranchContext.jsx";
import "./HomePage.css";

export default function HomePage() {
  const [range, setRange] = useState(() => rangeForPreset(DEFAULT_PRESET));
  const { branchId } = useBranch();
  const { data, loading, error, reload } = useDashboardKpis(range, branchId);

  return (
    <div className="home">
      <PageHero
        module="Overview"
        title="Clinic Performance"
        subtitle={
          <>
            {formatRange(range.from, range.to)}
            {data?.previous_range && (
              <span className="page-hero__compare">
                {" "}· vs {COMPARE_LABELS[data.previous_range.compare]} (
                {formatRange(data.previous_range.from, data.previous_range.to)})
              </span>
            )}
          </>
        }
      >
        <DateRangeFilter value={range} onChange={setRange} />
      </PageHero>

      <div className="page-content">
        <section aria-labelledby="kpi-heading">
          <div className="section-heading">
            <h2 id="kpi-heading">Key indicators</h2>
            
          </div>
          {error && (
            <div className="home-alert" role="alert">
              <AlertTriangle size={18} aria-hidden="true" />
              <span>{error.message}</span>
              <button type="button" className="home-alert__retry" onClick={reload}>
                <RefreshCw size={14} aria-hidden="true" /> Retry
              </button>
            </div>
          )}
          {!(error && !data) && (
            <KpiGrid kpis={data?.kpis} loading={loading} compare={data?.previous_range.compare} />
          )}
        </section>

        {/* Chart sections — add more below (patients, revenue, ...) */}
          <AppointmentsSection range={range} branchId={branchId} />
      </div>
    </div>
  );
}
