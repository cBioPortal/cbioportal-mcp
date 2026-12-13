/**
 * cBioPortal MCP — Cross-study alteration frequency forest-plot widget (App / View side).
 *
 * Receives the `cross_study_alteration_frequency` tool's structured result from
 * the host over the MCP Apps (io.modelcontextprotocol/ui) protocol using the
 * official @modelcontextprotocol/ext-apps `App` SDK, and renders a forest plot
 * as inline SVG. Fully self-contained (no network calls).
 *
 * One row per study: a square sized by random-effects weight at the study's
 * frequency, whiskers for its Wilson 95% CI; then the pooled random-effects
 * estimate as a diamond (with the fixed-effect estimate as a dashed reference),
 * a dashed line at the pooled value, and the heterogeneity / difference-test
 * statistics underneath. Row states carry a badge: `below_min_profiled`
 * (hollow marker, excluded from pooling), `overlap` (struck through, excluded
 * because it shares patients with a larger study), `not_covered` (gene not on
 * the study's panels — no marker, never drawn as 0%).
 *
 * Data contract (the tool's structuredContent):
 *   {
 *     kind: "cross_study_frequency", gene, alteration, unit: "sample"|"patient",
 *     min_profiled, preference, cancer_type: {requested, codes, names, include_subtypes} | null,
 *     filter, studies: [{ study_id, name, cohort_key, samples: {cohort, profiled, altered},
 *                        patients: {...}, frequency_pct, ci95: [lo, hi], weight_pct, panels,
 *                        sample_types, status, overlaps_with? }],
 *     studies_without_cohort: [{study_id, reason}],
 *     pooled: { method, k, studies, frequency_pct, ci95, fixed_effect_pct, fixed_effect_ci95,
 *               n_altered, n_profiled } | null,
 *     heterogeneity: { q, df, p_value, i2_pct, tau2 } | null,
 *     difference_test: { test, statistic, df, p_value, k } | null,
 *     overlap: { checked, pairs, excluded, pooling_blocked },
 *     warnings: [..], notes: [..], error?
 *   }
 */

import {
  App,
  applyDocumentTheme,
  applyHostFonts,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

// ---------------------------------------------------------------------------
// Data contract types
// ---------------------------------------------------------------------------

interface Counts {
  cohort: number;
  profiled: number;
  altered: number;
}

interface StudyRow {
  study_id: string;
  name?: string | null;
  cohort_key?: string;
  samples: Counts;
  patients: Counts;
  frequency_pct: number | null;
  ci95: [number, number] | null;
  weight_pct: number | null;
  panels?: string[];
  sample_types?: Record<string, number> | null;
  status: string;
  overlaps_with?: string;
}

interface Pooled {
  method: string;
  k: number;
  studies: string[];
  frequency_pct: number;
  ci95: [number, number];
  fixed_effect_pct: number;
  fixed_effect_ci95: [number, number];
  n_altered: number;
  n_profiled: number;
}

interface Heterogeneity {
  q: number;
  df: number;
  p_value: number;
  i2_pct: number;
  tau2: number;
}

interface DifferenceTest {
  test: string;
  statistic: number | null;
  df: number | null;
  p_value: number;
  k: number;
}

interface OverlapPair {
  studies: string[];
  shared_patients: number;
  shared_samples: number;
}

interface Overlap {
  checked: boolean;
  pairs: OverlapPair[];
  excluded: string[];
  pooling_blocked: boolean;
}

interface CancerType {
  requested: string[];
  codes: string[];
  names: string[];
  include_subtypes: boolean;
}

interface ForestData {
  kind?: string;
  gene?: string;
  alteration?: string;
  unit?: string;
  min_profiled?: number;
  preference?: string | null;
  cancer_type?: CancerType | null;
  filter?: Record<string, string[] | string> | null;
  studies?: StudyRow[];
  studies_without_cohort?: Array<{ study_id: string; reason: string }>;
  pool?: boolean;
  pooled?: Pooled | null;
  heterogeneity?: Heterogeneity | null;
  difference_test?: DifferenceTest | null;
  overlap?: Overlap;
  warnings?: string[];
  notes?: string[];
  error?: string;
}

// ---------------------------------------------------------------------------
// Constants / geometry
// ---------------------------------------------------------------------------

const SVGNS = "http://www.w3.org/2000/svg";
const ROW_H = 26;
const HEAD_H = 26;
const LABEL_W = 250;
const PLOT_W = 300;
const GAP = 16;
const COUNTS_W = 110;
const EST_W = 128;
const WEIGHT_W = 104;
const PAD_L = 8;
const PAD_R = 8;
const AXIS_H = 38;
const POOLED_H = 30;
const REF_H = 22;
const SEP_H = 8;
const MAX_SIDE = 18;
const MIN_SIDE = 6;

const LABEL_X = PAD_L;
const PLOT_X0 = PAD_L + LABEL_W;
const PLOT_X1 = PLOT_X0 + PLOT_W;
const COUNTS_X = PLOT_X1 + GAP + COUNTS_W;
const EST_X = COUNTS_X + GAP + EST_W;
const WEIGHT_X = EST_X + GAP + WEIGHT_W;
const WIDTH = WEIGHT_X + PAD_R;

const STATUS_ORDER: Record<string, number> = {
  included: 0,
  below_min_profiled: 1,
  overlap: 2,
  not_covered: 3,
};

const ALTERATION_LABEL: Record<string, string> = {
  mutation: "mutated",
  amplification: "amplified",
  deep_deletion: "deep-deleted",
  structural_variant: "with structural variants",
};

const root = document.getElementById("root") as HTMLElement;

// ---------------------------------------------------------------------------
// DOM / SVG helpers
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

function svgText(x: number, y: number, cls: string, text: string, anchor = "start"): SVGElement {
  const t = svg("text", { class: cls, x, y, "text-anchor": anchor });
  t.textContent = text;
  return t;
}

function clearNode(node: HTMLElement): void {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function showState(msg: string, isError: boolean): void {
  clearNode(root);
  root.appendChild(el("div", { class: "fx-state" + (isError ? " error" : "") }, msg));
}

function errMsg(e: unknown): string {
  if (e && typeof e === "object" && "message" in e) return String((e as { message: unknown }).message);
  return String(e);
}

function fmtInt(n: number): string {
  return Math.round(n).toLocaleString("en-US");
}

function fmt1(n: number): string {
  return n.toFixed(1);
}

function fmtP(p: number): string {
  if (!Number.isFinite(p)) return "n/a";
  if (p < 1e-4) return p.toExponential(1);
  return String(parseFloat(p.toFixed(4)));
}

/** Truncate to a character budget (labels are set in a ~6.4px/char font). */
function fit(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text;
  return text.slice(0, Math.max(1, maxChars - 1)) + "…";
}

// ---------------------------------------------------------------------------
// Tooltip
// ---------------------------------------------------------------------------

type TipPart = string | { b: string };

interface Tooltip {
  show(clientX: number, clientY: number, title: string, rows: TipPart[][]): void;
  hide(): void;
}

function makeTooltip(wrap: HTMLElement): Tooltip {
  const tip = el("div", { class: "fx-tooltip" });
  wrap.appendChild(tip);
  return {
    show(clientX, clientY, title, rows) {
      tip.replaceChildren();
      tip.appendChild(el("div", { class: "fx-tt-title" }, title));
      for (const parts of rows) {
        const row = el("div", { class: "fx-tt-row" });
        for (const part of parts) {
          if (typeof part === "string") row.appendChild(document.createTextNode(part));
          else row.appendChild(el("b", undefined, part.b));
        }
        tip.appendChild(row);
      }
      const rect = wrap.getBoundingClientRect();
      let left = clientX - rect.left + wrap.scrollLeft;
      left = Math.min(wrap.scrollWidth - 8, Math.max(8, left));
      tip.style.left = left + "px";
      tip.style.top = clientY - rect.top + "px";
      tip.classList.add("fx-show");
    },
    hide() {
      tip.classList.remove("fx-show");
    },
  };
}

// ---------------------------------------------------------------------------
// Scale
// ---------------------------------------------------------------------------

interface Scale {
  d0: number;
  d1: number;
  x(v: number): number;
  ticks: number[];
}

function makeScale(values: number[]): Scale {
  let d0 = 0;
  let d1 = 100;
  const finite = values.filter((v) => Number.isFinite(v));
  if (finite.length) {
    const lo = Math.min(...finite);
    const hi = Math.max(...finite);
    // Zoom in only when every interval sits in a narrow band; otherwise 0-100
    // keeps the frequencies honest.
    if (hi - lo < 45) {
      d0 = Math.max(0, Math.floor((lo - 4) / 5) * 5);
      d1 = Math.min(100, Math.ceil((hi + 4) / 5) * 5);
      if (d1 - d0 < 10) {
        d0 = Math.max(0, d0 - 5);
        d1 = Math.min(100, d1 + 5);
      }
    }
  }
  const span = d1 - d0;
  let step = 25;
  for (const s of [1, 2, 5, 10, 20, 25]) {
    if (span / s <= 8) {
      step = s;
      break;
    }
  }
  const ticks: number[] = [];
  for (let v = Math.ceil(d0 / step) * step; v <= d1 + 1e-9; v += step) ticks.push(v);
  return {
    d0,
    d1,
    ticks,
    x: (v: number) => PLOT_X0 + ((v - d0) / span) * PLOT_W,
  };
}

// ---------------------------------------------------------------------------
// Render
// ---------------------------------------------------------------------------

function grainOf(data: ForestData): "samples" | "patients" {
  return data.unit === "patient" ? "patients" : "samples";
}

function cancerLabel(data: ForestData): string {
  const ct = data.cancer_type;
  if (!ct || !ct.requested || !ct.requested.length) return "";
  if (ct.requested.length === 1) {
    const name = ct.names && ct.names.length ? ct.names[0] : ct.requested[0];
    const extra = ct.codes && ct.codes.length > 1 ? ` (+${ct.codes.length - 1} subtypes)` : "";
    return `${name}${extra}`;
  }
  return ct.requested.join(", ");
}

function renderHeader(data: ForestData): void {
  const header = el("div", { class: "fx-header" });
  const gene = data.gene || "Gene";
  const alt = ALTERATION_LABEL[data.alteration || "mutation"] || data.alteration || "altered";
  const n = (data.studies || []).length;
  const where = cancerLabel(data);
  const title = `${gene} ${alt} ${where ? "in " + where + " " : ""}across ${n} stud${n === 1 ? "y" : "ies"}`;
  header.appendChild(el("div", { class: "fx-title" }, title));

  const bits: string[] = [];
  bits.push(`per ${data.unit === "patient" ? "patient" : "sample"}`);
  if (data.filter && typeof data.filter === "object") {
    for (const k in data.filter) {
      const v = data.filter[k];
      bits.push(`${k} = ${Array.isArray(v) ? v.join(" / ") : String(v)}`);
    }
  }
  if (data.preference) bits.push(`preference ${data.preference}`);
  const without = (data.studies_without_cohort || []).length;
  if (without) bits.push(`${without} stud${without === 1 ? "y" : "ies"} without matching samples`);
  if (data.pooled) bits.push(`${data.pooled.k} pooled`);
  else if (data.overlap && data.overlap.pooling_blocked) bits.push("pooling blocked: overlapping studies");
  else if (data.pool === false) bits.push("pooling disabled");
  header.appendChild(el("div", { class: "fx-subtitle" }, bits.join(" · ")));
  root.appendChild(header);
}

function sortRows(rows: StudyRow[], grain: "samples" | "patients"): StudyRow[] {
  return [...rows].sort((a, b) => {
    const sa = STATUS_ORDER[a.status] ?? 9;
    const sb = STATUS_ORDER[b.status] ?? 9;
    if (sa !== sb) return sa - sb;
    const wa = a.weight_pct ?? -1;
    const wb = b.weight_pct ?? -1;
    if (wa !== wb) return wb - wa;
    return (b[grain]?.profiled ?? 0) - (a[grain]?.profiled ?? 0);
  });
}

function badge(s: SVGElement, rightX: number, cy: number, text: string, cls: string): void {
  const w = text.length * 5.9 + 12;
  const x = rightX - w;
  s.appendChild(svg("rect", { class: "fx-badge-bg", x, y: cy - 8, width: w, height: 16, rx: 4 }));
  s.appendChild(svgText(x + w / 2, cy + 3.5, "fx-badge " + cls, text, "middle"));
}

function diamond(s: SVGElement, cls: string, xLo: number, xMid: number, xHi: number, cy: number, half: number): void {
  const pts = `${xLo},${cy} ${xMid},${cy - half} ${xHi},${cy} ${xMid},${cy + half}`;
  s.appendChild(svg("polygon", { class: cls, points: pts }));
}

function rowTooltip(r: StudyRow, data: ForestData): TipPart[][] {
  const grain = grainOf(data);
  const rows: TipPart[][] = [];
  rows.push([{ b: r.study_id }]);
  if (r.cohort_key) rows.push([`cohort matched on ${r.cohort_key}`]);
  const s = r.samples || { cohort: 0, profiled: 0, altered: 0 };
  const p = r.patients || { cohort: 0, profiled: 0, altered: 0 };
  rows.push(["samples: ", { b: fmtInt(s.altered) }, ` altered / ${fmtInt(s.profiled)} profiled (cohort ${fmtInt(s.cohort)})`]);
  rows.push(["patients: ", { b: fmtInt(p.altered) }, ` altered / ${fmtInt(p.profiled)} profiled (cohort ${fmtInt(p.cohort)})`]);
  if (r.frequency_pct != null && r.ci95) {
    rows.push([`${grain}: `, { b: `${fmt1(r.frequency_pct)}%` }, ` [${fmt1(r.ci95[0])}, ${fmt1(r.ci95[1])}] Wilson 95% CI`]);
  }
  if (r.weight_pct != null) rows.push(["random-effects weight: ", { b: `${fmt1(r.weight_pct)}%` }]);
  if (r.panels && r.panels.length) {
    rows.push([`panels: ${r.panels.slice(0, 5).join(", ")}${r.panels.length > 5 ? ", …" : ""}`]);
  }
  if (r.sample_types) {
    const top = Object.entries(r.sample_types)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 3)
      .map(([k, v]) => `${k} ${fmtInt(v)}`);
    if (top.length) rows.push([`sample types: ${top.join(", ")}`]);
  }
  if (r.status === "overlap") {
    rows.push([{ b: "excluded from pooling" }, `: shares patients with ${r.overlaps_with || "another study"}`]);
  } else if (r.status === "below_min_profiled") {
    rows.push([{ b: "excluded from pooling" }, `: fewer than ${data.min_profiled ?? 10} profiled ${grain}`]);
  } else if (r.status === "not_covered") {
    rows.push([{ b: "not covered" }, `: ${data.gene || "the gene"} is not on this study's panels`]);
  }
  return rows;
}

function renderForest(data: ForestData): void {
  clearNode(root);
  renderHeader(data);

  const grain = grainOf(data);
  const rows = sortRows(data.studies || [], grain);
  if (!rows.length) {
    root.appendChild(el("div", { class: "fx-state" }, "No study rows to plot."));
    renderStats(data);
    renderFooter(data);
    return;
  }

  const pooled = data.pooled || null;

  // Scale over every interval that will be drawn.
  const values: number[] = [];
  for (const r of rows) if (r.ci95) values.push(r.ci95[0], r.ci95[1]);
  if (pooled) values.push(pooled.ci95[0], pooled.ci95[1], pooled.fixed_effect_ci95[0], pooled.fixed_effect_ci95[1]);
  const scale = makeScale(values);

  const maxWeight = Math.max(0, ...rows.map((r) => (r.status === "included" && r.weight_pct != null ? r.weight_pct : 0)));

  const height = HEAD_H + rows.length * ROW_H + SEP_H + (pooled ? POOLED_H + REF_H : ROW_H) + AXIS_H;
  const wrap = el("div", { class: "fx-chart-wrap" });
  const tip = makeTooltip(wrap);
  const s = svg("svg", {
    class: "fx-chart",
    width: WIDTH,
    height,
    viewBox: `0 0 ${WIDTH} ${height}`,
    role: "img",
  });

  // Column headers.
  const hy = 16;
  s.appendChild(svgText(LABEL_X, hy, "fx-colhead", "STUDY"));
  s.appendChild(svgText((PLOT_X0 + PLOT_X1) / 2, hy, "fx-colhead", "FREQUENCY, % WITH 95% CI", "middle"));
  s.appendChild(svgText(COUNTS_X, hy, "fx-colhead", "ALTERED / PROFILED", "end"));
  s.appendChild(svgText(EST_X, hy, "fx-colhead", "% [95% CI]", "end"));
  s.appendChild(svgText(WEIGHT_X, hy, "fx-colhead", "WEIGHT", "end"));
  s.appendChild(svg("line", { class: "fx-axis", x1: PAD_L, y1: HEAD_H - 4, x2: WIDTH - PAD_R, y2: HEAD_H - 4 }));

  // Study rows.
  let y = HEAD_H;
  const maxChars = Math.floor((LABEL_W - 14) / 6.4);
  for (const r of rows) {
    const cy = y + ROW_H / 2;
    const dim = r.status !== "included";
    const labelCls = "fx-label" + (r.status === "overlap" ? " fx-struck" : dim ? " fx-dim" : "");
    s.appendChild(svgText(LABEL_X, cy + 4, labelCls, fit(r.name || r.study_id, maxChars)));

    const counts = r[grain] || { cohort: 0, profiled: 0, altered: 0 };
    const numCls = "fx-num" + (dim ? " fx-dim" : "");
    if (r.status === "not_covered") {
      s.appendChild(svgText(COUNTS_X, cy + 4, numCls, `0 profiled of ${fmtInt(counts.cohort)}`, "end"));
      s.appendChild(svgText(EST_X, cy + 4, numCls, "—", "end"));
      badge(s, WEIGHT_X, cy, "not on panel", "");
    } else {
      s.appendChild(svgText(COUNTS_X, cy + 4, numCls, `${fmtInt(counts.altered)} / ${fmtInt(counts.profiled)}`, "end"));
      if (r.frequency_pct != null && r.ci95) {
        s.appendChild(
          svgText(EST_X, cy + 4, numCls, `${fmt1(r.frequency_pct)} [${fmt1(r.ci95[0])}, ${fmt1(r.ci95[1])}]`, "end"),
        );
        // Whisker with end caps.
        const xl = scale.x(r.ci95[0]);
        const xh = scale.x(r.ci95[1]);
        const ciCls = "fx-ci" + (r.status === "overlap" ? " fx-faint" : "");
        s.appendChild(svg("line", { class: ciCls, x1: xl, y1: cy, x2: xh, y2: cy }));
        s.appendChild(svg("line", { class: ciCls, x1: xl, y1: cy - 3, x2: xl, y2: cy + 3 }));
        s.appendChild(svg("line", { class: ciCls, x1: xh, y1: cy - 3, x2: xh, y2: cy + 3 }));
        // Marker: area proportional to weight when pooled, solid uniform square for unpooled included rows, hollow otherwise.
        const xm = scale.x(r.frequency_pct);
        let side = MIN_SIDE + 2;
        let sqCls = "fx-sq";
        if (r.status === "included") {
          if (r.weight_pct != null && maxWeight > 0) {
            side = MIN_SIDE + (MAX_SIDE - MIN_SIDE) * Math.sqrt(r.weight_pct / maxWeight);
          }
        } else if (r.status === "overlap") {
          sqCls += " fx-faint";
        } else {
          sqCls += " fx-hollow";
        }
        s.appendChild(svg("rect", { class: sqCls, x: xm - side / 2, y: cy - side / 2, width: side, height: side }));
      } else {
        s.appendChild(svgText(EST_X, cy + 4, numCls, "—", "end"));
      }
      if (r.status === "included") {
        s.appendChild(svgText(WEIGHT_X, cy + 4, numCls, r.weight_pct != null ? `${fmt1(r.weight_pct)}%` : "—", "end"));
      } else if (r.status === "below_min_profiled") {
        badge(s, WEIGHT_X, cy, `n < ${data.min_profiled ?? 10}`, "fx-amber");
      } else if (r.status === "overlap") {
        badge(s, WEIGHT_X, cy, "overlap", "fx-overlap");
      }
    }

    // Hover target for the whole row.
    const hit = svg("rect", { class: "fx-hit", x: PAD_L, y, width: WIDTH - PAD_L - PAD_R, height: ROW_H });
    const title = r.name || r.study_id;
    const tipRows = rowTooltip(r, data);
    hit.addEventListener("mouseenter", (ev) => {
      const e = ev as MouseEvent;
      tip.show(e.clientX, e.clientY, title, tipRows);
    });
    hit.addEventListener("mouseleave", () => tip.hide());
    s.appendChild(hit);
    s.appendChild(svg("line", { class: "fx-rowline", x1: PAD_L, y1: y + ROW_H, x2: WIDTH - PAD_R, y2: y + ROW_H }));
    y += ROW_H;
  }

  // Pooled section.
  y += SEP_H;
  if (pooled) {
    const cy = y + POOLED_H / 2;
    s.appendChild(svgText(LABEL_X, cy + 4, "fx-pooled-label", "Random effects (DerSimonian–Laird)"));
    diamond(s, "fx-diamond", scale.x(pooled.ci95[0]), scale.x(pooled.frequency_pct), scale.x(pooled.ci95[1]), cy, 8);
    s.appendChild(svgText(COUNTS_X, cy + 4, "fx-num", `${fmtInt(pooled.n_altered)} / ${fmtInt(pooled.n_profiled)} *`, "end"));
    s.appendChild(svgText(EST_X, cy + 4, "fx-num", `${fmt1(pooled.frequency_pct)} [${fmt1(pooled.ci95[0])}, ${fmt1(pooled.ci95[1])}]`, "end"));
    s.appendChild(svgText(WEIGHT_X, cy + 4, "fx-num", `k = ${pooled.k}`, "end"));
    // Dashed line at the pooled value through the study rows.
    const xp = scale.x(pooled.frequency_pct);
    s.insertBefore(svg("line", { class: "fx-pooled-line", x1: xp, y1: HEAD_H, x2: xp, y2: cy - 9 }), s.firstChild);
    y += POOLED_H;
    const cr = y + REF_H / 2;
    s.appendChild(svgText(LABEL_X, cr + 4, "fx-ref-label", "Fixed effect, for reference"));
    diamond(s, "fx-diamond-ref", scale.x(pooled.fixed_effect_ci95[0]), scale.x(pooled.fixed_effect_pct), scale.x(pooled.fixed_effect_ci95[1]), cr, 5);
    s.appendChild(
      svgText(EST_X, cr + 4, "fx-num fx-dim", `${fmt1(pooled.fixed_effect_pct)} [${fmt1(pooled.fixed_effect_ci95[0])}, ${fmt1(pooled.fixed_effect_ci95[1])}]`, "end"),
    );
    y += REF_H;
  } else {
    const cy = y + ROW_H / 2;
    s.appendChild(svgText(LABEL_X, cy + 4, "fx-ref-label", "Pooled estimate not computed"));
    const reason = data.overlap && data.overlap.pooling_blocked
      ? "overlapping studies excluded; fewer than two remain"
      : data.pool === false || data.heterogeneity != null
        ? "withheld (pool=False)"
        : "fewer than two studies eligible";
    s.appendChild(svgText(PLOT_X0, cy + 4, "fx-ref-label", reason));
    y += ROW_H;
  }

  // Axis.
  const ay = y + 6;
  s.appendChild(svg("line", { class: "fx-axis", x1: PLOT_X0, y1: ay, x2: PLOT_X1, y2: ay }));
  for (const t of scale.ticks) {
    const x = scale.x(t);
    s.appendChild(svg("line", { class: "fx-tick", x1: x, y1: ay, x2: x, y2: ay + 4 }));
    s.appendChild(svgText(x, ay + 15, "fx-tick-text", String(t), "middle"));
  }
  const alt = ALTERATION_LABEL[data.alteration || "mutation"] || data.alteration || "altered";
  s.appendChild(
    svgText((PLOT_X0 + PLOT_X1) / 2, ay + 29, "fx-tick-text", `${data.gene || "gene"} ${alt}, % of ${grain} profiled`, "middle"),
  );

  wrap.appendChild(s);
  root.appendChild(wrap);
  renderStats(data);
  renderLegend(data);
  renderFooter(data);
}

function renderStats(data: ForestData): void {
  const box = el("div", { class: "fx-stats" });
  const pooled = data.pooled;
  const grain = grainOf(data);
  if (pooled) {
    const line = el("div");
    line.appendChild(el("b", undefined, "Pooled (random effects, DerSimonian–Laird): "));
    line.appendChild(
      document.createTextNode(
        `${fmt1(pooled.frequency_pct)}% [${fmt1(pooled.ci95[0])}, ${fmt1(pooled.ci95[1])}] over ${pooled.k} studies. ` +
          `Fixed effect ${fmt1(pooled.fixed_effect_pct)}% [${fmt1(pooled.fixed_effect_ci95[0])}, ${fmt1(pooled.fixed_effect_ci95[1])}]. `,
      ),
    );
    line.appendChild(el("span", { class: "fx-muted" }, `* ${fmtInt(pooled.n_altered)} / ${fmtInt(pooled.n_profiled)} are crude totals, not the estimate.`));
    box.appendChild(line);
  }
  const het = data.heterogeneity;
  if (het) {
    const line = el("div");
    line.appendChild(el("b", undefined, "Heterogeneity: "));
    line.appendChild(document.createTextNode(`Q = ${het.q} (df ${het.df}), p = ${fmtP(het.p_value)}; I² = ${fmt1(het.i2_pct)}%; τ² = ${het.tau2}.`));
    box.appendChild(line);
  }
  const diff = data.difference_test;
  if (diff) {
    const line = el("div");
    line.appendChild(el("b", undefined, "Do the studies differ? "));
    const text =
      diff.test === "fisher_exact"
        ? `Fisher's exact (two-sided) p = ${fmtP(diff.p_value)}.`
        : `Chi-square test of homogeneity, χ² = ${diff.statistic ?? "n/a"} (df ${diff.df ?? "n/a"}), p = ${fmtP(diff.p_value)}.`;
    line.appendChild(document.createTextNode(text));
    box.appendChild(line);
  }
  const unitLine = el("div", { class: "fx-muted" });
  const alt = data.alteration || "mutation";
  unitLine.textContent = `Counting unit: ${grain}. Each row is altered ${grain} / ${grain} profiled for ${data.gene || "the gene"} (${alt}) within that study's cohort; Wilson 95% CIs.`;
  box.appendChild(unitLine);
  root.appendChild(box);
}

function legendIcon(kind: string): HTMLElement {
  const holder = el("span");
  const s = svg("svg", { width: 26, height: 14, viewBox: "0 0 26 14" });
  if (kind === "square") {
    s.appendChild(svg("line", { class: "fx-ci", x1: 2, y1: 7, x2: 24, y2: 7 }));
    s.appendChild(svg("rect", { class: "fx-sq", x: 9, y: 3, width: 8, height: 8 }));
  } else if (kind === "hollow") {
    s.appendChild(svg("rect", { class: "fx-sq fx-hollow", x: 9, y: 3, width: 8, height: 8 }));
  } else if (kind === "diamond") {
    s.appendChild(svg("polygon", { class: "fx-diamond", points: "2,7 13,1 24,7 13,13" }));
  } else if (kind === "dashed") {
    s.appendChild(svg("line", { class: "fx-pooled-line", x1: 13, y1: 0, x2: 13, y2: 14 }));
  }
  holder.appendChild(s);
  return holder;
}

function renderLegend(data: ForestData): void {
  const legend = el("div", { class: "fx-legend" });
  const item = (kind: string, text: string) => {
    const it = el("div", { class: "fx-legend-item" });
    it.appendChild(legendIcon(kind));
    it.appendChild(el("span", undefined, text));
    legend.appendChild(it);
  };
  item("square", "study estimate, square area ∝ random-effects weight, whiskers = Wilson 95% CI");
  item("hollow", "shown but not pooled (below min profiled / overlapping)");
  if (data.pooled) {
    item("diamond", "pooled random-effects estimate with 95% CI");
    item("dashed", "pooled value");
  }
  root.appendChild(legend);
}

function renderFooter(data: ForestData): void {
  const warnings = data.warnings || [];
  if (warnings.length) {
    const warn = el("div", { class: "fx-warnings" });
    warn.appendChild(document.createTextNode("Warnings:"));
    const ul = el("ul");
    warnings.forEach((w) => ul.appendChild(el("li", undefined, w)));
    warn.appendChild(ul);
    root.appendChild(warn);
  }
  const notes = data.notes || [];
  if (notes.length) {
    const box = el("div", { class: "fx-notes" });
    box.appendChild(document.createTextNode("Notes:"));
    const ul = el("ul");
    notes.forEach((n) => ul.appendChild(el("li", undefined, n)));
    box.appendChild(ul);
    root.appendChild(box);
  }
}

// ---------------------------------------------------------------------------
// Host wiring (MCP Apps App SDK)
// ---------------------------------------------------------------------------

function extractData(result: unknown): ForestData | null {
  if (!result || typeof result !== "object") return null;
  const r = result as {
    isError?: boolean;
    structuredContent?: unknown;
    content?: Array<{ text?: string }>;
  };
  if (r.structuredContent && typeof r.structuredContent === "object") {
    return r.structuredContent as ForestData;
  }
  const text = (r.content || []).map((c) => (c && c.text) || "").join("").trim();
  if (text) {
    try {
      const parsed = JSON.parse(text);
      if (parsed && typeof parsed === "object") return parsed as ForestData;
    } catch {
      /* not JSON */
    }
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

function safeRender(data: ForestData): void {
  try {
    renderForest(data);
  } catch (e) {
    showState("Render error: " + errMsg(e), true);
  }
}

function deliver(result: unknown): void {
  const data = extractData(result);
  if (!data) {
    showState("Unexpected empty tool result.", true);
    return;
  }
  if (data.error) {
    showState(data.error, true);
    return;
  }
  safeRender(data);
}

async function connectToHost(): Promise<void> {
  const app = new App(
    { name: "cbioportal-forest", version: "1.0.0" },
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
// Bootstrap (with an offline preview path driven by real captured payloads)
// ---------------------------------------------------------------------------

function detectInitialTheme(): "light" | "dark" {
  try {
    if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) return "dark";
  } catch {
    /* ignore */
  }
  return "light";
}

function boot(): void {
  const params = new URLSearchParams(location.search);
  const injected = (window as unknown as { __MCP_PREVIEW__?: ForestData }).__MCP_PREVIEW__;
  if (params.get("preview") === "1" || injected) {
    const theme = params.get("theme");
    applyDocumentTheme(theme === "dark" || theme === "light" ? theme : detectInitialTheme());
    if (injected) {
      deliver({ structuredContent: injected });
      return;
    }
    const which = params.get("case") || "example";
    if (which === "error") {
      deliver({
        structuredContent: {
          error: "Unknown study id(s): nope_2020. Use list_studies(search=...) to find the exact identifier.",
          kind: "cross_study_frequency",
          gene: "TP53",
          studies: [],
        },
      });
      return;
    }
    if (import.meta.env.DEV) {
      void import("./samples").then(({ SAMPLES }) => {
        const sample = SAMPLES[which] as ForestData | undefined;
        if (!sample) {
          showState(`Unknown preview case '${which}'. Try: ${Object.keys(SAMPLES).join(", ")}, error`, true);
          return;
        }
        deliver({ structuredContent: sample });
      });
    } else {
      showState(
        "Offline preview samples are available in dev mode (`npm run dev`). Inject `window.__MCP_PREVIEW__` to preview a built bundle.",
        false,
      );
    }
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
(window as unknown as { renderForest?: typeof renderForest }).renderForest = renderForest;
