import { useState } from "react";

import DateRangeFilter from "../components/filters/DateRangeFilter.jsx";
import PageHero from "../components/layout/PageHero.jsx";
import { useBranch } from "../branch/BranchContext.jsx";
import InsuranceOverview from "../sections/insurance/InsuranceOverview.jsx";
import { DEFAULT_PRESET, rangeForPreset } from "../utils/dateRanges.js";
import { formatRange } from "../utils/format.js";
import "./HomePage.css";

/**
 * Insurance module. Sub-modules (denial analysis, remittance, ageing report…)
 * will be added as further sections; each receives `range` and `branchId`.
 */
export default function InsurancePage() {
  const [range, setRange] = useState(() => rangeForPreset(DEFAULT_PRESET));
  const { branchId, current } = useBranch();
  const branchLabel = branchId === null ? "All branches" : current?.name ?? "Your branch";

  return (
    <div className="insurance-page">
      <PageHero module="Insurance" title="KPIs & Insurance Company Performance" subtitle={formatRange(range.from, range.to)}>
        <DateRangeFilter value={range} onChange={setRange} />
      </PageHero>

      <div className="page-content">
        <InsuranceOverview range={range} branchId={branchId} branchLabel={branchLabel} />
      </div>
    </div>
  );
}
