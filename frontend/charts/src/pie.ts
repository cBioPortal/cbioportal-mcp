/**
 * cBioPortal MCP — pie / donut chart (renders the `pie_chart` tool result).
 *
 * Data contract (structuredContent):
 *   { kind:"pie", title?, subtitle?, donut?, show_values?, show_percent?,
 *     slices:[{label, value, color?}], total, warnings?, notes?, error? }
 */

import {
  BaseChart,
  LegendItem,
  contrastFill,
  el,
  fmtNum,
  makeTooltip,
  renderFooter,
  renderHeader,
  renderLegend,
  seriesColor,
  svg,
} from "./common";

export interface PieSlice {
  label: string;
  value: number;
  color?: string;
}

export interface PieData extends BaseChart {
  donut?: boolean;
  show_values?: boolean;
  show_percent?: boolean;
  slices?: PieSlice[];
  total?: number;
}

const TAU = Math.PI * 2;

function polar(cx: number, cy: number, r: number, a: number): [number, number] {
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
}

function wedgePath(cx: number, cy: number, r: number, ri: number, a0: number, a1: number): string {
  const large = a1 - a0 > Math.PI ? 1 : 0;
  const [xo0, yo0] = polar(cx, cy, r, a0);
  const [xo1, yo1] = polar(cx, cy, r, a1);
  if (ri <= 0) {
    return `M ${cx} ${cy} L ${xo0} ${yo0} A ${r} ${r} 0 ${large} 1 ${xo1} ${yo1} Z`;
  }
  const [xi1, yi1] = polar(cx, cy, ri, a1);
  const [xi0, yi0] = polar(cx, cy, ri, a0);
  return (
    `M ${xo0} ${yo0} A ${r} ${r} 0 ${large} 1 ${xo1} ${yo1} ` +
    `L ${xi1} ${yi1} A ${ri} ${ri} 0 ${large} 0 ${xi0} ${yi0} Z`
  );
}

export function renderPie(root: HTMLElement, data: PieData): void {
  renderHeader(root, data, "Pie chart");

  const slices = (data.slices || []).filter((s) => s && isFinite(s.value) && s.value > 0);
  const total = slices.reduce((a, s) => a + s.value, 0);
  if (!slices.length || total <= 0) {
    root.appendChild(el("div", { class: "ch-state" }, "No positive values to plot."));
    renderFooter(root, data);
    return;
  }

  const W = 320;
  const H = 260;
  const cx = W / 2;
  const cy = H / 2;
  const r = 112;
  const ri = data.donut ? r * 0.58 : 0;

  const wrap = el("div", { class: "ch-chart-wrap" });
  wrap.style.maxWidth = "360px";
  const chart = svg("svg", {
    class: "ch-chart",
    viewBox: `0 0 ${W} ${H}`,
    role: "img",
    "aria-label": "Pie chart",
  });
  const tip = makeTooltip(wrap);

  const legend: LegendItem[] = [];
  let a = -Math.PI / 2;
  slices.forEach((s, i) => {
    const frac = s.value / total;
    const a0 = a;
    const a1 = a + frac * TAU;
    a = a1;
    const color = seriesColor(i, s.color);
    const pct = frac * 100;

    const shape: SVGElement =
      frac >= 0.9999
        ? svg("circle", { cx, cy, r, fill: color })
        : svg("path", { d: wedgePath(cx, cy, r, ri, a0, a1), fill: color });
    shape.setAttribute("stroke", "var(--bg)");
    shape.setAttribute("stroke-width", "1.5");

    const rows = [{ color, label: `${fmtNum(s.value)}  (${pct.toFixed(1)}%)` }];
    const move = (ev: Event): void => {
      const p = ev as PointerEvent;
      tip.show(p.clientX, p.clientY, s.label, rows);
    };
    shape.addEventListener("pointerenter", move);
    shape.addEventListener("pointermove", move);
    shape.addEventListener("pointerleave", () => tip.hide());
    chart.appendChild(shape);

    if (data.show_percent !== false && pct >= 6 && frac < 0.9999) {
      const am = (a0 + a1) / 2;
      const lr = ri > 0 ? (r + ri) / 2 : r * 0.6;
      const [lx, ly] = polar(cx, cy, lr, am);
      const t = svg("text", {
        class: "ch-slice-label",
        x: lx,
        y: ly,
        "text-anchor": "middle",
        "dominant-baseline": "middle",
        fill: contrastFill(color),
        "pointer-events": "none",
      });
      t.textContent = `${Math.round(pct)}%`;
      chart.appendChild(t);
    }

    const bits: string[] = [];
    if (data.show_values !== false) bits.push(fmtNum(s.value));
    if (data.show_percent !== false) bits.push(`${pct.toFixed(1)}%`);
    legend.push({ color, label: bits.length ? `${s.label} — ${bits.join(", ")}` : s.label });
  });

  // Punch the donut hole (harmless for multi-wedge donuts; required for a single
  // full-circle slice).
  if (ri > 0) chart.appendChild(svg("circle", { cx, cy, r: ri, fill: "var(--bg)" }));

  wrap.appendChild(chart);
  root.appendChild(wrap);
  renderLegend(root, legend);
  renderFooter(root, data);
}

export function samplePie(): PieData {
  return {
    kind: "pie",
    title: "Variant classification",
    subtitle: "Synthetic preview — not a live query",
    donut: false,
    show_values: true,
    show_percent: true,
    slices: [
      { label: "Missense", value: 482 },
      { label: "Truncating", value: 193 },
      { label: "In-frame", value: 64 },
      { label: "Splice", value: 47 },
      { label: "Other", value: 28, color: "#8a6d3b" },
    ],
    total: 814,
    warnings: [],
    notes: "Sample preview data (synthetic — not from a live cBioPortal query).",
  };
}
