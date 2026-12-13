/**
 * cBioPortal MCP — Mutation lollipop widget (App / View side).
 *
 * Receives the `mutation_diagram` tool's structured result from the host over
 * the MCP Apps (io.modelcontextprotocol/ui) protocol using the official
 * @modelcontextprotocol/ext-apps `App` SDK, and renders a lollipop diagram as
 * inline SVG.
 *
 * Unlike the other cBioPortal widgets, this one makes a network call: it fetches
 * the gene's canonical-transcript protein length and Pfam domains from Genome
 * Nexus (allowed via the tool's CSP connect-src allowlist, see ui.py). If that
 * fetch fails, it falls back to a domain-less backbone scaled to the highest
 * observed mutation position.
 *
 * Data contract (the tool's structuredContent):
 *   {
 *     study_id, gene,
 *     mutations: [{ protein_change, position, count, class, types }],
 *     class_counts: { <class>: n },
 *     n_samples_mutated, protein_change_count, unmapped_count, max_position,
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

type MutClass = "missense" | "truncating" | "inframe" | "other";

interface LolliMut {
  protein_change: string;
  position: number;
  count: number;
  class: MutClass;
  types?: string[];
}

interface Region {
  label?: string;
  ranges?: number[][];
  n_samples_in_region?: number;
  n_samples_mutated_anywhere?: number;
  pct_of_mutated_samples?: number | null;
  protein_length?: number | null;
}

interface LollipopData {
  study_id?: string | null;
  scope?: { label?: string };
  region?: Region | null;
  gene?: string;
  mutations?: LolliMut[];
  class_counts?: Record<string, number>;
  n_samples_mutated?: number;
  protein_change_count?: number;
  unmapped_count?: number;
  max_position?: number | null;
  warnings?: string[];
  notes?: string;
  error?: string;
}

interface PfamDomain {
  pfamDomainId: string;
  pfamDomainStart: number;
  pfamDomainEnd: number;
  name?: string;
  description?: string;
}

interface Transcript {
  proteinLength?: number;
  pfamDomains?: PfamDomain[];
  transcriptId?: string;
  uniprotId?: string;
}

type DomainState = "pending" | "ok" | "failed";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

// Fixed mutation-class colors (consistent across themes, matching the OncoPrint
// widget so the two visualizations agree).
const MUT_COLORS: Record<MutClass, string> = {
  missense: "#2e8b57",
  truncating: "var(--mut-truncating)",
  inframe: "#b8860b",
  other: "#8a6d3b",
};
const MUT_LABELS: Record<MutClass, string> = {
  missense: "Missense",
  truncating: "Truncating",
  inframe: "Inframe",
  other: "Other",
};
const MUT_ORDER: MutClass[] = ["missense", "truncating", "inframe", "other"];

// Palette for Pfam domain rectangles (distinct, theme-independent).
const DOMAIN_PALETTE = [
  "#2986cc", "#e69138", "#6aa84f", "#a64d79", "#674ea7",
  "#16967a", "#cc4125", "#b59f00", "#45818e", "#85650d",
];

const SVGNS = "http://www.w3.org/2000/svg";
const GENOME_NEXUS = "https://www.genomenexus.org";

// Plot geometry.
const W = 720;
const M = { left: 48, right: 18, top: 42, bottom: 26 };
const PLOT_W = W - M.left - M.right;
const STEM_MAX_H = 135;
const BACKBONE_H = 11;
const DOMAIN_H = 16;
const R_MIN = 3;
const R_MAX = 12;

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

function clearNode(node: HTMLElement): void {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function showState(msg: string, isError: boolean): void {
  clearNode(root);
  root.appendChild(el("div", { class: "ll-state" + (isError ? " error" : "") }, msg));
}

function errMsg(e: unknown): string {
  if (e && typeof e === "object" && "message" in e) return String((e as { message: unknown }).message);
  return String(e);
}

function linMap(v: number, d0: number, d1: number, r0: number, r1: number): number {
  if (d1 === d0) return (r0 + r1) / 2;
  return r0 + ((v - d0) * (r1 - r0)) / (d1 - d0);
}

/** Evenly spaced "nice" integer ticks across [0, max] for the count axis. */
function countTicks(max: number, target = 4): number[] {
  if (max <= 0) return [0];
  const raw = max / target;
  const pow = Math.pow(10, Math.floor(Math.log10(raw)));
  const frac = raw / pow;
  const step = (frac < 1.5 ? 1 : frac < 3 ? 2 : frac < 7 ? 5 : 10) * pow;
  const ticks: number[] = [];
  for (let v = 0; v <= max + step * 0.5; v += step) ticks.push(Math.round(v));
  return ticks;
}

/** Position-axis ticks: multiples of a nice step within [1, length], plus length. */
function positionTicks(length: number, target = 6): number[] {
  const raw = length / target;
  const pow = Math.pow(10, Math.floor(Math.log10(Math.max(1, raw))));
  const frac = raw / pow;
  const step = (frac < 1.5 ? 1 : frac < 3 ? 2 : frac < 7 ? 5 : 10) * pow;
  const ticks: number[] = [1];
  for (let v = step; v < length - step * 0.35; v += step) ticks.push(Math.round(v));
  ticks.push(length);
  return ticks;
}

// ---------------------------------------------------------------------------
// Tooltip
// ---------------------------------------------------------------------------

interface TipRow {
  color?: string;
  label: string;
}

interface Tooltip {
  show(clientX: number, clientY: number, title: string, rows: TipRow[], desc?: string): void;
  hide(): void;
}

function makeTooltip(wrap: HTMLElement): Tooltip {
  const tip = el("div", { class: "ll-tooltip" });
  wrap.appendChild(tip);
  return {
    show(clientX, clientY, title, rows, desc) {
      tip.replaceChildren();
      tip.appendChild(el("div", { class: "ll-tt-title" }, title));
      for (const r of rows) {
        const row = el("div", { class: "ll-tt-row" });
        if (r.color) row.appendChild(el("span", { class: "ll-tt-swatch", style: "background:" + r.color }));
        row.appendChild(el("span", undefined, r.label));
        tip.appendChild(row);
      }
      if (desc) tip.appendChild(el("div", { class: "ll-tt-desc" }, desc));
      const rect = wrap.getBoundingClientRect();
      let left = clientX - rect.left + wrap.scrollLeft;
      left = Math.min(wrap.scrollWidth - 8, Math.max(8, left));
      tip.style.left = left + "px";
      tip.style.top = clientY - rect.top + "px";
      tip.classList.add("ll-show");
    },
    hide() {
      tip.classList.remove("ll-show");
    },
  };
}

// ---------------------------------------------------------------------------
// Genome Nexus fetch (the gene's canonical transcript: protein length + Pfam)
// ---------------------------------------------------------------------------

const FETCH_TIMEOUT_MS = 8000;

async function fetchJson<T>(url: string, parentSignal?: AbortSignal): Promise<T | null> {
  const controller = new AbortController();
  const onParentAbort = (): void => controller.abort();
  if (parentSignal) {
    if (parentSignal.aborted) return null;
    parentSignal.addEventListener("abort", onParentAbort, { once: true });
  }
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const r = await fetch(url, {
      headers: { Accept: "application/json" },
      signal: controller.signal,
    });
    if (!r.ok) return null;
    return (await r.json()) as T;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
    if (parentSignal) parentSignal.removeEventListener("abort", onParentAbort);
  }
}

async function fetchTranscript(gene: string, signal?: AbortSignal): Promise<Transcript | null> {
  const g = encodeURIComponent(gene);
  const t = await fetchJson<Transcript>(
    `${GENOME_NEXUS}/ensembl/canonical-transcript/hgnc/${g}?isoformOverrideSource=mskcc`,
    signal,
  );
  if (!t || !t.proteinLength || t.proteinLength <= 0) return null;
  // Enrich domains with human-readable Pfam names (best-effort, in parallel).
  const domains = t.pfamDomains || [];
  const ids = Array.from(new Set(domains.map((d) => d.pfamDomainId)));
  const fetched = await Promise.all(
    ids.map((id) =>
      fetchJson<{ pfamAccession?: string; name?: string; description?: string }>(
        `${GENOME_NEXUS}/pfam/domain/${encodeURIComponent(id)}`,
        signal,
      ),
    ),
  );
  const nameMap = new Map<string, { name?: string; description?: string }>();
  ids.forEach((id, i) => {
    const f = fetched[i];
    if (f) nameMap.set(id, { name: f.name, description: f.description });
  });
  domains.forEach((d) => {
    const n = nameMap.get(d.pfamDomainId);
    if (n) {
      d.name = n.name;
      d.description = n.description;
    }
  });
  return t;
}

// ---------------------------------------------------------------------------
// Render
// ---------------------------------------------------------------------------

function renderHeader(data: LollipopData, transcript: Transcript | null): void {
  const header = el("div", { class: "ll-header" });
  const title = el("div", { class: "ll-title" });
  title.appendChild(document.createTextNode("Mutation lollipop — "));
  title.appendChild(el("span", { class: "ll-gene" }, data.gene || "gene"));
  header.appendChild(title);

  const bits: string[] = [];
  if (typeof data.n_samples_mutated === "number") {
    bits.push(`${data.n_samples_mutated.toLocaleString("en-US")} mutated sample${data.n_samples_mutated === 1 ? "" : "s"}`);
  }
  if (typeof data.protein_change_count === "number") {
    bits.push(`${data.protein_change_count.toLocaleString("en-US")} distinct protein change${data.protein_change_count === 1 ? "" : "s"}`);
  }
  if (transcript?.proteinLength) {
    bits.push(`${transcript.proteinLength.toLocaleString("en-US")} aa`);
  }
  if (transcript?.transcriptId) bits.push(transcript.transcriptId);
  const where = data.study_id || (data.scope && data.scope.label);
  if (where) bits.push(where);
  if (bits.length) header.appendChild(el("div", { class: "ll-subtitle" }, bits.join(" · ")));
  const r = data.region;
  if (r && r.label) {
    const inside = r.n_samples_in_region ?? 0;
    const anywhere = r.n_samples_mutated_anywhere ?? 0;
    const pct = r.pct_of_mutated_samples != null ? ` (${r.pct_of_mutated_samples}%)` : "";
    header.appendChild(
      el(
        "div",
        { class: "ll-region-note" },
        `Filtered to ${r.label}: ${inside} of ${anywhere} mutated samples${pct}; only mutations in the shaded region are drawn.`,
      ),
    );
  }
  root.appendChild(header);
}

function renderLegend(data: LollipopData): void {
  const counts = data.class_counts || {};
  const present = MUT_ORDER.filter((c) => (counts[c] || 0) > 0);
  if (!present.length) return;
  const legend = el("div", { class: "ll-legend" });
  legend.appendChild(el("span", { class: "ll-legend-title" }, "Mutation type:"));
  for (const c of present) {
    const item = el("div", { class: "ll-legend-item" });
    item.appendChild(el("span", { class: "ll-swatch", style: "background:" + MUT_COLORS[c] }));
    item.appendChild(el("span", undefined, `${MUT_LABELS[c]} (${counts[c]})`));
    legend.appendChild(item);
  }
  root.appendChild(legend);
}

function renderFooter(data: LollipopData, domainState: DomainState): void {
  const warnings = (data.warnings || []).slice();
  if (domainState === "failed") {
    const hasRegionLen = Boolean(data.region?.protein_length && data.region.protein_length > 0);
    warnings.push(
      hasRegionLen
        ? "Pfam domains could not be loaded from Genome Nexus; domains are not shown."
        : "Protein length and Pfam domains could not be loaded from Genome Nexus; " +
            "the axis is scaled to the highest observed mutation position and domains are not shown.",
    );
  }
  if (warnings.length) {
    const warn = el("div", { class: "ll-warnings" });
    warn.appendChild(document.createTextNode("Notes:"));
    const ul = el("ul");
    warnings.forEach((w) => ul.appendChild(el("li", undefined, w)));
    warn.appendChild(ul);
    root.appendChild(warn);
  }
  if (data.notes) root.appendChild(el("div", { class: "ll-notes" }, data.notes));
}

function renderLollipop(data: LollipopData, transcript: Transcript | null, domainState: DomainState): void {
  clearNode(root);
  renderHeader(data, transcript);

  const muts = (data.mutations || []).filter((m) => typeof m.position === "number" && m.position > 0);
  const maxObserved = muts.reduce((mx, m) => Math.max(mx, m.position), 0);
  const regionEnd = Math.max(0, ...((data.region?.ranges || []).map((rg) => rg[1] || 0)));
  const proteinLen = transcript?.proteinLength && transcript.proteinLength > 0
    ? transcript.proteinLength
    : data.region?.protein_length && data.region.protein_length > 0
      ? data.region.protein_length
      : Math.max(10, Math.ceil(Math.max(maxObserved || 10, regionEnd) * 1.05));
  const domains = (transcript?.pfamDomains || []).filter(
    (d) => d.pfamDomainStart > 0 && d.pfamDomainEnd >= d.pfamDomainStart,
  );

  const maxCount = muts.reduce((mx, m) => Math.max(mx, m.count), 1);
  const yTicks = countTicks(maxCount);
  const yMax = Math.max(maxCount, yTicks[yTicks.length - 1] || maxCount);

  const backboneY = M.top + STEM_MAX_H;
  const backboneMid = backboneY + BACKBONE_H / 2;
  const xAxisY = backboneY + DOMAIN_H + 6;
  const H = xAxisY + M.bottom;

  const xPos = (p: number): number => M.left + linMap(Math.max(1, Math.min(proteinLen, p)), 1, proteinLen, 0, PLOT_W);
  const yCount = (c: number): number => backboneY - linMap(c, 0, yMax, 0, STEM_MAX_H);
  const headR = (c: number): number => R_MIN + (R_MAX - R_MIN) * (Math.sqrt(c) / Math.sqrt(maxCount));

  const wrap = el("div", { class: "ll-chart-wrap" });
  const tip = makeTooltip(wrap);
  const s = svg("svg", {
    class: "ll-chart",
    width: W,
    height: H,
    viewBox: `0 0 ${W} ${H}`,
    role: "img",
  });

  // --- count axis (y): gridlines + ticks + label ---
  for (const t of yTicks) {
    const y = yCount(t);
    s.appendChild(svg("line", { class: "ll-grid", x1: M.left, y1: y, x2: M.left + PLOT_W, y2: y }));
    s.appendChild(svgText(M.left - 6, y + 3.5, "ll-axis-text", String(t), "end"));
  }
  const yLabel = svgText(0, 0, "ll-axis-title", "# Mutations", "middle");
  yLabel.setAttribute("transform", `translate(12 ${backboneY - STEM_MAX_H / 2}) rotate(-90)`);
  s.appendChild(yLabel);

  // --- filtered region(s): shaded behind the stems ---
  for (const rg of data.region?.ranges || []) {
    if (!rg || rg.length < 2) continue;
    const rx = xPos(rg[0]);
    s.appendChild(svg("rect", {
      class: "ll-region",
      x: rx,
      y: M.top,
      width: Math.max(2, xPos(rg[1]) - rx),
      height: backboneY - M.top,
    }));
  }

  // --- lollipops (drawn in position order; stems neutral, heads colored) ---
  const ordered = muts.slice().sort((a, b) => a.position - b.position);
  for (const m of ordered) {
    const x = xPos(m.position);
    const yTop = yCount(m.count);
    s.appendChild(svg("line", { class: "ll-stem", x1: x, y1: backboneMid, x2: x, y2: yTop }));
    const head = svg("circle", {
      class: "ll-head",
      cx: x,
      cy: yTop,
      r: headR(m.count),
      fill: MUT_COLORS[m.class] || MUT_COLORS.other,
    });
    head.addEventListener("mouseenter", (ev) => {
      const e = ev as MouseEvent;
      tip.show(
        e.clientX,
        e.clientY,
        `${data.gene || ""} ${m.protein_change}`,
        [
          { color: MUT_COLORS[m.class] || MUT_COLORS.other, label: `${m.count} sample${m.count === 1 ? "" : "s"}` },
          { label: `${MUT_LABELS[m.class] || "Other"} · codon ${m.position}` },
        ],
        (m.types && m.types.length ? m.types.join(", ") : undefined),
      );
    });
    head.addEventListener("mouseleave", () => tip.hide());
    s.appendChild(head);
  }

  // --- labels for the most recurrent changes (simple 2-lane de-overlap) ---
  const labeled = muts.slice().sort((a, b) => b.count - a.count).slice(0, 10).sort((a, b) => a.position - b.position);
  let prevRight = -Infinity;
  let lane = 0;
  for (const m of labeled) {
    const x = xPos(m.position);
    const txt = m.protein_change;
    const halfW = (txt.length * 5.4) / 2;
    if (x - halfW < prevRight + 2) lane = lane === 0 ? 1 : 0;
    else lane = 0;
    const yTop = yCount(m.count);
    const ly = Math.max(12, yTop - headR(m.count) - 4 - lane * 11);
    s.appendChild(svgText(x, ly, "ll-mut-label", txt, "middle"));
    prevRight = x + halfW;
  }

  // --- backbone + Pfam domains ---
  s.appendChild(svg("rect", {
    class: "ll-backbone",
    x: xPos(1),
    y: backboneY,
    width: Math.max(1, xPos(proteinLen) - xPos(1)),
    height: BACKBONE_H,
    rx: 2,
  }));
  domains.forEach((d, i) => {
    const dx = xPos(d.pfamDomainStart);
    const dw = Math.max(2, xPos(Math.min(proteinLen, d.pfamDomainEnd)) - dx);
    const color = DOMAIN_PALETTE[i % DOMAIN_PALETTE.length];
    const rect = svg("rect", {
      class: "ll-domain",
      x: dx,
      y: backboneMid - DOMAIN_H / 2,
      width: dw,
      height: DOMAIN_H,
      rx: 3,
      fill: color,
    });
    const label = d.name || d.pfamDomainId;
    rect.addEventListener("mouseenter", (ev) => {
      const e = ev as MouseEvent;
      tip.show(
        e.clientX,
        e.clientY,
        label,
        [{ color, label: `Pfam ${d.pfamDomainId} · aa ${d.pfamDomainStart}–${d.pfamDomainEnd}` }],
        d.description,
      );
    });
    rect.addEventListener("mouseleave", () => tip.hide());
    s.appendChild(rect);
    if (dw > label.length * 6 + 6) {
      s.appendChild(svgText(dx + dw / 2, backboneMid + 3.5, "ll-domain-label", label, "middle"));
    }
  });

  // --- position axis (x): ticks + label ---
  s.appendChild(svg("line", { class: "ll-axis-line", x1: xPos(1), y1: xAxisY, x2: xPos(proteinLen), y2: xAxisY }));
  for (const t of positionTicks(proteinLen)) {
    const x = xPos(t);
    s.appendChild(svg("line", { class: "ll-tick", x1: x, y1: xAxisY, x2: x, y2: xAxisY + 4 }));
    s.appendChild(svgText(x, xAxisY + 15, "ll-axis-text", String(t), "middle"));
  }
  s.appendChild(svgText(M.left + PLOT_W / 2, H - 1, "ll-axis-title", "Amino acid position", "middle"));

  if (domainState === "pending") {
    s.appendChild(svgText(xPos(1), backboneY - 3, "ll-domain-note", "Loading protein domains…", "start"));
  } else if (domainState === "ok" && !domains.length) {
    s.appendChild(svgText(xPos(1), backboneY - 3, "ll-domain-note", "No Pfam domains for this transcript", "start"));
  }

  wrap.appendChild(s);
  root.appendChild(wrap);
  renderLegend(data);
  renderFooter(data, domainState);
}

// ---------------------------------------------------------------------------
// Host wiring (MCP Apps App SDK)
// ---------------------------------------------------------------------------

function extractData(result: unknown): LollipopData | null {
  if (!result || typeof result !== "object") return null;
  const r = result as {
    isError?: boolean;
    structuredContent?: unknown;
    content?: Array<{ text?: string }>;
  };
  if (r.structuredContent && typeof r.structuredContent === "object") {
    return r.structuredContent as LollipopData;
  }
  const text = (r.content || []).map((c) => (c && c.text) || "").join("").trim();
  if (text) {
    try {
      const parsed = JSON.parse(text);
      if (parsed && typeof parsed === "object") return parsed as LollipopData;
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

// Render the latest data immediately, then enrich with Genome Nexus domains.
function safeRender(data: LollipopData, transcript: Transcript | null, state: DomainState): void {
  try {
    renderLollipop(data, transcript, state);
  } catch (e) {
    showState("Render error: " + errMsg(e), true);
  }
}

let renderSeq = 0;
let activeController: AbortController | null = null;

function cancelInflight(): void {
  renderSeq += 1;
  if (activeController) {
    activeController.abort();
    activeController = null;
  }
}

function deliver(result: unknown): void {
  cancelInflight();
  const data = extractData(result);
  if (!data) {
    showState("Unexpected empty tool result.", true);
    return;
  }
  if (data.error) {
    showState(data.error, true);
    return;
  }
  const seq = renderSeq;
  const controller = new AbortController();
  activeController = controller;
  // First paint: lollipops on a backbone scaled to observed positions.
  safeRender(data, null, "pending");
  // Then fetch the canonical transcript + Pfam domains and re-render.
  if (data.gene) {
    fetchTranscript(data.gene, controller.signal)
      .then((t) => {
        if (seq !== renderSeq) return;
        safeRender(data, t, t ? "ok" : "failed");
      })
      .catch(() => {
        if (seq !== renderSeq) return;
        safeRender(data, null, "failed");
      });
  } else {
    safeRender(data, null, "failed");
  }
}

async function connectToHost(): Promise<void> {
  const app = new App(
    { name: "cbioportal-lollipop", version: "1.0.0" },
    {},
    { autoResize: true },
  );

  // Handlers must be registered BEFORE connect() to avoid missing notifications.
  app.ontoolresult = (params) => deliver(params);
  app.ontoolcancelled = () => {
    cancelInflight();
    showState("Cancelled.", false);
  };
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
  const injected = (window as unknown as { __MCP_PREVIEW__?: LollipopData }).__MCP_PREVIEW__;
  if (params.get("preview") === "1" || injected) {
    applyDocumentTheme(detectInitialTheme());
    const data = injected || buildSampleData();
    // Render with baked-in sample domains so the offline preview shows the full
    // chart without a live Genome Nexus call.
    safeRender(data, injected ? null : buildSampleTranscript(), "ok");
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
(window as unknown as { renderLollipop?: typeof renderLollipop }).renderLollipop = renderLollipop;

// ---------------------------------------------------------------------------
// Sample data for offline preview (?preview=1) — synthetic, not a live query
// ---------------------------------------------------------------------------

function buildSampleData(): LollipopData {
  // PIK3CA-like hotspots so the preview resembles a real diagram.
  const raw: Array<[string, number, number, MutClass]> = [
    ["E542K", 542, 14, "missense"],
    ["E545K", 545, 23, "missense"],
    ["H1047R", 1047, 41, "missense"],
    ["H1047L", 1047, 6, "missense"],
    ["N345K", 345, 5, "missense"],
    ["C420R", 420, 3, "missense"],
    ["E726K", 726, 4, "missense"],
    ["R88Q", 88, 3, "missense"],
    ["G118D", 118, 2, "missense"],
    ["R357*", 357, 2, "truncating"],
    ["M1043I", 1043, 2, "missense"],
    ["E453K", 453, 2, "missense"],
    ["P104fs", 104, 1, "truncating"],
    ["E110_E115del", 110, 1, "inframe"],
    ["T1025A", 1025, 1, "missense"],
    ["Q546K", 546, 3, "missense"],
  ];
  const mutations: LolliMut[] = raw.map(([pc, position, count, cls]) => ({
    protein_change: pc,
    position,
    count,
    class: cls,
    types: [cls === "truncating" ? "Nonsense_Mutation" : cls === "inframe" ? "In_Frame_Del" : "Missense_Mutation"],
  }));
  const class_counts: Record<string, number> = {};
  for (const m of mutations) class_counts[m.class] = (class_counts[m.class] || 0) + 1;
  return {
    study_id: "brca_tcga_pan_can_atlas_2018",
    gene: "PIK3CA",
    mutations,
    class_counts,
    n_samples_mutated: mutations.reduce((s, m) => s + m.count, 0),
    protein_change_count: mutations.length,
    unmapped_count: 2,
    max_position: 1047,
    warnings: [],
    notes:
      "Sample preview data (synthetic). Positions are parsed from the protein-change " +
      "notation; the backbone and Pfam domains come from Genome Nexus.",
  };
}

function buildSampleTranscript(): Transcript {
  return {
    proteinLength: 1068,
    transcriptId: "ENST00000263967",
    uniprotId: "P42336",
    pfamDomains: [
      { pfamDomainId: "PF02192", pfamDomainStart: 32, pfamDomainEnd: 108, name: "PI3K_p85B", description: "PI3-kinase family, p85-binding domain" },
      { pfamDomainId: "PF00794", pfamDomainStart: 174, pfamDomainEnd: 291, name: "PI3K_rbd", description: "PI3-kinase family, ras-binding domain" },
      { pfamDomainId: "PF00792", pfamDomainStart: 351, pfamDomainEnd: 483, name: "PI3K_C2", description: "Phosphoinositide 3-kinase C2 domain" },
      { pfamDomainId: "PF00613", pfamDomainStart: 520, pfamDomainEnd: 703, name: "PI3Ka", description: "Phosphoinositide 3-kinase, accessory (PIK) domain" },
      { pfamDomainId: "PF00454", pfamDomainStart: 798, pfamDomainEnd: 1014, name: "PI3_PI4_kinase", description: "Phosphatidylinositol 3- and 4-kinase" },
    ],
  };
}
