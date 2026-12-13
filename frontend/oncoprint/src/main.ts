/**
 * cBioPortal MCP — OncoPrint widget (App / View side).
 *
 * Receives the `oncoprint` tool's structured result from the host over the MCP
 * Apps (io.modelcontextprotocol/ui) protocol using the official
 * @modelcontextprotocol/ext-apps `App` SDK, and renders a self-contained
 * OncoPrint matrix (inline SVG, no external network calls).
 *
 * Data contract (the tool's structuredContent):
 *   {
 *     study_id,
 *     genes: [string],                 // row order (most-altered first)
 *     samples: [string],               // column order (MemoSort)
 *     alteration_types: [string],
 *     cells: { gene: { sample: { cna: "amp"|"deepdel"|null, mut: <class>|null, sv: bool } } },
 *     not_profiled: { gene: [sample] },
 *     gene_stats: [{ gene, altered, profiled, freq_pct, by_type }],
 *     clinical_tracks: [{ name, label, kind: "categorical"|"numeric", values: { sample: value } }],
 *     n_samples_total, n_samples_shown,
 *     warnings: [..], notes, error?
 *   }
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

interface Cell {
  cna?: "amp" | "deepdel" | null;
  mut?: string | null;
  sv?: boolean;
}

interface GeneStat {
  gene: string;
  altered: number;
  profiled: number;
  freq_pct: number | null;
  by_type?: Record<string, number>;
}

interface Track {
  name: string;
  label: string;
  kind: "categorical" | "numeric";
  values: Record<string, string>;
}

interface Exclusion {
  track: string;
  gene: string;
  exclusion: string;
  events_removed: number;
  samples_removed: number;
}

interface OncoData {
  study_id?: string | null;
  scope?: { label?: string; n_studies?: number };
  query?: string;
  exclusions?: Exclusion[];
  mutation_classes?: string;
  genes?: string[];
  samples?: string[];
  alteration_types?: string[];
  cells?: Record<string, Record<string, Cell>>;
  not_profiled?: Record<string, string[]>;
  gene_stats?: GeneStat[];
  clinical_tracks?: Track[];
  n_samples_total?: number;
  n_samples_shown?: number;
  warnings?: string[];
  notes?: string;
  error?: string;
}

// Fixed alteration colors (consistent across themes, mirroring cBioPortal).
const MUT_COLORS: Record<string, string> = {
  missense: "#2e8b57",
  truncating: "var(--mut-truncating)",
  inframe: "#b8860b",
  other: "#8a6d3b",
  // mutation_classes="collapsed": one class for every mutation type.
  mutation: "#2e8b57",
};
const MUT_LABELS: Record<string, string> = {
  missense: "Missense mutation",
  truncating: "Truncating mutation",
  inframe: "Inframe mutation",
  other: "Other mutation",
  mutation: "Mutation",
};
// Row labels longer than this are truncated (full text in the tooltip).
const MAX_LABEL_CHARS = 34;

function shortLabel(label: string): string {
  return label.length > MAX_LABEL_CHARS ? label.slice(0, MAX_LABEL_CHARS - 1) + "…" : label;
}
const CNA_COLORS = { amp: "#d8302f", deepdel: "#2a5db0" };
const SV_COLOR = "#6a1b9a";
const TRACK_PALETTE = [
  "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
  "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf",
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

function svgText(x: number, y: number, cls: string, text: string, anchor = "start"): SVGElement {
  const t = svg("text", { class: cls, x, y, "text-anchor": anchor });
  t.textContent = text;
  return t;
}

function clear(): void {
  while (root.firstChild) root.removeChild(root.firstChild);
}

function showState(msg: string, isError: boolean): void {
  clear();
  root.appendChild(el("div", { class: "op-state" + (isError ? " error" : "") }, msg));
}

function errMsg(e: unknown): string {
  if (e && typeof e === "object" && "message" in e) return String((e as { message: unknown }).message);
  return String(e);
}

function lerpBlue(t: number): string {
  const a = [207, 226, 243], b = [31, 78, 121];
  const c = a.map((v, i) => Math.round(v + (b[i] - v) * Math.max(0, Math.min(1, t))));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}

// Layout constants (px). LEFT is widened per payload to fit the row labels.
const MIN_LEFT = 96;
const MAX_LEFT = 250;
const RIGHT = 56;
const ROW_H = 20;
const CELL_H = 18;
const TRACK_H = 16;
const TRACK_CELL_H = 14;
const TRACK_GAP = 10;
const MATRIX_TOP = 8;
const PLOT_W_MAX = 640;

// ---------------------------------------------------------------------------
// Rendering
// ---------------------------------------------------------------------------

function renderOncoprint(data: OncoData): void {
  if (!data || data.error) {
    showState(data && data.error ? data.error : "No data available.", true);
    return;
  }
  const genes = data.genes || [];
  const samples = data.samples || [];
  if (!genes.length || !samples.length) {
    showState("No alterations to display for this cohort.", false);
    return;
  }

  const cells = data.cells || {};
  const notProfiled = data.not_profiled || {};
  const tracks = data.clinical_tracks || [];
  const statByGene: Record<string, GeneStat> = {};
  for (const s of data.gene_stats || []) statByGene[s.gene] = s;

  // Per-gene "not profiled" lookup as sets.
  const npSets: Record<string, Set<string>> = {};
  for (const g of genes) npSets[g] = new Set(notProfiled[g] || []);

  clear();

  // Header
  const header = el("div", { class: "op-header" });
  const where = data.study_id || (data.scope && data.scope.label) || "";
  header.appendChild(el("div", { class: "op-title" }, "OncoPrint" + (where ? " — " + where : "")));
  const shown = data.n_samples_shown ?? samples.length;
  const total = data.n_samples_total ?? samples.length;
  const sampText = shown < total ? `${shown} of ${total} samples` : `${total} samples`;
  const rowNoun = data.query ? "tracks" : "genes";
  header.appendChild(
    el("div", { class: "op-subtitle" }, `${genes.length} ${rowNoun} × ${sampText}`),
  );
  root.appendChild(header);

  const trackLabels = genes.concat(tracks.map((t) => t.label));
  const longest = trackLabels.reduce((mx, g) => Math.max(mx, shortLabel(g).length), 0);
  const LEFT = Math.max(MIN_LEFT, Math.min(MAX_LEFT, 16 + longest * 6.6));

  // Geometry
  const cellW = Math.max(3, Math.min(16, Math.floor(PLOT_W_MAX / samples.length)));
  const gap = cellW >= 8 ? 1 : 0;
  const cw = cellW - gap;
  const plotW = cellW * samples.length;
  const matrixH = genes.length * ROW_H;
  const tracksTop = MATRIX_TOP + matrixH + (tracks.length ? TRACK_GAP : 0);
  const tracksH = tracks.length * TRACK_H;
  const W = LEFT + plotW + RIGHT;
  const H = tracksTop + tracksH + 4;

  const X = (col: number): number => LEFT + col * cellW;

  const wrap = el("div", { class: "op-chart-wrap" });
  const chart = svg("svg", {
    class: "op-chart", width: W, height: H, viewBox: "0 0 " + W + " " + H,
    role: "img", "aria-label": "OncoPrint alteration matrix",
  }) as SVGSVGElement;

  // --- Matrix cells --------------------------------------------------------
  genes.forEach((gene, gi) => {
    const rowCells = cells[gene] || {};
    const npSet = npSets[gene];
    const y = MATRIX_TOP + gi * ROW_H;
    samples.forEach((sid, si) => {
      const x = X(si);
      const cell = rowCells[sid];
      const np = !cell && npSet.has(sid);
      // Base fill: not-profiled gray, CNA color, or empty.
      let base = "var(--cell-empty)";
      if (np) base = "var(--cell-np)";
      else if (cell && cell.cna === "amp") base = CNA_COLORS.amp;
      else if (cell && cell.cna === "deepdel") base = CNA_COLORS.deepdel;
      chart.appendChild(svg("rect", { x, y, width: cw, height: CELL_H, fill: base }));
      if (cell && cell.mut) {
        chart.appendChild(svg("rect", {
          x, y: y + CELL_H * 0.33, width: cw, height: CELL_H * 0.34,
          fill: MUT_COLORS[cell.mut] || MUT_COLORS.other,
        }));
      }
      if (cell && cell.sv) {
        const sw = Math.max(1, cw * 0.3);
        chart.appendChild(svg("rect", {
          x: x + (cw - sw) / 2, y, width: sw, height: CELL_H, fill: SV_COLOR,
        }));
      }
    });
    // Gene / track label (+ full label on hover) + frequency.
    const label = svgText(LEFT - 6, y + CELL_H * 0.72, "op-gene-label", shortLabel(gene), "end");
    const titleEl = document.createElementNS(SVGNS, "title");
    titleEl.textContent = gene;
    label.appendChild(titleEl);
    chart.appendChild(label);
    const st = statByGene[gene];
    if (st && st.freq_pct != null) {
      chart.appendChild(svgText(LEFT + plotW + 6, y + CELL_H * 0.72, "op-freq-label", st.freq_pct + "%"));
    }
  });

  // --- Clinical tracks -----------------------------------------------------
  const trackColor: Array<(sid: string) => string | null> = [];
  const trackLegends: Array<{ track: Track; entries: Array<[string, string]>; more: number }> = [];
  tracks.forEach((track, ti) => {
    const y = tracksTop + ti * TRACK_H;
    let colorFor: (sid: string) => string | null;
    if (track.kind === "numeric") {
      const nums = Object.values(track.values).map(Number).filter((n) => !isNaN(n));
      const min = Math.min.apply(null, nums.length ? nums : [0]);
      const max = Math.max.apply(null, nums.length ? nums : [1]);
      const span = max - min || 1;
      colorFor = (sid) => {
        const v = track.values[sid];
        if (v == null) return null;
        const n = Number(v);
        return isNaN(n) ? null : lerpBlue((n - min) / span);
      };
      trackLegends.push({ track, entries: [[`${min}`, lerpBlue(0)], [`${max}`, lerpBlue(1)]], more: 0 });
    } else {
      const distinct: string[] = [];
      for (const sid of samples) {
        const v = track.values[sid];
        if (v != null && distinct.indexOf(v) === -1) distinct.push(v);
      }
      const cmap: Record<string, string> = {};
      distinct.forEach((v, i) => { cmap[v] = TRACK_PALETTE[i % TRACK_PALETTE.length]; });
      colorFor = (sid) => {
        const v = track.values[sid];
        return v != null ? cmap[v] : null;
      };
      const entries = distinct.slice(0, 8).map((v) => [v, cmap[v]] as [string, string]);
      trackLegends.push({ track, entries, more: Math.max(0, distinct.length - 8) });
    }
    trackColor.push(colorFor);

    samples.forEach((sid, si) => {
      const fill = colorFor(sid) || "var(--cell-empty)";
      chart.appendChild(svg("rect", { x: X(si), y, width: cw, height: TRACK_CELL_H, fill }));
    });
    const trackLabel = svgText(LEFT - 6, y + TRACK_CELL_H * 0.78, "op-track-label", shortLabel(track.label), "end");
    const trackTitle = document.createElementNS(SVGNS, "title");
    trackTitle.textContent = track.label;
    trackLabel.appendChild(trackTitle);
    chart.appendChild(trackLabel);
  });

  // --- Hover layer (column highlight + tooltip) ----------------------------
  const colHi = svg("rect", {
    class: "op-col-hi", y: MATRIX_TOP, width: cw, height: tracksTop + tracksH - MATRIX_TOP,
  }) as SVGRectElement;
  colHi.style.display = "none";
  chart.appendChild(colHi);

  const hit = svg("rect", {
    class: "op-hit", x: LEFT, y: MATRIX_TOP, width: plotW, height: tracksTop + tracksH - MATRIX_TOP,
  }) as SVGRectElement;
  chart.appendChild(hit);

  wrap.appendChild(chart);
  const tip = el("div", { class: "op-tooltip" });
  wrap.appendChild(tip);
  root.appendChild(wrap);

  function describeCell(gene: string, sid: string): Array<[string, string]> {
    const rows: Array<[string, string]> = [];
    const cell = (cells[gene] || {})[sid];
    if (!cell && npSets[gene].has(sid)) {
      rows.push(["var(--cell-np)", "Not profiled"]);
      return rows;
    }
    if (cell) {
      if (cell.cna === "amp") rows.push([CNA_COLORS.amp, "Amplification"]);
      if (cell.cna === "deepdel") rows.push([CNA_COLORS.deepdel, "Deep deletion"]);
      if (cell.mut) rows.push([MUT_COLORS[cell.mut] || MUT_COLORS.other, MUT_LABELS[cell.mut] || "Mutation"]);
      if (cell.sv) rows.push([SV_COLOR, "Structural variant"]);
    }
    if (!rows.length) rows.push(["var(--cell-empty)", "No alteration"]);
    return rows;
  }

  function hideHover(): void {
    colHi.style.display = "none";
    tip.classList.remove("op-show");
  }

  function onMove(ev: PointerEvent): void {
    const ctm = chart.getScreenCTM();
    if (!ctm) return;
    const vp = new DOMPoint(ev.clientX, ev.clientY).matrixTransform(ctm.inverse());
    const col = Math.floor((vp.x - LEFT) / cellW);
    if (col < 0 || col >= samples.length) { hideHover(); return; }
    const sid = samples[col];

    colHi.setAttribute("x", String(X(col)));
    colHi.style.display = "";

    tip.replaceChildren();
    tip.appendChild(el("div", { class: "op-tt-title" }, sid));

    if (vp.y < MATRIX_TOP + matrixH) {
      const gi = Math.floor((vp.y - MATRIX_TOP) / ROW_H);
      if (gi >= 0 && gi < genes.length) {
        const gene = genes[gi];
        tip.appendChild(el("div", { class: "op-tt-title" }, gene));
        for (const [color, label] of describeCell(gene, sid)) {
          const row = el("div", { class: "op-tt-row" });
          row.appendChild(el("span", { class: "op-tt-swatch", style: "background:" + color }));
          row.appendChild(el("span", undefined, label));
          tip.appendChild(row);
        }
      }
    } else if (tracks.length) {
      const ti = Math.floor((vp.y - tracksTop) / TRACK_H);
      if (ti >= 0 && ti < tracks.length) {
        const track = tracks[ti];
        const v = track.values[sid];
        const row = el("div", { class: "op-tt-row" });
        row.appendChild(el("span", { class: "op-tt-swatch", style: "background:" + (trackColor[ti](sid) || "var(--cell-empty)") }));
        row.appendChild(el("span", undefined, track.label + ": " + (v != null ? v : "n/a")));
        tip.appendChild(row);
      }
    }

    const wrapRect = wrap.getBoundingClientRect();
    let left = ev.clientX - wrapRect.left + wrap.scrollLeft;
    left = Math.min(wrap.scrollWidth - 8, Math.max(8, left));
    tip.style.left = left + "px";
    tip.style.top = (ev.clientY - wrapRect.top) + "px";
    tip.classList.add("op-show");
  }

  hit.addEventListener("pointermove", onMove);
  hit.addEventListener("pointerdown", onMove);
  hit.addEventListener("pointerleave", hideHover);

  // --- Legend --------------------------------------------------------------
  const present = {
    missense: false, truncating: false, inframe: false, other: false, mutation: false,
    amp: false, deepdel: false, sv: false, np: false,
  };
  for (const gene of genes) {
    for (const sid in cells[gene] || {}) {
      const c = cells[gene][sid];
      if (c.mut && c.mut in present) (present as Record<string, boolean>)[c.mut] = true;
      if (c.cna === "amp") present.amp = true;
      if (c.cna === "deepdel") present.deepdel = true;
      if (c.sv) present.sv = true;
    }
    if ((notProfiled[gene] || []).length) present.np = true;
  }

  const legend = el("div", { class: "op-legend" });
  const altItems: Array<[boolean, string, string]> = [
    [present.missense, MUT_COLORS.missense, "Missense"],
    [present.truncating, MUT_COLORS.truncating, "Truncating"],
    [present.inframe, MUT_COLORS.inframe, "Inframe"],
    [present.other, MUT_COLORS.other, "Other mutation"],
    [present.mutation, MUT_COLORS.mutation, "Mutation (all types)"],
    [present.amp, CNA_COLORS.amp, "Amplification"],
    [present.deepdel, CNA_COLORS.deepdel, "Deep deletion"],
    [present.sv, SV_COLOR, "Structural variant"],
    [present.np, "var(--cell-np)", "Not profiled"],
  ];
  if (altItems.some(([show]) => show)) {
    const altGroup = el("div", { class: "op-legend-group" });
    altGroup.appendChild(el("span", { class: "op-legend-title" }, "Alterations:"));
    for (const [show, color, label] of altItems) {
      if (!show) continue;
      const item = el("div", { class: "op-legend-item" });
      item.appendChild(el("span", { class: "op-swatch", style: "background:" + color }));
      item.appendChild(el("span", undefined, label));
      altGroup.appendChild(item);
    }
    legend.appendChild(altGroup);
  }

  for (const tl of trackLegends) {
    const group = el("div", { class: "op-legend-group" });
    group.appendChild(el("span", { class: "op-legend-title" }, tl.track.label + ":"));
    for (const [label, color] of tl.entries) {
      const item = el("div", { class: "op-legend-item" });
      item.appendChild(el("span", { class: "op-swatch", style: "background:" + color }));
      item.appendChild(el("span", undefined, label));
      group.appendChild(item);
    }
    if (tl.more > 0) group.appendChild(el("span", { class: "op-legend-title" }, `+${tl.more} more`));
    legend.appendChild(group);
  }
  root.appendChild(legend);

  // The parsed query and what each exclusion removed, so the matrix can be checked
  // against the request rather than taken on trust.
  if (data.query) {
    const q = el("div", { class: "op-query" });
    q.appendChild(el("span", { class: "op-legend-title" }, "Query:"));
    q.appendChild(el("code", undefined, data.query.replace(/\n/g, "; ")));
    root.appendChild(q);
  }
  if (data.exclusions && data.exclusions.length) {
    const ex = el("div", { class: "op-query" });
    ex.appendChild(el("span", { class: "op-legend-title" }, "Exclusions:"));
    ex.appendChild(
      document.createTextNode(
        data.exclusions
          .map((x) => `${x.gene} ${x.exclusion} removed ${x.events_removed} event(s), ${x.samples_removed} sample(s)`)
          .join("; "),
      ),
    );
    root.appendChild(ex);
  }

  // Warnings + notes
  if (data.warnings && data.warnings.length) {
    const warn = el("div", { class: "op-warnings" });
    warn.appendChild(document.createTextNode("Notes:"));
    const ul = el("ul");
    data.warnings.forEach((w) => ul.appendChild(el("li", undefined, w)));
    warn.appendChild(ul);
    root.appendChild(warn);
  }
  if (data.notes) {
    root.appendChild(el("div", { class: "op-notes" }, data.notes));
  }
}

// ---------------------------------------------------------------------------
// Host wiring (MCP Apps App SDK)
// ---------------------------------------------------------------------------

function extractData(result: unknown): OncoData | null {
  if (!result || typeof result !== "object") return null;
  const r = result as {
    isError?: boolean;
    structuredContent?: unknown;
    content?: Array<{ text?: string }>;
  };
  if (r.structuredContent && typeof r.structuredContent === "object") {
    return r.structuredContent as OncoData;
  }
  const text = (r.content || []).map((c) => (c && c.text) || "").join("").trim();
  if (text) {
    try {
      const parsed = JSON.parse(text);
      if (parsed && typeof parsed === "object") return parsed as OncoData;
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
    renderOncoprint(data);
  } catch (e) {
    showState("Render error: " + errMsg(e), true);
  }
}

async function connectToHost(): Promise<void> {
  const app = new App(
    { name: "cbioportal-oncoprint", version: "1.0.0" },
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
  const injected = (window as unknown as { __MCP_PREVIEW__?: OncoData }).__MCP_PREVIEW__;
  if (params.get("preview") === "1" || injected) {
    applyDocumentTheme(detectInitialTheme());
    renderOncoprint(injected || buildSampleData());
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
(window as unknown as { renderOncoprint?: typeof renderOncoprint }).renderOncoprint = renderOncoprint;

// ---------------------------------------------------------------------------
// Sample data for offline preview (?preview=1) — synthetic, not a live query
// ---------------------------------------------------------------------------

function buildSampleData(): OncoData {
  const genes = ["TP53", "PIK3CA", "KRAS", "PTEN", "BRAF"];
  const n = 48;
  const samples: string[] = [];
  for (let i = 0; i < n; i++) samples.push("sample_" + (i + 1));

  const cells: Record<string, Record<string, Cell>> = {};
  const notProfiled: Record<string, string[]> = {};
  const muts = ["missense", "truncating", "inframe", "other"];
  genes.forEach((gene, gi) => {
    cells[gene] = {};
    notProfiled[gene] = [];
    samples.forEach((sid, si) => {
      const roll = (si * 7 + gi * 13) % 100;
      const freqCut = 55 - gi * 9; // higher rows more altered (staircase)
      if (roll < 4) { notProfiled[gene].push(sid); return; }
      if (roll < freqCut) {
        const c: Cell = { cna: null, mut: null, sv: false };
        const kind = roll % 5;
        if (kind === 0) c.cna = "amp";
        else if (kind === 1) c.cna = "deepdel";
        else if (kind === 4) c.sv = true;
        else c.mut = muts[(si + gi) % muts.length];
        if (kind === 2) c.mut = muts[(si) % muts.length]; // some CNA+mut combos
        cells[gene][sid] = c;
      }
    });
  });

  const cancerTypes = ["BRCA", "LUAD", "COAD"];
  const cancerVals: Record<string, string> = {};
  const ageVals: Record<string, string> = {};
  samples.forEach((sid, si) => {
    cancerVals[sid] = cancerTypes[si % cancerTypes.length];
    ageVals[sid] = String(35 + ((si * 3) % 50));
  });

  const geneStats: GeneStat[] = genes.map((gene) => {
    const altered = Object.keys(cells[gene]).length;
    return {
      gene, altered, profiled: n - notProfiled[gene].length,
      freq_pct: Math.round((altered / n) * 1000) / 10,
      by_type: {},
    };
  });

  return {
    study_id: "brca_tcga_pan_can_atlas_2018",
    genes, samples,
    alteration_types: ["mutation", "amplification", "deep_deletion", "structural_variant"],
    cells, not_profiled: notProfiled,
    gene_stats: geneStats,
    clinical_tracks: [
      { name: "CANCER_TYPE", label: "Cancer Type", kind: "categorical", values: cancerVals },
      { name: "AGE", label: "Age", kind: "numeric", values: ageVals },
    ],
    n_samples_total: n, n_samples_shown: n,
    warnings: [],
    notes: "Sample preview data (synthetic — not from a live cBioPortal query).",
  };
}
