/**
 * cBioPortal MCP — bar chart (renders the `bar_chart` tool result).
 *
 * Data contract (structuredContent):
 *   { kind:"bar", title?, subtitle?, x_label?, y_label?,
 *     orientation:"vertical"|"horizontal", stacked?, show_values?,
 *     categories:[string], series:[{name, values:[number], color?}],
 *     warnings?, notes?, error? }
 */

import {
  BaseChart,
  LegendItem,
  SVGNS,
  contrastFill,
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

export interface BarSeries {
  name: string;
  values: number[];
  color?: string;
}

export interface BarData extends BaseChart {
  x_label?: string | null;
  y_label?: string | null;
  orientation?: "vertical" | "horizontal";
  stacked?: boolean;
  show_values?: boolean;
  categories?: string[];
  series?: BarSeries[];
}

function valueExtent(cats: string[], series: BarSeries[], stacked: boolean): [number, number] {
  let vmin = 0;
  let vmax = 0;
  if (stacked) {
    for (let i = 0; i < cats.length; i++) {
      let pos = 0;
      let neg = 0;
      for (const s of series) {
        const v = s.values[i] || 0;
        if (v >= 0) pos += v;
        else neg += v;
      }
      vmax = Math.max(vmax, pos);
      vmin = Math.min(vmin, neg);
    }
  } else {
    for (const s of series) {
      for (const v of s.values) {
        vmax = Math.max(vmax, v);
        vmin = Math.min(vmin, v);
      }
    }
  }
  return [vmin, vmax];
}

export function renderBar(root: HTMLElement, data: BarData): void {
  renderHeader(root, data, "Bar chart");

  const cats = data.categories || [];
  const series = (data.series || []).filter((s) => s && Array.isArray(s.values));
  if (!cats.length || !series.length) {
    root.appendChild(el("div", { class: "ch-state" }, "No data to plot."));
    renderFooter(root, data);
    return;
  }

  const horizontal = data.orientation === "horizontal";
  const stacked = !!data.stacked;
  const m = series.length;
  const n = cats.length;
  const [vmin, vmax] = valueExtent(cats, series, stacked);
  const { lo, hi, ticks } = niceTicks(vmin, vmax, 5);

  const wrap = el("div", { class: "ch-chart-wrap" });
  const tip = makeTooltip(wrap);
  const colorOf = (j: number): string => seriesColor(j, series[j].color);

  const W = 720;
  let chart: SVGElement;

  if (!horizontal) {
    // ---- Vertical bars ----
    const rotate = n > 8 || cats.some((c) => c.length > 8);
    const padL = 56 + (data.y_label ? 18 : 0);
    const padR = 18;
    const padT = 14;
    const padB = (rotate ? 72 : 40) + (data.x_label ? 18 : 0);
    const plotH = 300;
    const H = padT + plotH + padB;
    const plotW = W - padL - padR;
    const top = padT;
    const bottom = padT + plotH;
    const toY = (v: number): number => linMap(v, lo, hi, bottom, top);
    const zeroY = toY(0);
    const bandW = plotW / n;
    const innerPad = bandW * 0.16;
    const innerW = bandW - 2 * innerPad;

    chart = svg("svg", { class: "ch-chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Bar chart" });

    // Gridlines + value ticks
    for (const t of ticks) {
      const y = toY(t);
      chart.appendChild(svg("line", { class: "ch-grid", x1: padL, y1: y, x2: padL + plotW, y2: y }));
      chart.appendChild(svgText(padL - 8, y + 3.5, "ch-tick", fmtNum(t), "end"));
    }
    // Axes
    chart.appendChild(svg("line", { class: "ch-axis", x1: padL, y1: top, x2: padL, y2: bottom }));
    chart.appendChild(svg("line", { class: "ch-axis", x1: padL, y1: zeroY, x2: padL + plotW, y2: zeroY }));

    const stackPos: number[] = new Array(n).fill(0);
    const stackNeg: number[] = new Array(n).fill(0);
    for (let i = 0; i < n; i++) {
      const bandX = padL + i * bandW;
      for (let j = 0; j < m; j++) {
        const v = series[j].values[i] || 0;
        const color = colorOf(j);
        let x: number;
        let w: number;
        let yTop: number;
        let yBot: number;
        if (stacked) {
          x = bandX + innerPad;
          w = innerW;
          if (v >= 0) {
            yBot = toY(stackPos[i]);
            yTop = toY(stackPos[i] + v);
            stackPos[i] += v;
          } else {
            yTop = toY(stackNeg[i]);
            yBot = toY(stackNeg[i] + v);
            stackNeg[i] += v;
          }
        } else {
          w = innerW / m;
          x = bandX + innerPad + j * w;
          yTop = toY(Math.max(0, v));
          yBot = toY(Math.min(0, v));
        }
        const h = Math.max(0, yBot - yTop);
        const rect = svg("rect", { x: x + 0.5, y: yTop, width: Math.max(0.5, w - 1), height: h, fill: color, rx: 1.5 });
        const rows = [{ color, label: `${series[j].name}: ${fmtNum(v)}` }];
        rect.addEventListener("pointerenter", (ev) => tip.show((ev as PointerEvent).clientX, (ev as PointerEvent).clientY, cats[i], rows));
        rect.addEventListener("pointermove", (ev) => tip.show((ev as PointerEvent).clientX, (ev as PointerEvent).clientY, cats[i], rows));
        rect.addEventListener("pointerleave", () => tip.hide());
        chart.appendChild(rect);

        if (data.show_values && h > 1) {
          if (stacked && h >= 14) {
            const t = svgText(x + w / 2, (yTop + yBot) / 2 + 3.5, "ch-bar-value", fmtNum(v), "middle");
            t.setAttribute("fill", contrastFill(color));
            chart.appendChild(t);
          } else if (!stacked) {
            const labelY = v >= 0 ? yTop - 4 : yBot + 11;
            chart.appendChild(svgText(x + w / 2, labelY, "ch-bar-value", fmtNum(v), "middle"));
          }
        }
      }
      // Category label
      const cxLabel = bandX + bandW / 2;
      if (rotate) {
        const t = svgText(cxLabel, bottom + 12, "ch-tick", cats[i], "end");
        t.setAttribute("transform", `rotate(-35 ${cxLabel} ${bottom + 12})`);
        chart.appendChild(t);
      } else {
        chart.appendChild(svgText(cxLabel, bottom + 16, "ch-tick", cats[i], "middle"));
      }
    }

    if (data.y_label) {
      const t = svgText(14, top + plotH / 2, "ch-axis-label", data.y_label, "middle");
      t.setAttribute("transform", `rotate(-90 14 ${top + plotH / 2})`);
      chart.appendChild(t);
    }
    if (data.x_label) {
      chart.appendChild(svgText(padL + plotW / 2, H - 6, "ch-axis-label", data.x_label, "middle"));
    }
  } else {
    // ---- Horizontal bars ----
    const longest = cats.reduce((mx, c) => Math.max(mx, c.length), 0);
    const yLabelPad = data.y_label ? 18 : 0;
    const padL = Math.max(64, Math.min(200, 24 + longest * 7)) + yLabelPad;
    const maxHorizChars = Math.max(8, Math.floor((padL - yLabelPad - 16) / 6.5));
    const padR = 24;
    const padT = 14;
    const padB = 38 + (data.x_label ? 18 : 0);
    const bandH = Math.max(20, Math.min(46, 320 / n));
    const plotH = bandH * n;
    const H = padT + plotH + padB;
    const plotW = W - padL - padR;
    const left = padL;
    const right = padL + plotW;
    const toX = (v: number): number => linMap(v, lo, hi, left, right);
    const zeroX = toX(0);
    const innerPad = bandH * 0.16;
    const innerH = bandH - 2 * innerPad;

    chart = svg("svg", { class: "ch-chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Bar chart" });

    for (const t of ticks) {
      const x = toX(t);
      chart.appendChild(svg("line", { class: "ch-grid", x1: x, y1: padT, x2: x, y2: padT + plotH }));
      chart.appendChild(svgText(x, padT + plotH + 16, "ch-tick", fmtNum(t), "middle"));
    }
    chart.appendChild(svg("line", { class: "ch-axis", x1: zeroX, y1: padT, x2: zeroX, y2: padT + plotH }));

    const stackPos: number[] = new Array(n).fill(0);
    const stackNeg: number[] = new Array(n).fill(0);
    for (let i = 0; i < n; i++) {
      const bandY = padT + i * bandH;
      for (let j = 0; j < m; j++) {
        const v = series[j].values[i] || 0;
        const color = colorOf(j);
        let y: number;
        let h: number;
        let xL: number;
        let xR: number;
        if (stacked) {
          y = bandY + innerPad;
          h = innerH;
          if (v >= 0) {
            xL = toX(stackPos[i]);
            xR = toX(stackPos[i] + v);
            stackPos[i] += v;
          } else {
            xR = toX(stackNeg[i]);
            xL = toX(stackNeg[i] + v);
            stackNeg[i] += v;
          }
        } else {
          h = innerH / m;
          y = bandY + innerPad + j * h;
          xL = toX(Math.min(0, v));
          xR = toX(Math.max(0, v));
        }
        const w = Math.max(0, xR - xL);
        const rect = svg("rect", { x: xL, y: y + 0.5, width: w, height: Math.max(0.5, h - 1), fill: color, rx: 1.5 });
        const rows = [{ color, label: `${series[j].name}: ${fmtNum(v)}` }];
        rect.addEventListener("pointerenter", (ev) => tip.show((ev as PointerEvent).clientX, (ev as PointerEvent).clientY, cats[i], rows));
        rect.addEventListener("pointermove", (ev) => tip.show((ev as PointerEvent).clientX, (ev as PointerEvent).clientY, cats[i], rows));
        rect.addEventListener("pointerleave", () => tip.hide());
        chart.appendChild(rect);

        if (data.show_values && w > 1 && (!stacked || w >= 24)) {
          if (stacked) {
            const t = svgText((xL + xR) / 2, y + h / 2 + 3.5, "ch-bar-value", fmtNum(v), "middle");
            t.setAttribute("fill", contrastFill(color));
            chart.appendChild(t);
          } else if (v >= 0) {
            chart.appendChild(svgText(xR + 4, y + h / 2 + 3.5, "ch-bar-value", fmtNum(v), "start"));
          } else {
            chart.appendChild(svgText(xL - 4, y + h / 2 + 3.5, "ch-bar-value", fmtNum(v), "end"));
          }
        }
      }
      const rawCat = cats[i];
      const dispCat = rawCat.length > maxHorizChars ? rawCat.slice(0, maxHorizChars - 1) + "…" : rawCat;
      const catTxt = svgText(padL - 8, bandY + bandH / 2 + 3.5, "ch-tick", dispCat, "end");
      if (dispCat !== rawCat) {
        const ttl = document.createElementNS(SVGNS, "title");
        ttl.textContent = rawCat;
        catTxt.appendChild(ttl);
      }
      chart.appendChild(catTxt);
    }

    if (data.y_label) {
      const t = svgText(14, padT + plotH / 2, "ch-axis-label", data.y_label, "middle");
      t.setAttribute("transform", `rotate(-90 14 ${padT + plotH / 2})`);
      chart.appendChild(t);
    }
    if (data.x_label) {
      chart.appendChild(svgText(padL + plotW / 2, H - 6, "ch-axis-label", data.x_label, "middle"));
    }
  }

  wrap.appendChild(chart);
  root.appendChild(wrap);

  if (m > 1) {
    const items: LegendItem[] = series.map((s, j) => ({ color: colorOf(j), label: s.name }));
    renderLegend(root, items);
  }
  renderFooter(root, data);
}

export function sampleBar(): BarData {
  return {
    kind: "bar",
    title: "Alteration frequency by gene",
    subtitle: "Synthetic preview — not a live query",
    x_label: "Gene",
    y_label: "% altered",
    orientation: "vertical",
    stacked: false,
    show_values: false,
    categories: ["TP53", "PIK3CA", "KRAS", "PTEN", "BRAF", "APC"],
    series: [
      { name: "Mutation", values: [38, 31, 12, 9, 7, 14] },
      { name: "Amplification", values: [4, 9, 3, 1, 2, 1] },
      { name: "Deletion", values: [6, 1, 0, 11, 0, 2] },
    ],
    warnings: [],
    notes: "Sample preview data (synthetic — not from a live cBioPortal query).",
  };
}
