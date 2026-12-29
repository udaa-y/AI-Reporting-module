import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle, ArrowDownRight, ArrowUpRight, ChevronDown, ChevronUp, FileBarChart, GitCompareArrows, Loader2,
  Minus, Play, RefreshCw, Sparkles, X,
} from "lucide-react";
import { useSearchParams } from "react-router-dom";

import { compareInsight, compareReport, fetchReports } from "../api/insurance.js";
import { useBranch } from "../branch/BranchContext.jsx";
import EChart from "../components/charts/EChart.jsx";
import { CHART_THEME as T } from "../components/charts/chartTheme.js";
import MultiSelect from "../components/common/MultiSelect.jsx";
import PageHero from "../components/layout/PageHero.jsx";
import { useApi } from "../hooks/useApi.js";
import { REPORT_VIEWS } from "../reports/index.js";
import { fmt, fmtShort } from "../sections/insurance/format.js";
import { parseISODate, toISODate } from "../utils/dateRanges.js";
import "../sections/appointments/AppointmentsSection.css";
import "../sections/insurance/Insurance.css";
import "../reports/Reports.css";
import "./HomePage.css";

const MAX_BRANCHES = 8;      // same limit as the backend (MAX_COMPARE_BRANCHES)

/**
 * Reports page: picks a report (?report=<key>, default the first one) and shows
 * its view from frontend/src/reports/. Each view draws its own hero and content.
 *
 * Compare Branches (shared by every report whose backend file has compare()):
 * the view gets `compare` = { button, panel(defaults) } — put `compare.button` next to
 * its main heading and `compare.panel({ from, to, params })` under it. Both are null
 * when the login may not compare (COMPARE_ROLES in the report's backend file).
 */
export default function ReportsPage() {
  const [search, setSearch] = useSearchParams();
  const [cmp, setCmp] = useState({ key: null, mode: "closed" });     // compare panel: closed | open | min
  const menu = useApi((signal) => fetchReports({ signal }), "reports");
  const reports = (menu.data?.reports ?? []).filter((r) => REPORT_VIEWS[r.key]);
  const report = reports.find((r) => r.key === search.get("report")) ?? reports[0];

  if (!report) {
    return (
      <div className="insurance-page">
        <PageHero module="Reports" title="Reports" />
        <div className="page-content">
          {menu.error ? (
            <div className="home-alert" role="alert">
              <AlertTriangle size={18} aria-hidden="true" />
              <span>{menu.error.message}</span>
              <button type="button" className="home-alert__retry" onClick={menu.reload}>
                <RefreshCw size={14} aria-hidden="true" /> Retry
              </button>
            </div>
          ) : (
            <section className="panel rep-empty">
              <FileBarChart size={22} aria-hidden="true" />
              {menu.loading ? "Loading reports…" : "No reports are available for your login."}
            </section>
          )}
        </div>
      </div>
    );
  }

   // Left-hand list of reports; the open report is highlighted.
  const sidebar = (
    <aside className="rep-sidenav" aria-label="Reports">
      <p className="rep-sidenav__title">Reports</p>
      <nav>
        {reports.map((r) => (
          <button
            key={r.key}
            type="button"
            className={`rep-sidenav__item${r.key === report.key ? " is-active" : ""}`}
            aria-current={r.key === report.key ? "page" : undefined}
            onClick={() => setSearch({ report: r.key })}
            title={r.description}
          >
            <FileBarChart size={16} aria-hidden="true" />
            <span>{r.title}</span>
          </button>
        ))}
      </nav>
    </aside>
  );

  const mode = cmp.key === report.key ? cmp.mode : "closed";
  const setMode = (m) => setCmp({ key: report.key, mode: m });
  const compare = report.can_compare ? {
    button: (
      <button type="button" className="ins-export__btn rep-compare-btn" aria-expanded={mode === "open"}
              onClick={() => setMode(mode === "open" ? "min" : "open")}>
        <GitCompareArrows size={15} aria-hidden="true" /> Compare Branches
        {mode === "open" ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
      </button>
    ),
    panel: (defaults) => mode !== "closed" && (
      <ComparePanel key={report.key} report={report} defaults={defaults} minimised={mode === "min"}
                    onMinimise={() => setMode(mode === "min" ? "open" : "min")} onClose={() => setMode("closed")} />
    ),
  } : null;

  const View = REPORT_VIEWS[report.key];
  return <View key={report.key} report={report} sidebar={sidebar} compare={compare} />;
}


// ── Compare Branches panel ────────────────────────────────────────────────────

/** The same number of days just before from..to. */
function periodBefore(from, to) {
  const a = parseISODate(from), b = parseISODate(to);
  const days = Math.round((b - a) / 86400000) + 1;
  const end = new Date(a); end.setDate(end.getDate() - 1);
  const start = new Date(end); start.setDate(start.getDate() - days + 1);
  return { from: toISODate(start), to: toISODate(end) };
}

function yearBefore(from, to) {
  const shift = (iso) => { const d = parseISODate(iso); d.setFullYear(d.getFullYear() - 1); return toISODate(d); };
  return { from: shift(from), to: shift(to) };
}

const validPeriod = (p) => p.from && p.to && p.from <= p.to;

function PeriodPicker({ label, value, onChange, children }) {
  return (
    <fieldset className="cmp-period">
      <legend>{label}</legend>
      <div className="cmp-period__dates">
        <input type="date" value={value.from} max={value.to || undefined} aria-label={`${label} from`}
               onChange={(e) => onChange({ ...value, from: e.target.value })} />
        <span aria-hidden="true">→</span>
        <input type="date" value={value.to} min={value.from || undefined} aria-label={`${label} to`}
               onChange={(e) => onChange({ ...value, to: e.target.value })} />
      </div>
      {children}
    </fieldset>
  );
}

/** ▲ / ▼ change; red when it moved the wrong way for this metric. */
function Change({ pct, better = "lower" }) {
  if (pct === null || pct === undefined) return <span className="cmp-change is-flat">new</span>;
  const dir = pct > 0 ? "up" : pct < 0 ? "down" : "flat";
  const Icon = { up: ArrowUpRight, down: ArrowDownRight, flat: Minus }[dir];
  const good = better === "lower" ? pct < 0 : pct > 0;
  return (
    <span className={`cmp-change is-${dir === "flat" ? "flat" : good ? "good" : "bad"}`}>
      <Icon size={12} aria-hidden="true" />{Math.abs(pct).toFixed(1)}%
    </span>
  );
}

/**
 * Drop-down panel: two periods + branches → per-branch table, line charts,
 * breakdown table, and AI findings. Stays mounted while minimised (results kept).
 */
function ComparePanel({ report, defaults, minimised, onMinimise, onClose }) {
  const { branches } = useBranch();
  const [current, setCurrent] = useState({ from: defaults.from, to: defaults.to });
  const [previous, setPrevious] = useState(() => periodBefore(defaults.from, defaults.to));
  const [picked, setPicked] = useState(() => branches.slice(0, MAX_BRANCHES).map((b) => b.id));
  const [request, setRequest] = useState(null);

  // The report's dates changed on the page → use them here too (not run until "Compare").
  useEffect(() => {
    if (!validPeriod(defaults)) return;
    setCurrent({ from: defaults.from, to: defaults.to });
    setPrevious(periodBefore(defaults.from, defaults.to));
  }, [defaults.from, defaults.to]);                 // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {                                  // branch list arrives after the panel opened
    if (!picked.length && branches.length) setPicked(branches.slice(0, MAX_BRANCHES).map((b) => b.id));
  }, [branches]);                                    // eslint-disable-line react-hooks/exhaustive-deps

  const ready = validPeriod(current) && validPeriod(previous) && picked.length > 0 && picked.length <= MAX_BRANCHES;
  const body = () => ({
    params: defaults.params ?? {},
    current: { from_date: current.from, to_date: current.to },
    previous: { from_date: previous.from, to_date: previous.to },
    branch_ids: branches.filter((b) => picked.includes(b.id)).map((b) => b.id),
  });
  const run = () => ready && setRequest(body());

  // First open: run with the defaults straight away.
  useEffect(() => { if (!request && ready) run(); }, [ready]);   // eslint-disable-line react-hooks/exhaustive-deps

  const key = request ? JSON.stringify(request) : null;
  const res = useApi((signal) => compareReport(report.key, request, { signal }), key);
  const data = res.data;
  const insight = useApi((signal) => compareInsight(report.key, request, { signal }),
                         key && res.data?.insight_available && !res.loading ? key : null);
  const stale = request && JSON.stringify(body()) !== key;

  // Colour follows the branch (its place in the full branch list), never its rank.
  const colorOf = useMemo(() => {
    const index = new Map(branches.map((b, i) => [b.id, i]));
    return (id) => T.categorical[(index.get(id) ?? 0) % T.categorical.length];
  }, [branches]);

  return (
    <section className="panel cmp-panel" aria-label="Compare branches">
      <header className="cmp-panel__head">
        <div>
          <h2 className="panel__title"><GitCompareArrows size={17} aria-hidden="true" /> Compare branches</h2>
          {data && <p className="panel__subtitle">{data.periods.current.label} vs {data.periods.previous.label}</p>}
        </div>
        <div className="cmp-panel__tools">
          <button type="button" className="rep-close" onClick={onMinimise} aria-label={minimised ? "Expand" : "Minimise"}
                  title={minimised ? "Expand" : "Minimise"}>
            {minimised ? <ChevronDown size={16} /> : <ChevronUp size={16} />}
          </button>
          <button type="button" className="rep-close" onClick={onClose} aria-label="Close comparison" title="Close">
            <X size={16} />
          </button>
        </div>
      </header>

      <div className="cmp-panel__body" hidden={minimised}>
        <div className="cmp-controls">
          <PeriodPicker label="This period" value={current} onChange={setCurrent} />
          <PeriodPicker label="Compare with" value={previous} onChange={setPrevious}>
            <div className="cmp-quick">
              <button type="button" onClick={() => validPeriod(current) && setPrevious(periodBefore(current.from, current.to))}>
                Period before
              </button>
              <button type="button" onClick={() => validPeriod(current) && setPrevious(yearBefore(current.from, current.to))}>
                Year before
              </button>
            </div>
          </PeriodPicker>
          <div className="cmp-branches">
            <MultiSelect label="Branches" value={picked} onChange={setPicked}
                         options={branches.map((b) => ({ value: b.id, label: b.name }))} />
            {picked.length > MAX_BRANCHES && <span className="cmp-warn">Pick up to {MAX_BRANCHES}</span>}
          </div>
          <button type="button" className="cmp-run" onClick={run} disabled={!ready || (res.loading && !stale)}>
            {res.loading ? <Loader2 size={15} className="ins-spin" /> : <Play size={15} />}
            {stale ? "Compare" : res.loading ? "Comparing…" : "Compare"}
          </button>
        </div>

        {res.error && (
          <div className="appt-message is-error" role="alert">
            <AlertTriangle size={16} aria-hidden="true" /> {res.error.message}
            <button type="button" className="appt-retry" onClick={res.reload}><RefreshCw size={13} /> Retry</button>
          </div>
        )}
        {!data && !res.error && <div className="cmp-loading">Running the report for both periods…</div>}

        {data && (
          <div className={res.loading ? "is-refreshing" : undefined}>
            <Insight res={insight} available={data.insight_available} />
            <MetricsTable data={data} colorOf={colorOf} />
            <div className="cmp-charts">
              {data.charts.map((c) => (
                <div key={c.key} className="cmp-chart">
                  <h3>{c.title}</h3>
                  <p>{c.subtitle}</p>
                  <EChart option={lineOption(c, colorOf)} height={280} ariaLabel={c.title} />
                </div>
              ))}
            </div>
            <BreakdownTable data={data} colorOf={colorOf} />
          </div>
        )}
      </div>
    </section>
  );
}

function MetricsTable({ data, colorOf }) {
  return (
    <div className="appt-table-wrap cmp-table">
      <table className="data-table">
        <thead>
          <tr>
            <th>Branch</th>
            {data.metrics.map((m) => <th key={m.key} className="num" title={m.hint}>{m.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {data.branches.map((b) => (
            <tr key={b.id}>
              <td className="strong"><i className="rep-swatch" style={{ background: colorOf(b.id) }} /> {b.name}</td>
              {data.metrics.map((m) => (
                <td key={m.key} className="num">
                  <div className="cmp-cell">
                    <strong>{fmt(b.current[m.key], m.format)}</strong>
                    <span className="cmp-before">was {fmt(b.previous[m.key], m.format)}</span>
                    <Change pct={b.change[m.key]} better={m.better} />
                  </div>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function BreakdownTable({ data, colorOf }) {
  const bd = data.breakdown;
  if (!bd?.rows.length) return null;
  return (
    <div className="cmp-breakdown">
      <h3>{bd.title}</h3>
      <p>{bd.subtitle}</p>
      <div className="appt-table-wrap cmp-table">
        <table className="data-table">
          <thead>
            <tr>
              <th>Insurance company</th>
              {data.branches.map((b) => (
                <th key={b.id} className="num"><i className="rep-swatch" style={{ background: colorOf(b.id) }} /> {b.name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {bd.rows.map((r) => (
              <tr key={r.label}>
                <td className="strong">{r.label}</td>
                {data.branches.map((b) => {
                  const c = r.cells[String(b.id)];
                  return (
                    <td key={b.id} className="num">
                      {c.current || c.previous ? (
                        <div className="cmp-cell">
                          <strong>{fmt(c.current, bd.format)}</strong>
                          <Change pct={c.change} />
                        </div>
                      ) : "—"}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** AI write-up: headline, "- " bullets, "Action:" line. */
function Insight({ res, available }) {
  if (!available) {
    return <div className="cmp-insight is-muted"><Sparkles size={15} /> AI findings are off (no OpenAI key set).</div>;
  }
  if (res.error) {
    return (
      <div className="cmp-insight is-muted" role="alert">
        <Sparkles size={15} /> {res.error.message}
        <button type="button" className="appt-retry" onClick={res.reload}><RefreshCw size={13} /> Retry</button>
      </div>
    );
  }
  if (!res.data || res.loading) {
    return <div className="cmp-insight is-loading"><Loader2 size={15} className="ins-spin" /> Writing AI findings…</div>;
  }
  const lines = res.data.text.split("\n").map((l) => l.trim()).filter(Boolean);
  const bullets = lines.filter((l) => /^[-•*]\s/.test(l)).map((l) => l.replace(/^[-•*]\s+/, ""));
  const action = lines.find((l) => /^action:/i.test(l));
  const rest = lines.filter((l) => !/^[-•*]\s/.test(l) && l !== action);
  return (
    <div className="cmp-insight">
      <p className="cmp-insight__label"><Sparkles size={14} aria-hidden="true" /> AI findings</p>
      {rest.map((l, i) => <p key={i} className="cmp-insight__headline">{l}</p>)}
      {bullets.length > 0 && <ul>{bullets.map((b, i) => <li key={i}>{b}</li>)}</ul>}
      {action && <p className="cmp-insight__action">{action}</p>}
      <p className="cmp-insight__meta">
        Generated by {res.data.model}{res.data.cached ? " · reused (no new tokens)" : ""} · based on the figures below
      </p>
    </div>
  );
}

const escapeHtml = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

/** One line chart; series with the same branch share its colour (dashed = compare period). */
function lineOption(chart, colorOf) {
  return {
    textStyle: { fontFamily: T.font },
    grid: { left: 8, right: 24, top: 40, bottom: 8, containLabel: true },
    legend: {
      top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 4, textStyle: { color: T.textMuted },
      data: [...new Set(chart.series.map((s) => s.name))],
    },
    tooltip: {
      trigger: "axis", backgroundColor: T.surface, borderColor: T.grid, borderWidth: 1, padding: [10, 12],
      textStyle: { color: T.text, fontSize: 12 },
      extraCssText: "box-shadow:0 8px 24px rgba(11,46,89,.12);border-radius:10px;",
      formatter: (items) => `<b>${items[0].axisValueLabel}</b>` + items.map((i) =>
        `<div style="display:flex;justify-content:space-between;gap:16px">` +
        `<span>${i.marker}${escapeHtml(i.seriesName)}${i.seriesId.endsWith("prev") ? " <span style=\"color:#8a9bb3\">(compare)</span>" : ""}</span>` +
        `<b>${fmt(i.value, chart.format)}</b></div>`).join(""),
    },
    xAxis: {
      type: "category", data: chart.categories, boundaryGap: chart.categories.length < 3,
      axisTick: { show: false }, axisLine: { lineStyle: { color: T.grid } }, axisLabel: { color: T.textMuted },
    },
    yAxis: {
      type: "value", axisLabel: { color: T.axis, formatter: (v) => fmtShort(v, chart.format) },
      splitLine: { lineStyle: { color: T.grid } },
    },
    series: chart.series.map((s) => ({
      id: `${s.group}-${s.dashed ? "prev" : "cur"}`,
      name: s.name,
      type: "line",
      data: s.data,
      symbol: "circle",
      symbolSize: s.dashed ? 6 : 8,
      color: colorOf(s.group),
      lineStyle: { width: 2, type: s.dashed ? "dashed" : "solid", opacity: s.dashed ? 0.6 : 1 },
      itemStyle: { opacity: s.dashed ? 0.6 : 1, borderColor: T.surface, borderWidth: 2 },
      emphasis: { focus: "series" },
    })),
  };
}
