import { CHART_THEME as T } from "../../components/charts/chartTheme.js";
import { fmt, fmtShort } from "./format.js";

// Claim status colours (fixed meaning: green paid, amber partly paid, red rejected, grey waiting).
export const STATUS_COLORS = { accepted: "#1baf7a", partial: "#eda100", rejected: "#c2352b", pending: "#8a9bb3" };
const AMOUNT_COLORS = {
  billed_amount: "#123f75", claimed_amount: "#2f8fe0", received_amount: "#1baf7a",
  denied_amount: "#c2352b", outstanding_amount: "#eda100",
};

const TOOLTIP = {
  backgroundColor: T.surface,
  borderColor: T.grid,
  borderWidth: 1,
  padding: [10, 12],
  textStyle: { color: T.text, fontSize: 12 },
  extraCssText: "box-shadow:0 8px 24px rgba(11,46,89,.12);border-radius:10px;",
};

function escapeHtml(text) {
  return String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

function growthHtml(current, previous, better) {
  if (previous == null || previous === 0) return "";
  const pct = ((current - previous) / previous) * 100;
  const good = better === "lower" ? pct < 0 : pct > 0;
  const color = pct === 0 ? T.textMuted : good ? "#13865b" : "#c2352b";
  return `<span style="color:${color};font-weight:600">${pct > 0 ? "+" : ""}${pct.toFixed(1)}%</span>`;
}

/** Trend chart: bars / line, optional breakdown, dashed comparison line, drill-down morphing. */
export function trendOption({ data, view, colors, parentKey, compareLabel }) {
  const { format, label: metricLabel, better } = data.metric;
  const labels = data.buckets.map((b) => b.label);
  const stacked = data.series.length > 1;
  const many = labels.length > 31;

  const series = data.series.map((s, idx) => {
    const color = stacked ? colors[s.key] : T.primary;
    const common = {
      id: stacked ? `cat:${s.key}` : "metric",
      name: s.name,
      data: s.data.map((v, i) => ({
        value: v,
        groupId: data.buckets[i].key,
        itemStyle: data.buckets[i].partial ? { opacity: 0.45 } : undefined,
      })),
      dataGroupId: parentKey ?? undefined,
      universalTransition: { enabled: true, divideShape: "clone" },
      emphasis: { focus: stacked ? "series" : "none" },
      animationDelay: (i) => Math.min(i * 18, 450),
    };
    if (view === "line") {
      return {
        ...common,
        type: "line",
        stack: stacked ? "total" : undefined,
        smooth: 0.25,
        showSymbol: !stacked && labels.length <= 31,
        symbolSize: 8,
        lineStyle: { width: stacked ? 1 : 2, color: stacked ? T.surface : color },
        itemStyle: { color, borderColor: T.surface, borderWidth: 2 },
        areaStyle: stacked
          ? { color, opacity: 0.9 }
          : { color: { type: "linear", x: 0, y: 0, x2: 0, y2: 1, colorStops: [
              { offset: 0, color: "rgba(47, 143, 224, 0.28)" }, { offset: 1, color: "rgba(47, 143, 224, 0.02)" }] } },
      };
    }
    return {
      ...common,
      type: "bar",
      stack: stacked ? "total" : undefined,
      barMaxWidth: 44,
      barCategoryGap: "28%",
      itemStyle: {
        color,
        borderRadius: !stacked || idx === data.series.length - 1 ? [4, 4, 0, 0] : 0,
        borderColor: stacked ? T.surface : undefined,
        borderWidth: stacked ? 1 : 0,
      },
      emphasis: { ...common.emphasis, itemStyle: stacked ? undefined : { color: T.primaryDark } },
    };
  });

  if (data.previous) {
    series.push({
      id: "previous", name: compareLabel, type: "line", data: data.previous, symbol: "none", smooth: 0.25, z: 1,
      lineStyle: { width: 2, type: [6, 4], color: T.previous }, itemStyle: { color: T.previous },
      emphasis: { disabled: true }, animationDuration: 900,
    });
  }

  const tooltipFormatter = (params) => {
    const list = Array.isArray(params) ? params : [params];
    const i = list[0]?.dataIndex ?? 0;
    const bucket = data.buckets[i];
    const total = data.totals[i];
    const prev = data.previous?.[i];
    const row = (marker, name, value) =>
      `<div style="display:flex;justify-content:space-between;gap:24px;margin-top:4px">` +
      `<span>${marker}${escapeHtml(name)}</span><b style="color:${T.text}">${fmt(value, format)}</b></div>`;
    let html = `<div style="font-weight:600;color:${T.text};margin-bottom:4px">${escapeHtml(bucket.label)}` +
      `${bucket.partial ? ` <span style="color:${T.textMuted};font-weight:400">(partial)</span>` : ""}</div>`;
    const parts = list.filter((p) => p.seriesId !== "previous");
    if (stacked) {
      parts.filter((p) => p.value).forEach((p) => (html += row(p.marker, p.seriesName, p.value)));
      html += `<div style="border-top:1px solid ${T.grid};margin-top:6px"></div>` + row("", "Total", total);
    } else {
      html += row(parts[0]?.marker ?? "", metricLabel, total);
    }
    if (prev != null) {
      const label = bucket.previous_label ? `${compareLabel} (${bucket.previous_label})` : compareLabel;
      html += `<div style="margin-top:6px;color:${T.textMuted}">${escapeHtml(label)}: ` +
        `<b style="color:${T.text}">${fmt(prev, format)}</b> ${growthHtml(total, prev, better)}</div>`;
    }
    if (data.drill_to || data.granularity === "day") {
      html += `<div style="margin-top:6px;color:${T.primary};font-size:11px">Click to ${
        data.drill_to ? `see by ${data.drill_to}` : "list the claims"}</div>`;
    }
    return `<div style="font-family:${T.font};font-size:12px;color:${T.textMuted};min-width:190px">${html}</div>`;
  };

  return {
    animationDuration: 650,
    animationEasing: "cubicOut",
    animationDurationUpdate: 550,
    animationEasingUpdate: "cubicInOut",
    textStyle: { fontFamily: T.font },
    grid: { left: 8, right: 12, top: 44, bottom: many ? 56 : 12, containLabel: true },
    legend: {
      show: series.length > 1, data: series.map((s) => s.name), type: "scroll", top: 0, left: 0,
      itemWidth: 12, itemHeight: 12, itemGap: 16, icon: "roundRect", textStyle: { color: T.textMuted, fontSize: 12 },
    },
    tooltip: {
      ...TOOLTIP,
      trigger: "axis",
      axisPointer: { type: view === "line" ? "line" : "shadow", shadowStyle: { color: "rgba(47, 143, 224, 0.06)" },
        lineStyle: { color: T.axis, type: "dashed" } },
      formatter: tooltipFormatter,
    },
    xAxis: {
      type: "category", data: labels, boundaryGap: view !== "line",
      axisLine: { lineStyle: { color: T.grid } }, axisTick: { show: false },
      axisLabel: { color: T.textMuted, fontSize: 11, hideOverlap: true, margin: 12,
        alignMinLabel: view === "line" ? "left" : undefined, alignMaxLabel: view === "line" ? "right" : undefined },
    },
    yAxis: {
      type: "value",
      minInterval: format === "currency" ? undefined : 1,
      axisLabel: { color: T.textMuted, fontSize: 11, formatter: (v) => fmtShort(v, format) },
      splitLine: { lineStyle: { color: T.grid, type: "dashed" } },
    },
    dataZoom: many
      ? [{ type: "inside", throttle: 50 }, {
          type: "slider", height: 22, bottom: 8, borderColor: T.grid, fillerColor: "rgba(47, 143, 224, 0.12)",
          handleStyle: { color: T.surface, borderColor: T.primary },
          dataBackground: { lineStyle: { color: T.axis }, areaStyle: { color: T.grid } },
          textStyle: { color: T.textMuted, fontSize: 10 } }]
      : [],
    series,
  };
}

/** Claim status donut: accepted / partly paid / rejected (remitted in the period) + pending. */
export function statusOption(status) {
  const total = status.reduce((s, x) => s + (x.value || 0), 0);
  return {
    textStyle: { fontFamily: T.font },
    tooltip: {
      ...TOOLTIP, trigger: "item",
      formatter: (p) => `<b>${escapeHtml(p.name)}</b><br/>${fmt(p.value, "number")} claims · ${p.percent}%`,
    },
    legend: {
      data: status.map((s) => s.label),
      orient: "vertical", right: 0, top: "middle", icon: "circle", itemWidth: 10, itemHeight: 10, itemGap: 14,
      textStyle: { color: T.text, fontSize: 12, rich: { v: { color: T.textMuted, padding: [0, 0, 0, 6] } } },
      formatter: (name) => {
        const item = status.find((s) => s.label === name);
        const share = total ? ((item.value / total) * 100).toFixed(1) : "0.0";
        return `${name}{v|${fmt(item.value, "number")} · ${share}%}`;
      },
    },
    series: [{
      type: "pie", radius: ["58%", "82%"], center: ["30%", "50%"], avoidLabelOverlap: true,
      itemStyle: { borderColor: T.surface, borderWidth: 3, borderRadius: 4 },
      label: { show: false },
      emphasis: { scale: true, scaleSize: 5 },
      animationType: "scale", animationDuration: 700,
      data: status.map((s) => ({ name: s.label, value: s.value, itemStyle: { color: STATUS_COLORS[s.key] } })),
    }, {
      // Centre total (an invisible pie with a centred label; no extra ECharts component needed).
      type: "pie", radius: [0, "50%"], center: ["30%", "50%"], silent: true, tooltip: { show: false },
      itemStyle: { color: "transparent" }, labelLine: { show: false }, animation: false,
      label: {
        show: true, position: "center", formatter: () => `{n|${fmt(total, "number")}}\n{t|claims}`,
        rich: { n: { color: T.text, fontSize: 22, fontWeight: 700, lineHeight: 28 }, t: { color: T.textMuted, fontSize: 11 } },
      },
      data: [{ value: 1, name: "" }],
    }],
  };
}

/** Amount flow: billed → claimed → received / denied / outstanding (AED). */
export function amountsOption(amounts) {
  const rows = [...amounts].reverse();          // first item on top
  return {
    textStyle: { fontFamily: T.font },
    grid: { left: 8, right: 96, top: 6, bottom: 6, containLabel: true },
    tooltip: { ...TOOLTIP, trigger: "item", formatter: (p) => `<b>${escapeHtml(p.name)}</b><br/>${fmt(p.value, "currency")}` },
    xAxis: { type: "value", show: false },
    yAxis: {
      type: "category", data: rows.map((a) => a.label), axisTick: { show: false }, axisLine: { show: false },
      axisLabel: { color: T.text, fontSize: 12, fontWeight: 500 },
    },
    series: [{
      type: "bar", barWidth: 18, animationDuration: 700,
      data: rows.map((a) => ({ value: a.value, itemStyle: { color: AMOUNT_COLORS[a.key], borderRadius: [0, 4, 4, 0] } })),
      label: { show: true, position: "right", color: T.text, fontSize: 11, fontWeight: 600,
        formatter: (p) => fmtShort(p.value, "currency") },
      showBackground: true, backgroundStyle: { color: "#f3f6fa", borderRadius: [0, 4, 4, 0] },
    }],
  };
}

/** Insurance companies ranked by one column (horizontal bars). */
export function companiesOption(rows, column, selected) {
  const top = rows.filter((r) => r[column.key] != null).slice(0, 12).reverse();
  return {
    textStyle: { fontFamily: T.font },
    animationDurationUpdate: 500,
    grid: { left: 8, right: 84, top: 6, bottom: 6, containLabel: true },
    tooltip: {
      ...TOOLTIP, trigger: "item",
      formatter: (p) => `<b>${escapeHtml(p.name)}</b><br/>${escapeHtml(column.label)}: ${fmt(p.value, column.format)}` +
        `<div style="margin-top:6px;color:${T.primary};font-size:11px">Click to filter the trend chart</div>`,
    },
    xAxis: { type: "value", show: false, max: column.format === "percent" ? 100 : undefined },
    yAxis: {
      type: "category", data: top.map((r) => r.company), axisTick: { show: false }, axisLine: { show: false },
      axisLabel: { color: T.text, fontSize: 12, width: 160, overflow: "truncate" },
    },
    series: [{
      id: "companies", type: "bar", barWidth: 16,
      data: top.map((r) => ({
        value: r[column.key],
        companyId: r.company_id,
        itemStyle: {
          color: selected.length && !selected.includes(r.company_id) ? "#c9d6e6" : T.primary,
          borderRadius: [0, 4, 4, 0],
        },
      })),
      label: { show: true, position: "right", color: T.text, fontSize: 11, fontWeight: 600,
        formatter: (p) => fmtShort(p.value, column.format) },
      showBackground: true, backgroundStyle: { color: "#f3f6fa", borderRadius: [0, 4, 4, 0] },
    }],
  };
}
