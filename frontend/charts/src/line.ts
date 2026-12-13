/**
 * cBioPortal MCP — line chart (renders the `line_chart` tool result).
 *
 * Data contract (structuredContent):
 *   { kind:"line", title?, subtitle?, x_label?, y_label?, markers?, smooth?,
 *     x_is_numeric:boolean,
 *     series:[{name, x:[number|string], y:[number], color?}],
 *     warnings?, notes?, error? }
 */

import {
  BaseChart,
  LegendItem,
  el,
  fmtNum,
  linMap,
  makeTooltip,
  niceTicks,
  renderFooter,
  renderHeader,
  renderLegend,
  seriesColor,
  svg,
  svgText,
} from "./common";

export interface LineSeries {
  name: string;
  x: Array<number | string>;
  y: number[];
  color?: string;
}

export interface LineData extends BaseChart {
  x_label?: string | null;
  y_label?: string | null;
  markers?: boolean;
  smooth?: boolean;
  x_is_numeric?: boolean;
  series?: LineSeries[];
}

function linePath(pts: Array<[number, number]>): string {
  return pts.map((p, i) => `${i ? "L" : "M"} ${p[0]} ${p[1]}`).join(" ");
}

function smoothPath(pts: Array<[number, number]>): string {
  if (pts.length < 3) return linePath(pts);
  let d = `M ${pts[0][0]} ${pts[0][1]}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] || pts[i];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[i + 2] || p2;
    const c1x = p1[0] + (p2[0] - p0[0]) / 6;
    const c1y = p1[1] + (p2[1] - p0[1]) / 6;
    const c2x = p2[0] - (p3[0] - p1[0]) / 6;
    const c2y = p2[1] - (p3[1] - p1[1]) / 6;
    d += ` C ${c1x} ${c1y} ${c2x} ${c2y} ${p2[0]} ${p2[1]}`;
  }
  return d;
}

export function renderLine(root: HTMLElement, data: LineData): void {
  renderHeader(root, data, "Line chart");

  const series = (data.series || []).filter((s) => s && Array.isArray(s.y) && s.y.length);
  if (!series.length) {
    root.appendChild(el("div", { class: "ch-state" }, "No data to plot."));
    renderFooter(root, data);
    return;
  }

  const numeric = data.x_is_numeric !== false;

  // y extent across all series.
  let ymin = Infinity;
  let ymax = -Infinity;
  for (const s of series) {
    for (const v of s.y) {
      if (!isFinite(v)) continue;
      ymin = Math.min(ymin, v);
      ymax = Math.max(ymax, v);
    }
  }
  if (!isFinite(ymin)) { ymin = 0; ymax = 1; }
  const yAxis = niceTicks(ymin, ymax, 5);

  // x domain: numeric range or ordered category list (union, first-seen order).
  let xmin = Infinity;
  let xmax = -Infinity;
  const cats: string[] = [];
  const catIndex = new Map<string, number>();
  if (numeric) {
    for (const s of series) {
      for (const xv of s.x) {
        const nx = Number(xv);
        if (!isFinite(nx)) continue;
        xmin = Math.min(xmin, nx);
        xmax = Math.max(xmax, nx);
      }
    }
    if (!isFinite(xmin)) { xmin = 0; xmax = 1; }
  } else {
    for (const s of series) {
      for (const xv of s.x) {
        const key = String(xv);
        if (!catIndex.has(key)) {
          catIndex.set(key, cats.length);
          cats.push(key);
        }
      }
    }
  }
  const xAxis = numeric ? niceTicks(xmin, xmax, 6) : { lo: 0, hi: 0, ticks: [] };

  const rotateX = !numeric && (cats.length > 8 || cats.some((c) => c.length > 8));
  const W = 720;
  const padL = 56 + (data.y_label ? 18 : 0);
  const padR = 20;
  const padT = 14;
  const padB = (rotateX ? 72 : 40) + (data.x_label ? 18 : 0);
  const plotH = 300;
  const H = padT + plotH + padB;
  const plotW = W - padL - padR;
  const top = padT;
  const bottom = padT + plotH;
  const left = padL;
  const right = padL + plotW;

  const toY = (v: number): number => linMap(v, yAxis.lo, yAxis.hi, bottom, top);
  const toXnum = (v: number): number => linMap(v, xAxis.lo, xAxis.hi, left, right);
  const catX = (idx: number): number =>
    cats.length <= 1 ? (left + right) / 2 : left + (idx * plotW) / (cats.length - 1);

  const wrap = el("div", { class: "ch-chart-wrap" });
  const tip = makeTooltip(wrap);
  const chart = svg("svg", { class: "ch-chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Line chart" });

  // y gridlines + ticks
  for (const t of yAxis.ticks) {
    const y = toY(t);
    chart.appendChild(svg("line", { class: "ch-grid", x1: left, y1: y, x2: right, y2: y }));
    chart.appendChild(svgText(left - 8, y + 3.5, "ch-tick", fmtNum(t), "end"));
  }
  // x ticks/labels
  if (numeric) {
    for (const t of xAxis.ticks) {
      if (t < xAxis.lo - 1e-9 || t > xAxis.hi + 1e-9) continue;
      const x = toXnum(t);
      chart.appendChild(svg("line", { class: "ch-grid", x1: x, y1: top, x2: x, y2: bottom }));
      chart.appendChild(svgText(x, bottom + 16, "ch-tick", fmtNum(t), "middle"));
    }
  } else {
    cats.forEach((c, idx) => {
      const x = catX(idx);
      if (rotateX) {
        const t = svgText(x, bottom + 12, "ch-tick", c, "end");
        t.setAttribute("transform", `rotate(-35 ${x} ${bottom + 12})`);
        chart.appendChild(t);
      } else {
        chart.appendChild(svgText(x, bottom + 16, "ch-tick", c, "middle"));
      }
    });
  }
  // Axes
  chart.appendChild(svg("line", { class: "ch-axis", x1: left, y1: top, x2: left, y2: bottom }));
  chart.appendChild(svg("line", { class: "ch-axis", x1: left, y1: bottom, x2: right, y2: bottom }));

  const showMarkers = data.markers !== false;
  series.forEach((s, j) => {
    const color = seriesColor(j, s.color);
    const pts: Array<[number, number]> = [];
    const meta: Array<{ xl: string; yv: number }> = [];
    for (let k = 0; k < s.y.length; k++) {
      const yv = s.y[k];
      if (!isFinite(yv)) continue;
      let xpx: number;
      let xl: string;
      if (numeric) {
        const nx = Number(s.x[k]);
        if (!isFinite(nx)) continue;
        xpx = toXnum(nx);
        xl = fmtNum(nx);
      } else {
        const idx = catIndex.get(String(s.x[k]));
        if (idx === undefined) continue;
        xpx = catX(idx);
        xl = String(s.x[k]);
      }
      pts.push([xpx, toY(yv)]);
      meta.push({ xl, yv });
    }
    if (!pts.length) return;

    if (pts.length > 1) {
      chart.appendChild(
        svg("path", {
          d: data.smooth ? smoothPath(pts) : linePath(pts),
          fill: "none",
          stroke: color,
          "stroke-width": 2,
          "stroke-linejoin": "round",
          "stroke-linecap": "round",
        }),
      );
    }

    pts.forEach((p, k) => {
      if (showMarkers) {
        chart.appendChild(svg("circle", { cx: p[0], cy: p[1], r: 3, fill: color, stroke: "var(--bg)", "stroke-width": 1 }));
      }
      const hit = svg("circle", { cx: p[0], cy: p[1], r: 8, fill: "transparent" });
      const rows = [{ color, label: `${s.name}: ${fmtNum(meta[k].yv)}` }];
      const title = (data.x_label ? data.x_label + " " : "") + meta[k].xl;
      hit.addEventListener("pointerenter", (ev) => tip.show((ev as PointerEvent).clientX, (ev as PointerEvent).clientY, title, rows));
      hit.addEventListener("pointermove", (ev) => tip.show((ev as PointerEvent).clientX, (ev as PointerEvent).clientY, title, rows));
      hit.addEventListener("pointerleave", () => tip.hide());
      chart.appendChild(hit);
    });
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

  if (series.length > 1) {
    const items: LegendItem[] = series.map((s, j) => ({ color: seriesColor(j, s.color), label: s.name }));
    renderLegend(root, items);
  }
  renderFooter(root, data);
}

export function sampleLine(): LineData {
  return {
    kind: "line",
    title: "Overall survival",
    subtitle: "Synthetic preview — not a live query",
    x_label: "Months",
    y_label: "% surviving",
    markers: true,
    smooth: false,
    x_is_numeric: true,
    series: [
      { name: "TP53 mutated", x: [0, 12, 24, 36, 48, 60], y: [100, 78, 55, 38, 27, 19] },
      { name: "TP53 wild-type", x: [0, 12, 24, 36, 48, 60], y: [100, 90, 79, 68, 59, 52] },
    ],
    warnings: [],
    notes: "Sample preview data (synthetic — not from a live cBioPortal query).",
  };
}
