import { useMemo } from "react";
import { AlertTriangle, ChevronRight, CornerUpLeft, MousePointerClick, RefreshCw } from "lucide-react";

import { fetchInsuranceSeries } from "../../api/insurance.js";
import EChart from "../../components/charts/EChart.jsx";
import SegmentedControl from "../../components/common/SegmentedControl.jsx";
import { useApi } from "../../hooks/useApi.js";
import { formatChange, formatRange } from "../../utils/format.js";
import AppointmentFilters from "../appointments/AppointmentFilters.jsx";
import { COMPARE_OPTIONS, GRANULARITY_OPTIONS, VIEW_OPTIONS } from "../appointments/config.js";
import { drillLevel, estimateBuckets } from "../appointments/drill.js";
import { useStableColors } from "../appointments/useStableColors.js";
import { trendOption } from "./chartOptions.js";
import ClaimList from "./ClaimList.jsx";
import { fmt } from "./format.js";

const CHART_HEIGHT = 380;

function Crumbs({ levels, onNavigate }) {
  if (levels.length < 2) return null;
  return (
    <nav className="appt-crumbs" aria-label="Drill-down path">
      <button type="button" className="appt-crumbs__back" onClick={() => onNavigate(levels.length - 2)}>
        <CornerUpLeft size={14} aria-hidden="true" /> Back
      </button>
      {levels.map((level, i) => {
        const text = level.label ?? formatRange(level.from, level.to);
        const last = i === levels.length - 1;
        return (
          <span key={i} className="appt-crumbs__item">
            {i > 0 && <ChevronRight size={14} aria-hidden="true" />}
            {last ? (
              <span aria-current="page">{level.granularity === "list" ? `${text} · lines` : text}</span>
            ) : (
              <button type="button" onClick={() => onNavigate(i)}>{text}</button>
            )}
          </span>
        );
      })}
    </nav>
  );
}

function Summary({ data, compareLabel }) {
  if (!data) return null;
  const { summary: s, metric } = data;
  const g = s.growth_pct;
  const good = g == null || g === 0 ? null : metric.better === "lower" ? g < 0 : g > 0;
  const tone = good == null ? "neutral" : good ? "up" : "down";
  const items = [
    { label: "Avg / day", value: fmt(s.avg_per_day, metric.format === "currency" ? "currency" : "decimal") },
    { label: "Avg / week", value: fmt(s.avg_per_week, metric.format === "currency" ? "currency" : "decimal") },
    { label: "Avg / month", value: fmt(s.avg_per_month, metric.format === "currency" ? "currency" : "decimal") },
    { label: "Highest", value: s.peak ? `${s.peak.label} · ${fmt(s.peak.value, metric.format)}` : "—" },
  ];
  return (
    <div className="appt-summary">
      <div className="appt-summary__main">
        <span className="appt-summary__label">{metric.label}</span>
        <span className="appt-summary__total">{fmt(s.total, metric.format)}</span>
        {s.previous_total != null && (
          <span className="appt-summary__compare">
            <span className={`kpi-trend is-${tone}`}>{formatChange(g)}</span>
            vs {fmt(s.previous_total, metric.format)} · {compareLabel.toLowerCase()}
          </span>
        )}
      </div>
      <dl className="appt-summary__stats">
        {items.map((it) => (
          <div key={it.label}><dt>{it.label}</dt><dd>{it.value}</dd></div>
        ))}
      </dl>
    </div>
  );
}

function TrendTable({ data, compareLabel, onRowClick }) {
  const stacked = data.series.length > 1;
  const { format, label } = data.metric;
  const canDrill = Boolean(data.drill_to) || data.granularity === "day";
  return (
    <div className="appt-table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            <th>Period</th>
            {stacked && data.series.map((s) => <th key={s.key} className="num">{s.name}</th>)}
            <th className="num">{label}</th>
            {data.previous && <th className="num">{compareLabel}</th>}
            {data.previous && <th className="num">Change</th>}
          </tr>
        </thead>
        <tbody>
          {data.buckets.map((b, i) => {
            const prev = data.previous?.[i];
            const change = prev ? ((data.totals[i] - prev) / prev) * 100 : null;
            const good = change == null ? null : data.metric.better === "lower" ? change < 0 : change > 0;
            return (
              <tr key={b.key} className={canDrill ? "is-clickable" : undefined}
                  onClick={canDrill ? () => onRowClick(i) : undefined}>
                <td>{b.label}{b.partial && <span className="muted"> (partial)</span>}</td>
                {stacked && data.series.map((s) => <td key={s.key} className="num">{fmt(s.data[i], format)}</td>)}
                <td className="num strong">{fmt(data.totals[i], format)}</td>
                {data.previous && <td className="num">{prev == null ? "—" : fmt(prev, format)}</td>}
                {data.previous && (
                  <td className={`num ${change ? (good ? "pos" : "neg") : ""}`}>{prev ? formatChange(change) : "—"}</td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/**
 * Claims trend with metric picker, filters, breakdown, comparison and
 * Year → Month → Week → Day → claim lines drill-down. State lives in
 * InsuranceOverview so the export matches the screen.
 */
export default function ClaimsTrend({ branchId, meta, state, set }) {
  const { metric, filters, breakdown, compare, levels, view } = state;
  const level = levels[levels.length - 1];
  const isList = level.granularity === "list";

  const query = { from: level.from, to: level.to, granularity: level.granularity, metric, breakdown, compare, filters, branchId };
  const series = useApi((signal) => fetchInsuranceSeries(query, { signal }), isList ? null : JSON.stringify(query));
  const data = series.data;

  const colorsFor = useStableColors(breakdown);
  const compareLabel = COMPARE_OPTIONS.find((o) => o.value === compare)?.label ?? "Previous period";
  const option = useMemo(() => {
    if (!data) return null;
    return trendOption({ data, view, colors: colorsFor(data.series.map((s) => s.key)), parentKey: level.parentKey, compareLabel });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, view]);

  const drillInto = (index) => {
    const bucket = data?.buckets[index];
    if (!bucket || (!data.drill_to && data.granularity !== "day")) return;
    set.levels((ls) => [...ls, drillLevel(bucket, data.granularity)]);
  };
  const setGranularity = (g) => set.levels((ls) => [...ls.slice(0, -1), { ...ls[ls.length - 1], granularity: g }]);

  const activeGranularity = isList ? "day" : (data?.granularity ?? level.granularity);
  const granularityOptions = GRANULARITY_OPTIONS.map((o) => {
    const tooMany = estimateBuckets(level.from, level.to, o.value) > (meta?.max_buckets ?? 400);
    return { ...o, disabled: isList || tooMany, title: tooMany ? "Too many points for this range" : undefined };
  });
  const metricInfo = meta?.metrics.find((m) => m.key === metric);
  const empty = data && data.summary.total === 0;

  return (
    <section className="panel appt" aria-labelledby="ins-trend-heading" id="ins-trend">
      <header className="panel__header">
        <div>
          <h2 id="ins-trend-heading" className="panel__title">Claims trend</h2>
          <p className="panel__subtitle">
            <MousePointerClick size={13} aria-hidden="true" /> Click a bar to drill down: year → month → week → day → claims
            {metricInfo && <span className="ins-date-note">· Dates: {metricInfo.date_label}</span>}
          </p>
        </div>
        <SegmentedControl ariaLabel="Chart view" options={VIEW_OPTIONS} value={view} onChange={set.view} size="sm" />
      </header>

      <div className="appt-toolbar">
        <label className="appt-field">
          <span>Show</span>
          <select value={metric} onChange={(e) => set.metric(e.target.value)} className="appt-select">
            {meta?.metrics.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
          </select>
        </label>
        <label className="appt-field">
          <span>Group by</span>
          <SegmentedControl ariaLabel="Group by" options={granularityOptions} value={activeGranularity}
                            onChange={setGranularity} size="sm" />
        </label>
        <label className="appt-field">
          <span>Break down by</span>
          <select value={breakdown} onChange={(e) => set.breakdown(e.target.value)} className="appt-select">
            <option value="">None</option>
            {meta?.breakdowns.map((b) => <option key={b.key} value={b.key}>{b.label}</option>)}
          </select>
        </label>
        <label className="appt-field">
          <span>Compare with</span>
          <select value={compare} onChange={(e) => set.compare(e.target.value)} className="appt-select">
            {COMPARE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
      </div>

      <AppointmentFilters meta={meta} value={filters} onChange={set.filters} />

      {!isList && <Summary data={data} compareLabel={compareLabel} />}
      <Crumbs levels={levels} onNavigate={(i) => set.levels((ls) => ls.slice(0, i + 1))} />

      <div className={`appt-body${series.loading && data ? " is-refreshing" : ""}`}>
        {series.loading && <div className="appt-progress" aria-hidden="true" />}
        {isList ? (
          <ClaimList key={JSON.stringify([level.from, level.to, filters, metric, branchId])}
                     from={level.from} to={level.to} filters={filters} metric={metric} branchId={branchId} />
        ) : series.error ? (
          <div className="appt-message is-error" role="alert">
            <AlertTriangle size={16} aria-hidden="true" /> {series.error.message}
            <button type="button" className="appt-retry" onClick={series.reload}>
              <RefreshCw size={13} aria-hidden="true" /> Retry
            </button>
          </div>
        ) : view === "table" && data ? (
          <TrendTable data={data} compareLabel={compareLabel} onRowClick={drillInto} />
        ) : (
          <div className="appt-chart" data-export="trend">
            <EChart option={option} height={CHART_HEIGHT}
                    onEvents={{ click: (p) => p.seriesId !== "previous" && drillInto(p.dataIndex) }}
                    ariaLabel="Claims trend" />
            {!data && <div className="appt-chart__placeholder">Loading chart…</div>}
            {empty && <div className="appt-chart__placeholder">Nothing matches these filters.</div>}
          </div>
        )}
      </div>
    </section>
  );
}
