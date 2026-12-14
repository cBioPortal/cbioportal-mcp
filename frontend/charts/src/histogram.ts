/**
 * cBioPortal MCP — histogram (renders `histogram_chart` and `mutation_allele_frequency`).
 *
 * Data contract (structuredContent):
 *   { kind:"histogram", title?, subtitle?, x_label?, y_label?,
 *     bins:[{start, end, count}],
 *     stats?: {n, mean, sd, min, q1, median, q3, max},
 *     reference_lines?: [{label, value}],
 *     groups?: [{name, n, mean, median, q1, q3, ...}],   // per-group summaries
 *     counts?: {...}, warnings?, notes?, error? }
 *
 * Every number drawn here -- bins, mean, median -- was computed server-side from the
 * underlying values; the widget only draws them.
 */

import {
  BaseChart,
  el,
  fmtNum,
  linMap,
  makeTooltip,
  niceTicks,
  renderFooter,
  renderHeader,
  svg,
  svgText,
} from "./common";

export interface HistogramBin {
  start: number;
  end: number;
  count: number;
}

export interface HistogramStats {
  n?: number;
  mean?: number | null;
  sd?: number | null;
  min?: number | null;
  q1?: number | null;
  median?: number | null;
  q3?: number | null;
  max?: number | null;
}

export interface ReferenceLine {
  label: string;
  value: number;
}

export interface GroupSummary extends HistogramStats {
  name: string;
}

export interface HistogramData extends BaseChart {
  x_label?: string | null;
  y_label?: string | null;
  group_by?: string | null;
  bins?: HistogramBin[];
  stats?: HistogramStats | null;
  reference_lines?: ReferenceLine[];
  groups?: GroupSummary[];
}

const BAR_COLOR = "#1f77b4";
const LINE_COLORS: Record<string, string> = {
  mean: "#d62728",
  median: "#2ca02c",
  q1: "#9467bd",
  q3: "#9467bd",
};
const OTHER_LINE_COLOR = "#ff7f0e";

function fmtStat(v: number | null | undefined): string {
  return v == null || !isFinite(v) ? "—" : fmtNum(v);
}

export function renderHistogram(root: HTMLElement, data: HistogramData): void {
  renderHeader(root, data, "Histogram");
  const bins = (data.bins || []).filter((b) => b && isFinite(b.start) && isFinite(b.end));
  if (!bins.length) {
    root.appendChild(el("div", { class: "ch-state" }, "No values to plot."));
    renderFooter(root, data);
    return;
  }

  const W = 720;
  const padL = 56 + (data.y_label ? 18 : 0);
  const padR = 18;
  const padT = 30; // room for reference-line labels
  const padB = 40 + (data.x_label ? 18 : 0);
  const plotH = 290;
  const H = padT + plotH + padB;
  const plotW = W - padL - padR;
  const left = padL;
  const right = padL + plotW;
  const top = padT;
  const bottom = padT + plotH;

  const x0 = bins[0].start;
  const x1 = bins[bins.length - 1].end;
  const xTicks = niceTicks(x0, x1, 6).ticks.filter((t) => t >= x0 - 1e-9 && t <= x1 + 1e-9);
  const maxCount = Math.max(...bins.map((b) => b.count), 1);
  const { hi: yHi, ticks: yTicks } = niceTicks(0, maxCount, 5);
  const toX = (v: number): number => linMap(v, x0, x1, left, right);
  const toY = (v: number): number => linMap(v, 0, yHi, bottom, top);

  const wrap = el("div", { class: "ch-chart-wrap" });
  const tip = makeTooltip(wrap);
  const chart = svg("svg", {
    class: "ch-chart",
    viewBox: `0 0 ${W} ${H}`,
    role: "img",
    "aria-label": data.title || "Histogram",
  });

  for (const t of yTicks) {
    const y = toY(t);
    chart.appendChild(svg("line", { class: "ch-grid", x1: left, y1: y, x2: right, y2: y }));
    chart.appendChild(svgText(left - 8, y + 3.5, "ch-tick", fmtNum(t), "end"));
  }
  chart.appendChild(svg("line", { class: "ch-axis", x1: left, y1: top, x2: left, y2: bottom }));
  chart.appendChild(svg("line", { class: "ch-axis", x1: left, y1: bottom, x2: right, y2: bottom }));
  for (const t of xTicks) {
    const x = toX(t);
    chart.appendChild(svg("line", { class: "ch-axis", x1: x, y1: bottom, x2: x, y2: bottom + 4 }));
    chart.appendChild(svgText(x, bottom + 16, "ch-tick", fmtNum(t), "middle"));
  }

  const total = bins.reduce((s, b) => s + b.count, 0) || 1;
  for (const b of bins) {
    const xa = toX(b.start);
    const xb = toX(b.end);
    const y = toY(b.count);
    const rect = svg("rect", {
      class: "ch-hist-bar",
      x: xa + 0.5,
      y,
      width: Math.max(0.5, xb - xa - 1),
      height: Math.max(0, bottom - y),
      fill: BAR_COLOR,
    });
    const rows = [
      { color: BAR_COLOR, label: `${b.count} (${fmtNum((100 * b.count) / total)}%)` },
    ];
    const title = `${fmtNum(b.start)} – ${fmtNum(b.end)}`;
    const show = (ev: Event): void =>
      tip.show((ev as PointerEvent).clientX, (ev as PointerEvent).clientY, title, rows);
    rect.addEventListener("pointerenter", show);
    rect.addEventListener("pointermove", show);
    rect.addEventListener("pointerleave", () => tip.hide());
    chart.appendChild(rect);
  }

  // Reference lines, labels staggered across two tiers so close values stay legible.
  const lines = (data.reference_lines || []).filter((l) => l && isFinite(l.value));
  const tierRight = [-Infinity, -Infinity];
  lines
    .slice()
    .sort((a, b) => a.value - b.value)
    .forEach((line) => {
      if (line.value < x0 || line.value > x1) return;
      const x = toX(line.value);
      const color = LINE_COLORS[line.label.toLowerCase()] || OTHER_LINE_COLOR;
      chart.appendChild(
        svg("line", {
          class: "ch-ref-line",
          x1: x,
          y1: top - 4,
          x2: x,
          y2: bottom,
          stroke: color,
        }),
      );
      const labelStr = `${line.label} ${fmtNum(line.value)}`;
      const estW = labelStr.length * 6.5 + 8;
      const anchor = x > right - 60 ? "end" : x < left + 60 ? "start" : "middle";
      const lx0 = anchor === "start" ? x : anchor === "end" ? x - estW : x - estW / 2;
      const lx1 = lx0 + estW;
      let tier = 0;
      if (lx0 < tierRight[0] + 4) {
        tier = lx0 < tierRight[1] + 4 ? (tierRight[0] <= tierRight[1] ? 0 : 1) : 1;
      }
      tierRight[tier] = Math.max(tierRight[tier], lx1);
      const labelY = tier === 1 ? top - 18 : top - 6;
      const text = svgText(x, labelY, "ch-ref-label", labelStr, anchor);
      text.setAttribute("fill", color);
      chart.appendChild(text);
    });

  if (data.y_label) {
    const t = svgText(14, top + plotH / 2, "ch-axis-label", data.y_label, "middle");
    t.setAttribute("transform", `rotate(-90 14 ${top + plotH / 2})`);
    chart.appendChild(t);
  }
  if (data.x_label) {
    chart.appendChild(svgText(left + plotW / 2, H - 6, "ch-axis-label", data.x_label, "middle"));
  }

  wrap.appendChild(chart);
  root.appendChild(wrap);

  const s = data.stats;
  if (s && s.n) {
    const sdPart = s.sd != null && isFinite(s.sd) ? ` (SD ${fmtStat(s.sd)})` : "";
    root.appendChild(
      el(
        "div",
        { class: "ch-stats" },
        `n = ${fmtNum(s.n)} · mean ${fmtStat(s.mean)}${sdPart} · median ${fmtStat(s.median)} · ` +
          `IQR ${fmtStat(s.q1)}–${fmtStat(s.q3)} · range ${fmtStat(s.min)}–${fmtStat(s.max)}`,
      ),
    );
  }

  const groups = data.groups || [];
  if (groups.length) {
    const table = el("table", { class: "ch-group-table" });
    table.appendChild(
      el("caption", undefined, data.group_by ? `Per-group summary by ${data.group_by}` : "Per-group summary (same values)"),
    );
    const head = el("tr");
    for (const h of ["Group", "n", "mean", "median", "Q1", "Q3"]) head.appendChild(el("th", undefined, h));
    const thead = el("thead");
    thead.appendChild(head);
    table.appendChild(thead);
    const tbody = el("tbody");
    for (const g of groups.slice(0, 15)) {
      const tr = el("tr");
      tr.appendChild(el("td", undefined, g.name));
      for (const v of [g.n, g.mean, g.median, g.q1, g.q3]) tr.appendChild(el("td", undefined, fmtStat(v)));
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    root.appendChild(table);
    if (groups.length > 15) {
      root.appendChild(el("div", { class: "ch-notes" }, `+${groups.length - 15} more groups in the data`));
    }
  }

  renderFooter(root, data);
}

export function sampleHistogram(): HistogramData {
  const counts = [2, 35, 53, 54, 74, 69, 60, 86, 69, 56, 53, 51, 34, 35, 28, 44, 44, 54, 36, 16];
  return {
    kind: "histogram",
    title: "TP53: MUT = MISSENSE variant allele frequency",
    subtitle: "Synthetic preview — shaped like TCGA PanCancer, TP53 copy number diploid",
    x_label: "Variant allele frequency (tumor alt reads / (alt + ref))",
    y_label: "Mutations",
    bins: counts.map((c, i) => ({ start: i / 20, end: (i + 1) / 20, count: c })),
    stats: { n: 953, mean: 0.4715, sd: 0.2524, min: 0.0396, q1: 0.2623, median: 0.4259, q3: 0.675, max: 1 },
    reference_lines: [
      { label: "mean", value: 0.4715 },
      { label: "median", value: 0.4259 },
    ],
    groups: [
      { name: "Glioma", n: 225, mean: 0.5908, median: 0.6078, q1: 0.3839, q3: 0.8235 },
      { name: "Head and Neck Cancer", n: 147, mean: 0.3502, median: 0.3235, q1: 0.2059, q3: 0.4629 },
    ],
    warnings: [],
    notes: "Sample preview data (synthetic — not from a live cBioPortal query).",
  };
}
