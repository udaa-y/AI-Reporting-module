import { Fragment, useMemo, useRef, useState } from "react";
import {
  AlertTriangle, CalendarClock, ChevronDown, ChevronLeft, ChevronRight, List, RefreshCw, X,
} from "lucide-react";

import { downloadReport, runReport } from "../api/insurance.js";
import { useBranch } from "../branch/BranchContext.jsx";
import EChart from "../components/charts/EChart.jsx";
import { CHART_THEME as T } from "../components/charts/chartTheme.js";
import DateRangeFilter from "../components/filters/DateRangeFilter.jsx";
import PageHero from "../components/layout/PageHero.jsx";
import { useApi } from "../hooks/useApi.js";
import ExportMenu, { chartImages } from "../sections/insurance/ExportMenu.jsx";
import { fmt, fmtShort } from "../sections/insurance/format.js";
import { formatDate, formatRange } from "../utils/format.js";
import { rangeForPreset } from "../utils/dateRanges.js";

/**
 * Ageing report — PENDING insurance claims (backend: app/report_controller/ageing.py,
 * SP dbo.SP_Ageing_Report_V2).
 *   Level 1  insurance companies: pending claims, total, Within 30 / Over 30 / 60 / 90 / 120
 *   Level 2  click a company → its networks drop down (when the company has network data)
 *   Level 3  "Claims" on a company or network → its claim lines (oldest first)
 */

// Age buckets: one hue, light (recent) → dark (oldest).
const BUCKET_COLORS = {
  within_30: "#9fd2fa", over_30: "#4fa8ee", over_60: "#2f7fd0", over_90: "#1a57a0", over_120: "#0b2e59",
};
const CHART_TOP = 10;
const PAGE_SIZE = 25;

export default function AgeingReport({ report, sidebar, compare }) {
  const rootRef = useRef(null);
  const claimsRef = useRef(null);
  const { branchId, current } = useBranch();
  const branchLabel = branchId === null ? "All branches" : current?.name ?? "Your branch";

  const [range, setRange] = useState(() => rangeForPreset("12m"));
  const [asOf, setAsOf] = useState("");                  // "" = today
  const [expanded, setExpanded] = useState(() => new Set());
  const [open, setOpen] = useState(null);                // { company, network? } whose claims are listed
  const [page, setPage] = useState(1);

  const params = { from_date: range.from, to_date: range.to, as_of: asOf || null, branch_id: branchId };
  const paramsKey = JSON.stringify(params);
  const valid = range.from && range.to && range.from <= range.to;

  const summary = useApi((signal) => runReport(report.key, { params }, { signal }), valid ? paramsKey : null);
  const claims = useApi(
    (signal) => runReport(report.key, { params, drill: open, page, pageSize: PAGE_SIZE }, { signal }),
    valid && open ? JSON.stringify([paramsKey, open, page]) : null
  );
  const data = summary.data;

  // New filters → start from the company list again.
  const [lastKey, setLastKey] = useState(paramsKey);
  if (lastKey !== paramsKey) {
    setLastKey(paramsKey);
    setExpanded(new Set());
    setOpen(null);
    setPage(1);
  }

  const toggle = (company) =>
    setExpanded((s) => {
      const next = new Set(s);
      next.has(company) ? next.delete(company) : next.add(company);
      return next;
    });

  const showClaims = (drill) => {
    setOpen(drill);
    setPage(1);
    setTimeout(() => claimsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
  };

  // Chart click: drop down the company's networks, or list its claims if it has none.
  const openCompany = (name) => {
    const co = data?.companies.find((c) => c.company === name);
    if (!co) return;
    if (co.has_networks) setExpanded((s) => new Set(s).add(name));
    else showClaims({ company: name });
  };

  const option = useMemo(() => (data?.companies.length ? chartOption(data) : null), [data]);

  const exportReport = (format) =>
    downloadReport(report.key, format, {
      params, drill: open || {}, branch_label: branchLabel, images: chartImages(rootRef.current),
    });

  const asOfText = asOf ? formatDate(asOf) : "today";

  return (
    <div className="insurance-page rep-page" ref={rootRef}>
      <PageHero module="Reports" title={report.title}
                subtitle={`Pending claims first submitted ${formatRange(range.from, range.to)} · aged as of ${asOfText}`}>
        <div className="rep-hero-controls">
          
          
          <DateRangeFilter value={range} onChange={setRange} />
          <label className="rep-asof" title="Claims are aged on this date (empty = today)">
            <CalendarClock size={16} aria-hidden="true" />
            <span>As of</span>
            <input type="date" value={asOf} min={range.from} onChange={(e) => setAsOf(e.target.value)} />
            {asOf && (
              <button type="button" onClick={() => setAsOf("")} aria-label="Age as of today">
                <X size={14} />
              </button>
            )}
          </label>
        </div>
      </PageHero>

      <div className="page-content rep-content">
        {sidebar}
       <div className="rep-main">
        <div className="section-heading">
          <div className="rep-heading">
            <h2>Pending claims by age</h2>
            {compare?.button}
          </div>
          <ExportMenu onExport={exportReport} />
        </div>
        {compare?.panel({ from: range.from, to: range.to })}

        {summary.error && (
          <div className="home-alert" role="alert">
            <AlertTriangle size={18} aria-hidden="true" />
            <span>{summary.error.message}</span>
            <button type="button" className="home-alert__retry" onClick={summary.reload}>
              <RefreshCw size={14} aria-hidden="true" /> Retry
            </button>
          </div>
        )}

        <div className={summary.loading && data ? "is-refreshing" : undefined}>
          <AgeTiles data={data} />

          <section className="panel rep-panel">
            <header className="panel__header">
              <div>
                <h2 className="panel__title">Pending amount by insurance company</h2>
                <p className="panel__subtitle">
                  Top {CHART_TOP} companies by pending amount · click a bar to open the company below
                </p>
              </div>
            </header>
            <div className="ins-chart" data-export="ageing">
              <EChart
                option={option}
                height={Math.max(180, Math.min(data?.companies.length ?? 0, CHART_TOP) * 34 + 70)}
                onEvents={{ click: (p) => openCompany(p.name) }}
                ariaLabel="Pending amount by insurance company and age"
              />
              {!data && !summary.error && <div className="appt-chart__placeholder">Running the ageing report…</div>}
              {data && !data.companies.length && (
                <div className="appt-chart__placeholder">No pending claims for these dates.</div>
              )}
            </div>

            {data && data.companies.length > 0 && (
              <CompanyTable data={data} expanded={expanded} open={open} onToggle={toggle} onClaims={showClaims} />
            )}
          </section>

          {open && (
            <section className="panel rep-panel" ref={claimsRef}>
              <ClaimLines drill={open} res={claims} page={page} setPage={setPage} onClose={() => setOpen(null)} />
            </section>
          )}
        </div>
        </div>
      </div>
    </div>
  );
}

/** Totals strip: pending claims, total pending and each age bucket. */
function AgeTiles({ data }) {
  const t = data?.totals;
  const tiles = [
    { key: "claims", label: "Pending claims", value: fmt(t?.claims, "number") },
    { key: "total", label: "Total pending", value: fmt(t?.total, "currency") },
    ...(data?.buckets ?? []).map((b) => ({
      key: b.key, label: b.label, hint: b.days, value: fmt(t?.[b.key], "currency"), color: BUCKET_COLORS[b.key],
      share: t?.total ? (t[b.key] / t.total) * 100 : null,
    })),
  ];
  return (
    <div className="rep-tiles" aria-busy={!data}>
      {tiles.map((x) => (
        <article key={x.key} className="rep-tile" title={x.hint}>
          <span className="rep-tile__label">
            {x.color && <i className="rep-swatch" style={{ background: x.color }} aria-hidden="true" />}
            {x.label}
          </span>
          <strong className="rep-tile__value">{data ? x.value : "…"}</strong>
          {x.hint && <span className="rep-tile__hint">{x.hint}{x.share != null && ` · ${x.share.toFixed(1)}%`}</span>}
        </article>
      ))}
    </div>
  );
}

/** Companies, with their networks dropping down under them. */
function CompanyTable({ data, expanded, open, onToggle, onClaims }) {
  const cols = data.columns;
  const isOpen = (company, network) => open?.company === company && (open?.network ?? null) === (network ?? null);
  const cells = (row) => cols.map((c) => (
    <td key={c.key} className={`num${c.key === "total" ? " strong" : ""}`} title={c.hint}>{fmt(row[c.key], c.format)}</td>
  ));
  const claimsButton = (drill, label) => (
    <button type="button" className="rep-link" onClick={(e) => { e.stopPropagation(); onClaims(drill); }}
             aria-label={label} title="Show claims">
      <List size={14} aria-hidden="true" />
    </button>
  );

  return (
    <div className="appt-table-wrap rep-table rep-table--full">
      <table className="data-table">
        <thead>
          <tr>
            <th>Insurance company / Network</th>
            {cols.map((c) => <th key={c.key} className="num" title={c.hint}>{c.label}</th>)}
            <th aria-label="Claims" />
          </tr>
        </thead>
        <tbody>
          {data.companies.map((co) => {
            const isExpanded = expanded.has(co.company);
            return (
              <Fragment key={co.company}>
                <tr
                  className={`rep-company is-clickable${isOpen(co.company) ? " is-selected" : ""}`}
                  onClick={() => (co.has_networks ? onToggle(co.company) : onClaims({ company: co.company }))}
                  aria-expanded={co.has_networks ? isExpanded : undefined}
                >
                  <td className="strong">
                    <span className="rep-caret" aria-hidden="true">
                      {co.has_networks ? (isExpanded ? <ChevronDown size={15} /> : <ChevronRight size={15} />) : null}
                    </span>
                    {co.company}
                    {co.has_networks && <span className="rep-count">{co.networks.length} network{co.networks.length > 1 ? "s" : ""}</span>}
                  </td>
                  {cells(co)}
                  <td>{claimsButton({ company: co.company }, `Claims of ${co.company}`)}</td>
                </tr>
                {isExpanded && co.networks.map((n) => (
                  <tr key={n.network}
                      className={`rep-network is-clickable${isOpen(co.company, n.network) ? " is-selected" : ""}`}
                      onClick={() => onClaims({ company: co.company, network: n.network })}>
                    <td>{n.network}</td>
                    {cells(n)}
                    <td>{claimsButton({ company: co.company, network: n.network }, `Claims of ${co.company} ${n.network}`)}</td>
                  </tr>
                ))}
              </Fragment>
            );
          })}
        </tbody>
        <tfoot>
          <tr>
            <td className="strong">Total · {data.companies.length} compan{data.companies.length > 1 ? "ies" : "y"}</td>
            {cols.map((c) => <td key={c.key} className="num strong">{fmt(data.totals[c.key], c.format)}</td>)}
            <td />
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

/** Claim lines of one company (or one network of it). */
function ClaimLines({ drill, res, page, setPage, onClose }) {
  const d = res.data;
  const title = [drill.company, drill.network].filter(Boolean).join(" › ");
  const pages = d ? Math.max(1, Math.ceil(d.total_rows / d.page_size)) : 1;
  // The company (and network) are in the title, so their columns are left out here.
  const columns = (d?.columns ?? []).filter((c) => !(c.key === "company" || (c.key === "network" && drill.network)));
  const show = (c, v) => (c.format === "date" ? (v ? formatDate(String(v).slice(0, 10)) : "—") : fmt(v, c.format));

  return (
    <>
      <header className="panel__header">
        <div>
          <h2 className="panel__title">Pending claims — {title}</h2>
          <p className="panel__subtitle">
            {d ? `${d.total_rows.toLocaleString()} claims · pending ${fmt(d.totals.pending, "currency")} · oldest first` : "Loading…"}
          </p>
        </div>
        <button type="button" className="rep-close" onClick={onClose} aria-label="Close claim lines">
          <X size={16} />
        </button>
      </header>
      {res.error ? (
        <div className="appt-message is-error" role="alert">
          <AlertTriangle size={16} aria-hidden="true" /> {res.error.message}
          <button type="button" className="appt-retry" onClick={res.reload}><RefreshCw size={13} /> Retry</button>
        </div>
      ) : d && (
        <div className={res.loading ? "is-refreshing" : undefined}>
          <div className="appt-table-wrap rep-table">
            <table className="data-table">
              <thead>
                <tr>{columns.map((c) => <th key={c.key} className={c.format === "text" ? undefined : "num"}>{c.label}</th>)}</tr>
              </thead>
              <tbody>
                {d.rows.map((r) => (
                  <tr key={r.claim_id}>
                    {columns.map((c) => (
                      <td key={c.key} className={c.format === "text" ? ({ claim_id: "strong", services: "rep-wrap" }[c.key])
                        : `num${c.key === "pending" ? " strong" : ""}`}>
                        {show(c, r[c.key])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="appt-pager">
            <span>
              {((page - 1) * d.page_size + 1).toLocaleString()}–
              {Math.min(page * d.page_size, d.total_rows).toLocaleString()} of {d.total_rows.toLocaleString()}
            </span>
            <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page">
              <ChevronLeft size={16} />
            </button>
            <button type="button" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label="Next page">
              <ChevronRight size={16} />
            </button>
          </div>
        </div>
      )}
    </>
  );
}

/** Stacked horizontal bars: top companies, one segment per age bucket. */
function chartOption(data) {
  const top = data.companies.slice(0, CHART_TOP);
  const names = top.map((c) => c.company);
  return {
    textStyle: { fontFamily: T.font },
    grid: { left: 8, right: 24, top: 36, bottom: 8, containLabel: true },
    legend: { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 12, textStyle: { color: T.textMuted } },
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow", shadowStyle: { color: "rgba(47,143,224,0.06)" } },
      backgroundColor: T.surface, borderColor: T.grid, borderWidth: 1, padding: [10, 12],
      textStyle: { color: T.text, fontSize: 12 },
      extraCssText: "box-shadow:0 8px 24px rgba(11,46,89,.12);border-radius:10px;",
      formatter: (items) => {
        const co = top[items[0].dataIndex];
        const lines = data.buckets.map((b) =>
          `<div style="display:flex;justify-content:space-between;gap:18px"><span>` +
          `<i style="display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:6px;background:${BUCKET_COLORS[b.key]}"></i>` +
          `${b.label} <span style="color:${T.textMuted}">${b.days}</span></span><b>${fmt(co[b.key], "currency")}</b></div>`).join("");
        return `<div style="font-weight:700;margin-bottom:6px">${escapeHtml(co.company)}</div>${lines}` +
          `<div style="display:flex;justify-content:space-between;gap:18px;margin-top:6px;border-top:1px solid ${T.grid};padding-top:6px">` +
          `<span>Total · ${fmt(co.claims, "number")} claims</span><b>${fmt(co.total, "currency")}</b></div>`;
      },
    },
    xAxis: {
      type: "value",
      axisLabel: { color: T.axis, formatter: (v) => fmtShort(v, "currency") },
      splitLine: { lineStyle: { color: T.grid } },
    },
    yAxis: {
      type: "category", data: names, inverse: true,
      axisTick: { show: false }, axisLine: { lineStyle: { color: T.grid } },
      axisLabel: { color: T.text, width: 180, overflow: "truncate" },
    },
    series: data.buckets.map((b) => ({
      id: b.key,
      name: b.label,
      type: "bar",
      stack: "age",
      barMaxWidth: 20,
      itemStyle: { color: BUCKET_COLORS[b.key], borderColor: T.surface, borderWidth: 1 },
      emphasis: { focus: "series" },
      data: top.map((c) => c[b.key]),
    })),
  };
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}
