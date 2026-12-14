/**
 * cBioPortal MCP — Alteration co-occurrence widget (App / View side).
 *
 * Receives the `alteration_cooccurrence` tool's structured result from the host
 * over the MCP Apps (io.modelcontextprotocol/ui) protocol using the official
 * @modelcontextprotocol/ext-apps `App` SDK, and renders a symmetric gene×gene
 * heatmap as inline SVG. This widget is fully self-contained (no network calls).
 *
 * Each off-diagonal cell is a gene pair, colored by tendency (teal = tend to
 * co-occur, red = tend to be mutually exclusive) with intensity scaled by
 * statistical significance (-log10 q-value). Significant pairs (q < threshold)
 * are marked. The diagonal shows each gene's alteration frequency.
 *
 * Data contract (the tool's structuredContent):
 *   {
 *     study_id, alteration_types: [..], genes: [..],
 *     gene_stats: [{ gene, altered, profiled, freq_pct }],
 *     pairs: [{ gene_a, gene_b, n_both, n_a_only, n_b_only, n_neither,
 *               n_profiled, log2_odds_ratio, p_value, q_value, tendency,
 *               significant }],
 *     n_significant, q_threshold, warnings: [..], notes, error?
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

interface GeneStat {
  gene: string;
  altered: number;
  profiled: number;
  freq_pct: number | null;
}

interface CoocPair {
  gene_a: string;
  gene_b: string;
  n_both: number;
  n_a_only: number;
  n_b_only: number;
  n_neither: number;
  n_profiled: number;
  log2_odds_ratio: number;
  p_value: number | null;
  q_value: number | null;
  tendency: string;
  significant: boolean;
  test?: string;
  n_strata_informative?: number;
  crude?: {
    log2_odds_ratio?: number;
    p_value?: number | null;
    tendency?: string;
  };
}

interface CoocData {
  study_id?: string | null;
  scope?: { label?: string };
  query?: string;
  stratification?: { by?: string; n_strata?: number } | null;
  alteration_types?: string[];
  genes?: string[];
  gene_stats?: GeneStat[];
  pairs?: CoocPair[];
  n_significant?: number;
  q_threshold?: number;
  warnings?: string[];
  notes?: string;
  error?: string;
}

// ---------------------------------------------------------------------------
// Constants / geometry
// ---------------------------------------------------------------------------

const SVGNS = "http://www.w3.org/2000/svg";
const CELL = 34; // cell side in px
const TOP = 92; // header band above the matrix for rotated column labels
const PAD_RIGHT = 12;
const PAD_BOTTOM = 6;
const COOC_TENDENCY = "Co-occurrence";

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
  root.appendChild(el("div", { class: "co-state" + (isError ? " error" : "") }, msg));
}

function errMsg(e: unknown): string {
  if (e && typeof e === "object" && "message" in e) return String((e as { message: unknown }).message);
  return String(e);
}

function cssVarRGB(name: string): [number, number, number] {
  const raw = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const parts = raw.split(",").map((s) => parseInt(s.trim(), 10));
  if (parts.length === 3 && parts.every((n) => Number.isFinite(n))) {
    return [parts[0], parts[1], parts[2]];
  }
  return [245, 245, 247];
}

function mix(a: [number, number, number], b: [number, number, number], t: number): string {
  const r = Math.round(a[0] + (b[0] - a[0]) * t);
  const g = Math.round(a[1] + (b[1] - a[1]) * t);
  const bl = Math.round(a[2] + (b[2] - a[2]) * t);
  return `rgb(${r}, ${g}, ${bl})`;
}

/** Significance strength in [0,1] from a q-value (q=1 -> 0, q<=1e-3 -> 1). */
function strengthFromQ(q: number | null | undefined): number {
  if (q == null || !Number.isFinite(q)) return 0;
  const safe = Math.min(1, Math.max(1e-10, q));
  const s = -Math.log10(safe) / 3; // q=1e-3 -> 1.0
  return Math.min(1, Math.max(0, s));
}

function fmtP(p: number | null | undefined): string {
  if (p == null || !Number.isFinite(p)) return "n/a";
  if (p < 1e-4) return p.toExponential(1);
  return p.toFixed(4);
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
  const tip = el("div", { class: "co-tooltip" });
  wrap.appendChild(tip);
  return {
    show(clientX, clientY, title, rows) {
      tip.replaceChildren();
      tip.appendChild(el("div", { class: "co-tt-title" }, title));
      for (const parts of rows) {
        const row = el("div", { class: "co-tt-row" });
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
      tip.classList.add("co-show");
    },
    hide() {
      tip.classList.remove("co-show");
    },
  };
}

// Merged pathway tracks can have long labels; keep the matrix readable.
const MAX_LABEL_CHARS = 22;

function shortLabel(label: string): string {
  return label.length > MAX_LABEL_CHARS ? label.slice(0, MAX_LABEL_CHARS - 1) + "…" : label;
}

function withTitle(node: SVGElement, text: string): SVGElement {
  const t = document.createElementNS("http://www.w3.org/2000/svg", "title");
  t.textContent = text;
  node.appendChild(t);
  return node;
}

// ---------------------------------------------------------------------------
// Render
// ---------------------------------------------------------------------------

function renderHeader(data: CoocData): void {
  const header = el("div", { class: "co-header" });
  const title = el("div", { class: "co-title" });
  title.appendChild(document.createTextNode("Alteration co-occurrence"));
  header.appendChild(title);

  const genes = data.genes || [];
  const bits: string[] = [];
  const noun = data.query ? "track" : "gene";
  bits.push(`${genes.length} ${noun}${genes.length === 1 ? "" : "s"}`);
  const nPairs = (data.pairs || []).length;
  bits.push(`${nPairs} pair${nPairs === 1 ? "" : "s"}`);
  if (typeof data.n_significant === "number") {
    const thr = data.q_threshold ?? 0.05;
    bits.push(`${data.n_significant} significant (q < ${thr})`);
  }
  if (data.alteration_types && data.alteration_types.length) {
    bits.push(data.alteration_types.join(" / "));
  }
  const where = data.study_id || (data.scope && data.scope.label);
  if (where) bits.push(where);
  if (data.stratification && data.stratification.by) {
    const nStrata = typeof data.stratification.n_strata === "number"
      ? ` (${data.stratification.n_strata} strata)`
      : "";
    bits.push(`stratified by ${data.stratification.by}${nStrata}`);
  }
  header.appendChild(el("div", { class: "co-subtitle" }, bits.join(" · ")));
  root.appendChild(header);
}

function renderLegend(data: CoocData): void {
  const legend = el("div", { class: "co-legend" });
  legend.appendChild(el("span", { class: "co-legend-title" }, "Tendency:"));

  const pale = cssVarRGB("--pale");
  const cooc = cssVarRGB("--cooc");
  const excl = cssVarRGB("--excl");

  const makeGrad = (label: string, base: [number, number, number]) => {
    const item = el("div", { class: "co-legend-item" });
    const grad = el("span", { class: "co-grad" });
    grad.style.background = `linear-gradient(90deg, ${mix(pale, base, 0.12)}, ${mix(pale, base, 1)})`;
    item.appendChild(grad);
    item.appendChild(el("span", undefined, label));
    return item;
  };
  legend.appendChild(makeGrad("Co-occurrence", cooc));
  legend.appendChild(makeGrad("Mutual exclusivity", excl));

  const sig = el("div", { class: "co-legend-item" });
  sig.appendChild(el("span", { class: "co-sig", style: "font-size:13px" }, "✱"));
  const thr = data.q_threshold ?? 0.05;
  sig.appendChild(el("span", undefined, `significant (q < ${thr})`));
  legend.appendChild(sig);

  const diag = el("div", { class: "co-legend-item" });
  const sw = el("span", { class: "co-swatch" });
  sw.style.background = "var(--diag)";
  diag.appendChild(sw);
  diag.appendChild(el("span", undefined, data.query ? "track alteration frequency" : "gene alteration frequency"));
  legend.appendChild(diag);

  legend.appendChild(
    el("span", { class: "co-legend-title" }, "· intensity ∝ −log₁₀(q)"),
  );
  root.appendChild(legend);
}

function renderFooter(data: CoocData): void {
  const warnings = data.warnings || [];
  if (warnings.length) {
    const warn = el("div", { class: "co-warnings" });
    warn.appendChild(document.createTextNode("Notes:"));
    const ul = el("ul");
    warnings.forEach((w) => ul.appendChild(el("li", undefined, w)));
    warn.appendChild(ul);
    root.appendChild(warn);
  }
  if (data.notes) root.appendChild(el("div", { class: "co-notes" }, data.notes));
}

function renderHeatmap(data: CoocData): void {
  clearNode(root);
  renderHeader(data);

  const genes = data.genes || [];
  if (genes.length < 2) {
    root.appendChild(
      el("div", { class: "co-state" }, "At least two genes/tracks are required to plot co-occurrence."),
    );
    renderFooter(data);
    return;
  }

  // Index pairs by unordered key for O(1) cell lookup (stored both orders).
  const pairMap = new Map<string, CoocPair>();
  for (const p of data.pairs || []) {
    pairMap.set(p.gene_a + "\u0000" + p.gene_b, p);
    pairMap.set(p.gene_b + "\u0000" + p.gene_a, p);
  }
  const statMap = new Map<string, GeneStat>();
  for (const g of data.gene_stats || []) statMap.set(g.gene, g);

  const pale = cssVarRGB("--pale");
  const cooc = cssVarRGB("--cooc");
  const excl = cssVarRGB("--excl");

  const n = genes.length;
  const labelW = Math.min(170, Math.max(54, ...genes.map((g) => shortLabel(g).length * 7 + 14)));
  const gridX = labelW;
  // Rotated column labels need a header band about as tall as the longest label.
  const gridY = Math.max(TOP, Math.max(...genes.map((g) => shortLabel(g).length)) * 5.2 + 26);
  const longestLabel = Math.max(...genes.map((g) => shortLabel(g).length));
  const W = gridX + n * CELL + Math.max(PAD_RIGHT, longestLabel * 5.2);
  const H = gridY + n * CELL + PAD_BOTTOM;

  const wrap = el("div", { class: "co-chart-wrap" });
  const tip = makeTooltip(wrap);
  const s = svg("svg", { class: "co-chart", width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img" });

  // Column labels (rotated) along the top.
  const labelCls = data.query ? "co-axis-text" : "co-axis-text co-gene";
  for (let c = 0; c < n; c++) {
    const cx = gridX + c * CELL + CELL / 2;
    const label = svgText(cx, gridY - 6, labelCls, shortLabel(genes[c]), "start");
    label.setAttribute("transform", `rotate(-45 ${cx} ${gridY - 6})`);
    withTitle(label, genes[c]);
    s.appendChild(label);
  }

  // Rows.
  for (let r = 0; r < n; r++) {
    const cy = gridY + r * CELL + CELL / 2;
    // Row label at the left.
    s.appendChild(
      withTitle(svgText(gridX - 8, cy + 4, labelCls, shortLabel(genes[r]), "end"), genes[r]),
    );

    for (let c = 0; c < n; c++) {
      const x = gridX + c * CELL;
      const y = gridY + r * CELL;

      if (r === c) {
        // Diagonal: gene cell with alteration frequency.
        s.appendChild(svg("rect", { class: "co-cell co-diag", x, y, width: CELL, height: CELL, rx: 3 }));
        const stat = statMap.get(genes[r]);
        if (stat && stat.freq_pct != null) {
          s.appendChild(svgText(x + CELL / 2, y + CELL / 2 + 3.5, "co-freq-text", `${stat.freq_pct}%`, "middle"));
        }
        continue;
      }

      const pair = pairMap.get(genes[r] + "\u0000" + genes[c]);
      const cell = svg("rect", { class: "co-cell", x, y, width: CELL, height: CELL, rx: 3 });
      if (!pair) {
        // Pair not evaluated (e.g. no shared profiled samples).
        cell.setAttribute("fill", `rgb(${pale[0]}, ${pale[1]}, ${pale[2]})`);
        cell.setAttribute("fill-opacity", "0.5");
        s.appendChild(cell);
        continue;
      }
      if (pair.tendency === "No association") {
        cell.setAttribute("fill", `rgb(${pale[0]}, ${pale[1]}, ${pale[2]})`);
      } else {
        const strength = strengthFromQ(pair.q_value);
        const base = pair.tendency === COOC_TENDENCY ? cooc : excl;
        cell.setAttribute("fill", mix(pale, base, 0.12 + 0.88 * strength));
      }
      const aLabel = genes[r];
      const bLabel = genes[c];
      const flipped = aLabel !== pair.gene_a;
      const aOnly = flipped ? pair.n_b_only : pair.n_a_only;
      const bOnly = flipped ? pair.n_a_only : pair.n_b_only;
      cell.addEventListener("mouseenter", (ev) => {
        const e = ev as MouseEvent;
        const tipRows: TipPart[][] = [
          [{ b: pair.tendency }, pair.significant ? " (significant)" : ""],
          ["both: ", { b: String(pair.n_both) }, ` · ${aLabel} only: ${aOnly} · ${bLabel} only: ${bOnly}`],
          [`neither: ${pair.n_neither} · profiled: ${pair.n_profiled}`],
          ["log₂ odds ratio: ", { b: String(pair.log2_odds_ratio) }],
          [`p = ${fmtP(pair.p_value)} · q = ${fmtP(pair.q_value)}`],
        ];
        if (pair.test === "cochran_mantel_haenszel") {
          const stratInfo = typeof pair.n_strata_informative === "number"
            ? ` (${pair.n_strata_informative} informative strata)`
            : "";
          tipRows.push([`CMH stratified${stratInfo}`]);
          if (pair.crude) {
            tipRows.push([
              `crude: log₂OR ${pair.crude.log2_odds_ratio ?? "n/a"}, p = ${fmtP(pair.crude.p_value)}`,
            ]);
          }
        }
        tip.show(e.clientX, e.clientY, `${aLabel} ✕ ${bLabel}`, tipRows);
      });
      cell.addEventListener("mouseleave", () => tip.hide());
      s.appendChild(cell);

      if (pair.significant) {
        s.appendChild(svgText(x + CELL / 2, y + CELL / 2 + 4.5, "co-sig", "✱", "middle"));
      }
    }
  }

  wrap.appendChild(s);
  root.appendChild(wrap);
  renderLegend(data);
  renderFooter(data);
}

// ---------------------------------------------------------------------------
// Host wiring (MCP Apps App SDK)
// ---------------------------------------------------------------------------

let lastData: CoocData | null = null;

function extractData(result: unknown): CoocData | null {
  if (!result || typeof result !== "object") return null;
  const r = result as {
    isError?: boolean;
    structuredContent?: unknown;
    content?: Array<{ text?: string }>;
  };
  if (r.structuredContent && typeof r.structuredContent === "object") {
    return r.structuredContent as CoocData;
  }
  const text = (r.content || []).map((c) => (c && c.text) || "").join("").trim();
  if (text) {
    try {
      const parsed = JSON.parse(text);
      if (parsed && typeof parsed === "object") return parsed as CoocData;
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
  const themeChanged = Boolean(ctx.theme);
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) {
    applyHostStyleVariables(ctx.styles.variables as Parameters<typeof applyHostStyleVariables>[0]);
  }
  if (ctx.styles?.css?.fonts) applyHostFonts(ctx.styles.css.fonts);
  if (themeChanged && lastData) safeRender(lastData);
}

function safeRender(data: CoocData): void {
  lastData = data;
  try {
    renderHeatmap(data);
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
    lastData = null;
    showState(data.error, true);
    return;
  }
  safeRender(data);
}

async function connectToHost(): Promise<void> {
  const app = new App(
    { name: "cbioportal-cooccurrence", version: "1.0.0" },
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
  } catch {
    /* ignore */
  }
  return "light";
}

function boot(): void {
  const params = new URLSearchParams(location.search);
  const injected = (window as unknown as { __MCP_PREVIEW__?: CoocData }).__MCP_PREVIEW__;
  if (params.get("preview") === "1" || injected) {
    applyDocumentTheme(detectInitialTheme());
    safeRender(injected || buildSampleData());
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
(window as unknown as { renderHeatmap?: typeof renderHeatmap }).renderHeatmap = renderHeatmap;

// ---------------------------------------------------------------------------
// Sample data for offline preview (?preview=1) — synthetic, not a live query
// ---------------------------------------------------------------------------

function buildSampleData(): CoocData {
  const genes = ["TP53", "PIK3CA", "GATA3", "CDH1", "MAP3K1", "PTEN"];
  const stats: GeneStat[] = [
    { gene: "TP53", altered: 360, profiled: 1000, freq_pct: 36 },
    { gene: "PIK3CA", altered: 340, profiled: 1000, freq_pct: 34 },
    { gene: "GATA3", altered: 120, profiled: 1000, freq_pct: 12 },
    { gene: "CDH1", altered: 130, profiled: 1000, freq_pct: 13 },
    { gene: "MAP3K1", altered: 80, profiled: 1000, freq_pct: 8 },
    { gene: "PTEN", altered: 60, profiled: 1000, freq_pct: 6 },
  ];
  const raw: Array<[string, string, string, number, number]> = [
    // gene_a, gene_b, tendency, log2_or, q
    ["TP53", "PIK3CA", "Mutual exclusivity", -1.2, 0.0008],
    ["TP53", "GATA3", "Mutual exclusivity", -0.9, 0.02],
    ["TP53", "CDH1", "Co-occurrence", 0.4, 0.4],
    ["TP53", "MAP3K1", "Mutual exclusivity", -0.6, 0.18],
    ["TP53", "PTEN", "Co-occurrence", 0.3, 0.6],
    ["PIK3CA", "GATA3", "Co-occurrence", 1.1, 0.004],
    ["PIK3CA", "CDH1", "Co-occurrence", 0.8, 0.05],
    ["PIK3CA", "MAP3K1", "Co-occurrence", 0.9, 0.03],
    ["PIK3CA", "PTEN", "Co-occurrence", 0.2, 0.7],
    ["GATA3", "CDH1", "Co-occurrence", 0.5, 0.3],
    ["GATA3", "MAP3K1", "Co-occurrence", 1.4, 0.009],
    ["GATA3", "PTEN", "Mutual exclusivity", -0.4, 0.5],
    ["CDH1", "MAP3K1", "Co-occurrence", 0.3, 0.55],
    ["CDH1", "PTEN", "Co-occurrence", 0.6, 0.25],
    ["MAP3K1", "PTEN", "Co-occurrence", 0.7, 0.4],
  ];
  const pairs: CoocPair[] = raw.map(([a, b, tendency, lor, q]) => ({
    gene_a: a,
    gene_b: b,
    n_both: 40,
    n_a_only: 60,
    n_b_only: 50,
    n_neither: 850,
    n_profiled: 1000,
    log2_odds_ratio: lor,
    p_value: q / 2,
    q_value: q,
    tendency,
    significant: q < 0.05,
  }));
  return {
    study_id: "brca_tcga_pan_can_atlas_2018",
    alteration_types: ["mutation", "amplification", "deep_deletion", "structural_variant"],
    genes,
    gene_stats: stats,
    pairs,
    n_significant: pairs.filter((p) => p.significant).length,
    q_threshold: 0.05,
    warnings: [],
    notes:
      "Sample preview data (synthetic). Each cell is a gene pair scored by a " +
      "two-sided Fisher exact test; color shows tendency and intensity shows significance.",
  };
}
