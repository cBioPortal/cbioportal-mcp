/**
 * cBioPortal MCP — Kaplan-Meier survival widget (App / View side).
 *
 * Receives the `survival_curve` tool's structured result from the host over the
 * MCP Apps (io.modelcontextprotocol/ui) protocol using the official
 * @modelcontextprotocol/ext-apps `App` SDK, and renders a self-contained,
 * interactive Kaplan-Meier chart (inline SVG, no external network calls).
 *
 * Data contract (the tool's structuredContent):
 *   {
 *     study_id, endpoint, endpoint_label, time_unit,
 *     grouping: { type: "none"|"alteration"|"clinical", gene?, attribute?, alteration_types? },
 *     groups: [{
 *       name, n_patients, n_events, n_censored, median_survival,
 *       curve: [{ time, survival, ci_lower, ci_upper, at_risk, events, censored }, ...],
 *       at_risk_at_ticks: [n, ...]
 *     }],
 *     time_ticks: [t, ...],
 *     conf_level: 0.95,
 *     stats: { test, chi_square, df, p_value } | null,
 *     warnings: [..], notes, error?
 *   }
 *
 * ci_lower/ci_upper are a POINTWISE band (Greenwood + log-log, computed server
 * side in survival_stats.py) and are shaded behind each curve. They are optional
 * in the contract: a payload from an older server simply renders without bands.
 *
 * Curves from large studies are binned server side down to a couple of hundred
 * points (the group then carries curve_binned/curve_steps_total). Nothing here
 * needs to know: the points are still exact values of the estimator, just on a
 * coarser time grid, so the steps, the band and the hover readout are unchanged.
 * Censor ticks are drawn once per point with censored > 0, which after binning
 * means one tick per interval that contained censoring rather than one per time.
 */

import {
  App,
  applyDocumentTheme,
  applyHostFonts,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

// ---------------------------------------------------------------------------
// Data contract types (loose — the payload is dynamic JSON from the server)
// ---------------------------------------------------------------------------

interface CurvePoint {
  time: number;
  survival: number;
  ci_lower?: number;
  ci_upper?: number;
  at_risk: number;
  events: number;
  censored: number;
}

interface Group {
  name: string;
  n_patients: number;
  n_events: number;
  n_censored: number;
  median_survival: number | null;
  curve: CurvePoint[];
  at_risk_at_ticks: number[];
}

interface SurvivalData {
  study_id?: string | null;
  scope?: { label?: string; n_studies?: number };
  cohort?: { filter?: string | null; n_patients?: number; n_samples?: number } | null;
  stratification?: { by?: string; n_strata?: number } | null;
  endpoint?: string;
  endpoint_label?: string;
  time_unit?: string;
  grouping?: {
    type?: string;
    gene?: string;
    attribute?: string;
    alteration_types?: string[];
    split?: string;
    split_description?: string;
    groups?: Array<{ name: string; altered?: string[]; unaltered?: string[] }>;
  };
  groups?: Group[];
  time_ticks?: number[];
  conf_level?: number;
  stats?: {
    test?: string;
    chi_square?: number | null;
    df?: number | null;
    p_value?: number | null;
    reason?: string | null;
  } | null;
  warnings?: string[];
  notes?: string;
  error?: string;
}

const PALETTE = [
  "#1f77b4", "#d62728", "#2ca02c", "#9467bd",
  "#ff7f0e", "#17becf", "#8c564b", "#e377c2",
];
const SVGNS = "http://www.w3.org/2000/svg";

const root = document.getElementById("root") as HTMLElement;

// ---------------------------------------------------------------------------
// Small DOM / SVG helpers
// ---------------------------------------------------------------------------

function el(tag: string, attrs?: Record<string, string>, text?: string | null): HTMLElement {
  const node = document.createElement(tag);
  if (attrs) for (const k in attrs) node.setAttribute(k, attrs[k]);
  if (text != null) node.textContent = text;
  return node;
}

function svg(tag: string, attrs?: Record<string, string | number>): SVGElement {
  const node = document.createElementNS(SVGNS, tag);
  if (attrs) for (const k in attrs) node.setAttribute(k, String(attrs[k]));
  return node;
}

function clear(): void {
  while (root.firstChild) root.removeChild(root.firstChild);
}

function showState(msg: string, isError: boolean): void {
  clear();
  root.appendChild(el("div", { class: "km-state" + (isError ? " error" : "") }, msg));
}

function fmtNum(x: number | null | undefined): string {
  if (x == null) return "n/a";
  return (Math.round(x * 100) / 100).toString();
}

/** Survival probability as a one-decimal percentage. */
function pct(s: number): string {
  return (Math.round(s * 1000) / 10).toFixed(1) + "%";
}

function fmtP(p: number | null | undefined): string {
  if (p == null) return "n/a";
  if (p < 0.0001) return "< 0.0001";
  return (Math.round(p * 10000) / 10000).toString();
}

function errMsg(e: unknown): string {
  if (e && typeof e === "object" && "message" in e) return String((e as { message: unknown }).message);
  return String(e);
}

// ---------------------------------------------------------------------------
// Step-function lookups (used by the hover readout)
// ---------------------------------------------------------------------------

/** The step in effect at time t: the last curve point with time <= t. */
function pointAt(curve: CurvePoint[], t: number): CurvePoint | null {
  let found: CurvePoint | null = null;
  for (const p of curve) {
    if (p.time <= t) found = p;
    else break;
  }
  return found;
}

/** Number at risk at time t: at_risk of the first curve point with time >= t (0 past the end). */
function atRiskAt(curve: CurvePoint[], t: number): number {
  for (const p of curve) {
    if (p.time >= t) return p.at_risk;
  }
  return 0;
}

/** True when every point carries both confidence limits (older payloads omit them). */
function hasBand(curve: CurvePoint[]): boolean {
  return curve.length > 0 && curve.every((p) => p.ci_lower != null && p.ci_upper != null);
}

/**
 * Closed path tracing the confidence band of a step curve: out along ci_upper,
 * back along ci_lower.
 *
 * The band steps exactly where the curve does, so it is drawn as steps too --
 * an interpolated ribbon would imply survival estimates between event times
 * that the estimator never made.
 */
function bandPath(
  curve: CurvePoint[],
  X: (t: number) => number,
  Y: (s: number) => number,
): string {
  const n = curve.length;
  const parts = ["M " + X(curve[0].time) + " " + Y(curve[0].ci_upper as number)];
  for (let k = 1; k < n; k++) {
    parts.push("H " + X(curve[k].time));
    parts.push("V " + Y(curve[k].ci_upper as number));
  }
  // Drop to the lower limit at the right edge, then retrace the steps backwards.
  parts.push("V " + Y(curve[n - 1].ci_lower as number));
  for (let k = n - 1; k >= 1; k--) {
    parts.push("V " + Y(curve[k - 1].ci_lower as number));
    parts.push("H " + X(curve[k - 1].time));
  }
  parts.push("Z");
  return parts.join(" ");
}

function maxCurveTime(groups: Group[]): number {
  let mx = 0;
  for (const g of groups) for (const p of g.curve || []) if (p.time > mx) mx = p.time;
  return mx;
}

function groupingLabel(grouping?: SurvivalData["grouping"]): string {
  if (!grouping || grouping.type === "none") return "Whole cohort";
  if (grouping.type === "alteration") {
    const at = (grouping.alteration_types || []).join(", ");
    return "Grouped by " + grouping.gene + " alteration" + (at ? " (" + at + ")" : "");
  }
  if (grouping.type === "clinical") return "Grouped by " + grouping.attribute;
  if (grouping.type === "custom") {
    const parts = (grouping.groups || []).map((g) => {
      const conds = (g.altered || []).concat((g.unaltered || []).map((u) => "not " + u));
      return `${g.name}: ${conds.join(" & ")}`;
    });
    return "Groups — " + parts.join(" | ");
  }
  if (grouping.type === "expression") {
    return `Grouped by ${grouping.gene} mRNA expression (${grouping.split_description || grouping.split})`;
  }
  return "";
}

// ---------------------------------------------------------------------------
// Rendering
// ---------------------------------------------------------------------------

function renderSurvival(data: SurvivalData): void {
  if (!data || data.error) {
    showState(data && data.error ? data.error : "No data available.", true);
    return;
  }
  const groups = data.groups || [];
  if (!groups.length) {
    showState("No survival data to display for this cohort.", false);
    return;
  }

  clear();

  // Header
  const header = el("div", { class: "km-header" });
  const where = data.study_id || (data.scope && data.scope.label) || "";
  header.appendChild(el("div", { class: "km-title" },
    (data.endpoint_label || "Survival") + (where ? " — " + where : "")));
  const subParts = [groupingLabel(data.grouping)].filter(Boolean);
  if (data.cohort && data.cohort.filter) subParts.push("cohort: " + data.cohort.filter);
  header.appendChild(el("div", { class: "km-subtitle" }, subParts.join(" · ")));
  root.appendChild(header);

  // Chart geometry
  const W = 720, H = 420;
  const m = { top: 16, right: 16, bottom: 46, left: 56 };
  const plotW = W - m.left - m.right, plotH = H - m.top - m.bottom;
  const ticks = (data.time_ticks && data.time_ticks.length) ? data.time_ticks : [0];
  const xMax = Math.max.apply(null, ticks.concat(maxCurveTime(groups))) || 1;
  const timeUnit = data.time_unit || "months";

  const X = (t: number): number => m.left + (t / xMax) * plotW;
  const Y = (s: number): number => m.top + (1 - s) * plotH;

  const wrap = el("div", { class: "km-chart-wrap" });
  const chart = svg("svg", {
    class: "km-chart", viewBox: "0 0 " + W + " " + H,
    preserveAspectRatio: "xMidYMid meet", role: "img",
    "aria-label": "Kaplan-Meier survival curve",
  }) as SVGSVGElement;

  // Y grid + axis labels (survival probability 0..1)
  for (let i = 0; i <= 5; i++) {
    const sv = i / 5;
    const y = Y(sv);
    chart.appendChild(svg("line", { class: "km-grid-line", x1: m.left, y1: y, x2: m.left + plotW, y2: y }));
    const yl = svg("text", { class: "km-axis-label", x: m.left - 8, y: y + 4, "text-anchor": "end", "font-size": 11 });
    yl.textContent = sv.toFixed(1);
    chart.appendChild(yl);
  }
  // X axis ticks
  for (let j = 0; j < ticks.length; j++) {
    const tx = X(ticks[j]);
    chart.appendChild(svg("line", { class: "km-axis-line", x1: tx, y1: m.top + plotH, x2: tx, y2: m.top + plotH + 4 }));
    const xl = svg("text", { class: "km-axis-label", x: tx, y: m.top + plotH + 18, "text-anchor": "middle", "font-size": 11 });
    xl.textContent = String(ticks[j]);
    chart.appendChild(xl);
  }
  // Axis lines
  chart.appendChild(svg("line", { class: "km-axis-line", x1: m.left, y1: m.top, x2: m.left, y2: m.top + plotH }));
  chart.appendChild(svg("line", { class: "km-axis-line", x1: m.left, y1: m.top + plotH, x2: m.left + plotW, y2: m.top + plotH }));
  // Axis titles
  const xtitle = svg("text", { class: "km-axis-label", x: m.left + plotW / 2, y: H - 6, "text-anchor": "middle", "font-size": 12 });
  xtitle.textContent = "Time (" + timeUnit + ")";
  chart.appendChild(xtitle);
  const ytitle = svg("text", {
    class: "km-axis-label", x: 14, y: m.top + plotH / 2, "text-anchor": "middle", "font-size": 12,
    transform: "rotate(-90 14 " + (m.top + plotH / 2) + ")",
  });
  ytitle.textContent = "Survival probability";
  chart.appendChild(ytitle);

  // Confidence bands, under everything else so the curves, the censor ticks and
  // the median line all stay legible where bands overlap.
  const bandsDrawn = groups.some((g) => hasBand(g.curve || []));
  groups.forEach((g, gi) => {
    const curve = g.curve || [];
    if (!hasBand(curve)) return;
    chart.appendChild(svg("path", {
      class: "km-band", d: bandPath(curve, X, Y),
      fill: PALETTE[gi % PALETTE.length], "fill-opacity": 0.16, stroke: "none",
    }));
  });

  // Median reference line at S = 0.5
  chart.appendChild(svg("line", {
    x1: m.left, y1: Y(0.5), x2: m.left + plotW, y2: Y(0.5),
    stroke: "var(--axis)", "stroke-width": 1, "stroke-dasharray": "2 3", opacity: 0.5,
  }));

  // Curves
  groups.forEach((g, gi) => {
    const color = PALETTE[gi % PALETTE.length];
    const curve = g.curve || [];
    if (!curve.length) return;
    const dParts = ["M " + X(curve[0].time) + " " + Y(curve[0].survival)];
    for (let k = 1; k < curve.length; k++) {
      dParts.push("H " + X(curve[k].time));
      dParts.push("V " + Y(curve[k].survival));
    }
    chart.appendChild(svg("path", {
      d: dParts.join(" "), fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round",
    }));
    // Censor ticks
    curve.forEach((pt) => {
      if (pt.censored && pt.censored > 0) {
        const cx = X(pt.time), cy = Y(pt.survival);
        chart.appendChild(svg("line", { x1: cx, y1: cy - 4, x2: cx, y2: cy + 4, stroke: color, "stroke-width": 1.5 }));
      }
    });
  });

  // --- Interactive hover layer (crosshair + per-group dots + tooltip) -------
  const crosshair = svg("line", { class: "km-crosshair", x1: 0, y1: m.top, x2: 0, y2: m.top + plotH }) as SVGLineElement;
  crosshair.style.display = "none";
  chart.appendChild(crosshair);

  const dots: SVGCircleElement[] = groups.map((_, gi) => {
    const dot = svg("circle", { class: "km-dot", r: 3.5, fill: PALETTE[gi % PALETTE.length],
      stroke: "var(--bg)", "stroke-width": 1.5 }) as SVGCircleElement;
    dot.style.display = "none";
    chart.appendChild(dot);
    return dot;
  });

  const hit = svg("rect", { class: "km-hit", x: m.left, y: m.top, width: plotW, height: plotH }) as SVGRectElement;
  chart.appendChild(hit);

  wrap.appendChild(chart);
  const tip = el("div", { class: "km-tooltip" });
  wrap.appendChild(tip);
  root.appendChild(wrap);

  function hideHover(): void {
    crosshair.style.display = "none";
    dots.forEach((d) => { d.style.display = "none"; });
    tip.classList.remove("km-show");
  }

  function onMove(ev: PointerEvent): void {
    const ctm = chart.getScreenCTM();
    if (!ctm) return;
    const vp = new DOMPoint(ev.clientX, ev.clientY).matrixTransform(ctm.inverse());
    const frac = Math.min(1, Math.max(0, (vp.x - m.left) / plotW));
    const t = frac * xMax;
    const px = X(t);

    crosshair.setAttribute("x1", String(px));
    crosshair.setAttribute("x2", String(px));
    crosshair.style.display = "";

    // Tooltip
    tip.replaceChildren();
    tip.appendChild(el("div", { class: "km-tt-time" }, fmtNum(t) + " " + timeUnit));
    groups.forEach((g, gi) => {
      const color = PALETTE[gi % PALETTE.length];
      const pt = pointAt(g.curve || [], t);
      const s = pt ? pt.survival : 1;
      const atRisk = atRiskAt(g.curve || [], t);
      const dot = dots[gi];
      dot.setAttribute("cx", String(px));
      dot.setAttribute("cy", String(Y(s)));
      dot.style.display = "";

      const row = el("div", { class: "km-tt-row" });
      row.appendChild(el("span", { class: "km-tt-swatch", style: "background:" + color }));
      row.appendChild(el("span", { class: "km-tt-name" }, g.name));
      row.appendChild(el("span", { class: "km-tt-val" }, pct(s)));
      // Read the band off the chart instead of eyeballing it against the axis.
      if (pt && pt.ci_lower != null && pt.ci_upper != null) {
        row.appendChild(el("span", { class: "km-tt-ci" },
          pct(pt.ci_lower) + "–" + pct(pt.ci_upper)));
      }
      row.appendChild(el("span", { class: "km-tt-risk" }, "(n=" + atRisk + ")"));
      tip.appendChild(row);
    });

    const wrapRect = wrap.getBoundingClientRect();
    let left = ev.clientX - wrapRect.left;
    left = Math.min(wrapRect.width - 8, Math.max(8, left));
    tip.style.left = left + "px";
    tip.style.top = (ev.clientY - wrapRect.top) + "px";
    tip.classList.add("km-show");
  }

  hit.addEventListener("pointermove", onMove);
  hit.addEventListener("pointerdown", onMove);
  hit.addEventListener("pointerleave", hideHover);

  // Legend
  const legend = el("div", { class: "km-legend" });
  groups.forEach((g, gi) => {
    const color = PALETTE[gi % PALETTE.length];
    const item = el("div", { class: "km-legend-item" });
    item.appendChild(el("span", { class: "km-swatch", style: "background:" + color }));
    const label = el("span");
    label.appendChild(el("b", undefined, g.name));
    const med = (g.median_survival != null)
      ? "median " + fmtNum(g.median_survival) + " " + (data.time_unit || "mo")
      : "median not reached";
    label.appendChild(el("span", { class: "km-legend-meta" },
      "  (n=" + g.n_patients + ", events=" + g.n_events + ", " + med + ")"));
    item.appendChild(label);
    legend.appendChild(item);
  });
  root.appendChild(legend);

  // Stats (log-rank)
  if (data.stats && data.stats.p_value != null) {
    const s = data.stats;
    const stats = el("div", { class: "km-stats" });
    const strat = data.stratification && data.stratification.by;
    stats.appendChild(el("b", undefined, strat ? `Stratified log-rank (by ${strat}) ` : "Log-rank "));
    stats.appendChild(document.createTextNode(
      "p = " + fmtP(s.p_value) + "  (χ² = " + fmtNum(s.chi_square) + ", df = " + s.df + ")"));
    root.appendChild(stats);
  } else if (data.stats && data.stats.reason) {
    const stats = el("div", { class: "km-stats" });
    const strat = data.stratification && data.stratification.by;
    stats.appendChild(el("b", undefined, strat ? `Stratified log-rank (by ${strat}): ` : "Log-rank: "));
    stats.appendChild(document.createTextNode(data.stats.reason));
    root.appendChild(stats);
  }

  // Say what the shading is. Without this a reader is free to assume the bands
  // are simultaneous, or that non-overlap somewhere is itself a significant
  // result — neither is true, and both are easy conclusions to reach silently.
  if (bandsDrawn) {
    const cover = Math.round((data.conf_level != null ? data.conf_level : 0.95) * 100);
    root.appendChild(el("div", { class: "km-band-note" },
      "Shaded: " + cover + "% pointwise confidence band (Greenwood, log-log transform). "
      + "Bands widen as the number at risk falls, so separation in the sparse tail is "
      + "weak evidence; overlapping bands are not a test of difference"
      + (groups.length > 1 ? " — read the log-rank p above for that." : ".")));
  }

  // At-risk table
  if (ticks.length && groups.some((g) => (g.at_risk_at_ticks || []).length)) {
    const table = el("table", { class: "km-atrisk" });
    table.appendChild(el("caption", undefined, "Number at risk"));
    const thead = el("thead"); const htr = el("tr");
    htr.appendChild(el("th", undefined, "Group"));
    ticks.forEach((t) => htr.appendChild(el("th", undefined, String(t))));
    thead.appendChild(htr); table.appendChild(thead);
    const tbody = el("tbody");
    groups.forEach((g, gi) => {
      const tr = el("tr");
      const nameCell = el("td");
      nameCell.appendChild(el("span", {
        class: "km-swatch",
        style: "display:inline-block;margin-right:6px;background:" + PALETTE[gi % PALETTE.length],
      }));
      nameCell.appendChild(document.createTextNode(g.name));
      tr.appendChild(nameCell);
      const atr = g.at_risk_at_ticks || [];
      ticks.forEach((_, ti) => tr.appendChild(el("td", undefined, atr[ti] != null ? String(atr[ti]) : "—")));
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    root.appendChild(table);
  }

  // Warnings + notes
  if (data.warnings && data.warnings.length) {
    const warn = el("div", { class: "km-warnings" });
    warn.appendChild(document.createTextNode("Notes:"));
    const ul = el("ul");
    data.warnings.forEach((w) => ul.appendChild(el("li", undefined, w)));
    warn.appendChild(ul);
    root.appendChild(warn);
  }
  if (data.notes) {
    root.appendChild(el("div", { class: "km-notes" }, data.notes));
  }
}

// ---------------------------------------------------------------------------
// Host wiring (MCP Apps App SDK)
// ---------------------------------------------------------------------------

/** Pull the survival payload out of a tool-result notification's params. */
function extractData(result: unknown): SurvivalData | null {
  if (!result || typeof result !== "object") return null;
  const r = result as {
    isError?: boolean;
    structuredContent?: unknown;
    content?: Array<{ text?: string }>;
  };
  if (r.structuredContent && typeof r.structuredContent === "object") {
    return r.structuredContent as SurvivalData;
  }
  // Fallback: the result text content is the JSON payload.
  const text = (r.content || []).map((c) => (c && c.text) || "").join("").trim();
  if (text) {
    try {
      const parsed = JSON.parse(text);
      if (parsed && typeof parsed === "object") return parsed as SurvivalData;
    } catch { /* not JSON */ }
    return { error: text };
  }
  if (r.isError) return { error: "Tool call failed." };
  return null;
}

interface HostContextLike {
  theme?: "light" | "dark";
  styles?: { variables?: Record<string, string>; css?: { fonts?: string } };
}

function applyHostContext(ctx: HostContextLike | undefined): void {
  if (!ctx) return;
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) {
    applyHostStyleVariables(ctx.styles.variables as Parameters<typeof applyHostStyleVariables>[0]);
  }
  if (ctx.styles?.css?.fonts) applyHostFonts(ctx.styles.css.fonts);
}

function deliver(result: unknown): void {
  const data = extractData(result);
  if (!data) {
    showState("Unexpected empty tool result.", true);
    return;
  }
  try {
    renderSurvival(data);
  } catch (e) {
    showState("Render error: " + errMsg(e), true);
  }
}

async function connectToHost(): Promise<void> {
  const app = new App(
    { name: "cbioportal-survival", version: "1.0.0" },
    {},
    { autoResize: true },
  );

  // Handlers must be registered BEFORE connect() to avoid missing notifications.
  app.ontoolresult = (params) => deliver(params);
  app.ontoolcancelled = () => showState("Cancelled.", false);
  app.onhostcontextchanged = (params) => applyHostContext(params as HostContextLike);

  try {
    await app.connect();
    applyHostContext(app.getHostContext() as HostContextLike | undefined);
  } catch (e) {
    showState("Could not connect to host: " + errMsg(e), true);
  }
}

// ---------------------------------------------------------------------------
// Bootstrap (with a DB-free offline preview path for local eyeballing)
// ---------------------------------------------------------------------------

function detectInitialTheme(): "light" | "dark" {
  try {
    if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) return "dark";
  } catch { /* ignore */ }
  return "light";
}

function boot(): void {
  const params = new URLSearchParams(location.search);
  const injected = (window as unknown as { __MCP_PREVIEW__?: SurvivalData }).__MCP_PREVIEW__;
  if (params.get("preview") === "1" || injected) {
    applyDocumentTheme(detectInitialTheme());
    renderSurvival(injected || buildSampleData());
    return;
  }
  void connectToHost();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}

// Exposed for tests / direct drives (and the ?preview path).
(window as unknown as { renderSurvival?: typeof renderSurvival }).renderSurvival = renderSurvival;

// ---------------------------------------------------------------------------
// Sample data for offline preview (?preview=1) — synthetic, not a live query
// ---------------------------------------------------------------------------

function exponentialGroup(name: string, n: number, tau: number, maxT: number, ticks: number[]): Group {
  const curve: CurvePoint[] = [
    { time: 0, survival: 1, ci_lower: 1, ci_upper: 1, at_risk: n, events: 0, censored: 0 },
  ];
  const steps = 14;
  let atRisk = n, events = 0, censored = 0, prevS = 1;
  let median: number | null = null;
  // Greenwood's sum, so the preview band fans out with the at-risk count the way
  // a real one does rather than being a cosmetic ribbon of fixed width.
  let greenwood = 0;
  const z = 1.959964;
  for (let i = 1; i <= steps; i++) {
    const t = Math.round((maxT * i) / steps);
    const s = Math.exp(-t / tau);
    const d = Math.max(0, Math.round(atRisk * (1 - s / prevS)));
    const c = i % 3 === 0 ? Math.max(0, Math.round(atRisk * 0.04)) : 0;
    const atBefore = atRisk;
    events += d; censored += c;
    if (d > 0 && atBefore > d) greenwood += d / (atBefore * (atBefore - d));
    const cc = greenwood > 0 ? (z * Math.sqrt(greenwood)) / -Math.log(s) : 0;
    curve.push({
      time: t, survival: +s.toFixed(5),
      ci_lower: +Math.pow(s, Math.exp(cc)).toFixed(5),
      ci_upper: +Math.pow(s, Math.exp(-cc)).toFixed(5),
      at_risk: atBefore, events: d, censored: c,
    });
    if (median === null && s <= 0.5) median = t;
    atRisk = Math.max(0, atRisk - d - c);
    prevS = s;
  }
  const g: Group = {
    name, n_patients: n, n_events: events, n_censored: censored,
    median_survival: median, curve, at_risk_at_ticks: [],
  };
  g.at_risk_at_ticks = ticks.map((t) => atRiskAt(curve, t));
  return g;
}

function buildSampleData(): SurvivalData {
  const ticks = [0, 24, 48, 72, 96, 120];
  return {
    study_id: "brca_tcga_pan_can_atlas_2018",
    endpoint: "OS",
    endpoint_label: "Overall Survival",
    time_unit: "months",
    grouping: { type: "alteration", gene: "TP53", alteration_types: ["mutation"] },
    time_ticks: ticks,
    conf_level: 0.95,
    groups: [
      exponentialGroup("TP53 altered", 118, 95, 120, ticks),
      exponentialGroup("TP53 wild-type", 162, 165, 120, ticks),
    ],
    stats: { test: "log-rank", chi_square: 7.84, df: 1, p_value: 0.0051 },
    warnings: [],
    notes: "Sample preview data (synthetic — not from a live cBioPortal query).",
  };
}
