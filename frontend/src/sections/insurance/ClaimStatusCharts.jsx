import { useMemo } from "react";

import EChart from "../../components/charts/EChart.jsx";
import { amountsOption, statusOption } from "./chartOptions.js";

/** Claim status donut + amount flow bars, both from GET /insurance/kpis. */
export default function ClaimStatusCharts({ kpis }) {
  const status = useMemo(() => (kpis ? statusOption(kpis.status) : null), [kpis]);
  const amounts = useMemo(() => (kpis ? amountsOption(kpis.amounts) : null), [kpis]);
  const empty = kpis && kpis.status.every((s) => !s.value);

  return (
    <div className="ins-grid-2">
      <section className="panel ins-panel" aria-labelledby="ins-status-heading">
        <header className="panel__header">
          <div>
            <h2 id="ins-status-heading" className="panel__title">Claim status</h2>
            <p className="panel__subtitle">Claims remitted in the period by outcome, plus claims still waiting</p>
          </div>
        </header>
        <div className="ins-chart" data-export="status">
          <EChart option={status} height={250} ariaLabel="Claim status" />
          {!kpis && <div className="appt-chart__placeholder">Loading…</div>}
          {empty && <div className="appt-chart__placeholder">No claims in this period.</div>}
        </div>
      </section>

      <section className="panel ins-panel" aria-labelledby="ins-amounts-heading">
        <header className="panel__header">
          <div>
            <h2 id="ins-amounts-heading" className="panel__title">Amount flow</h2>
            <p className="panel__subtitle">Billed, claimed, received, denied and outstanding (AED)</p>
          </div>
        </header>
        <div className="ins-chart" data-export="amounts">
          <EChart option={amounts} height={250} ariaLabel="Amount flow" />
          {!kpis && <div className="appt-chart__placeholder">Loading…</div>}
        </div>
      </section>
    </div>
  );
}
