/**
 * cBioPortal MCP — shared widget runtime for the generic charts.
 *
 * Host wiring (the official @modelcontextprotocol/ext-apps `App` SDK), small
 * DOM/SVG helpers, theming, header/legend/footer rendering, axis math, and a
 * tooltip — shared by the pie, bar, line, and histogram entry modules. No external
 * network calls; everything renders as inline SVG.
 */

import {
  App,
  applyDocumentTheme,
  applyHostFonts,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

export const SVGNS = "http://www.w3.org/2000/svg";

// Categorical color palette (consistent across themes; matches oncoprint tracks).
export const PALETTE = [
  "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
  "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf",
];

export function seriesColor(i: number, explicit?: string | null): string {
  return explicit || PALETTE[i % PALETTE.length];
}

/** Choose dark or light text fill for readable contrast over a solid fill color. */
export function contrastFill(color: string): string {
  let r = 0, g = 0, b = 0;
  const hex = color.trim().match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
  if (hex) {
    const h = hex[1];
    if (h.length === 3) {
      r = parseInt(h[0] + h[0], 16);
      g = parseInt(h[1] + h[1], 16);
      b = parseInt(h[2] + h[2], 16);
    } else {
      r = parseInt(h.slice(0, 2), 16);
      g = parseInt(h.slice(2, 4), 16);
      b = parseInt(h.slice(4, 6), 16);
    }
    const lum = 0.299 * r + 0.587 * g + 0.114 * b;
    return lum > 165 ? "#1a1a1a" : "#ffffff";
  }
  const rgb = color.trim().match(/^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i);
  if (rgb) {
    r = Number(rgb[1]);
    g = Number(rgb[2]);
    b = Number(rgb[3]);
    const lum = 0.299 * r + 0.587 * g + 0.114 * b;
    return lum > 165 ? "#1a1a1a" : "#ffffff";
  }
  return "#ffffff";
}

// ---------------------------------------------------------------------------
// Data contract (fields common to every chart payload)
// ---------------------------------------------------------------------------

export interface BaseChart {
  kind?: string;
  title?: string | null;
  subtitle?: string | null;
  warnings?: string[];
  notes?: string;
  error?: string;
}

export interface LegendItem {
  color: string;
  label: string;
}

// ---------------------------------------------------------------------------
// DOM / SVG helpers
// ---------------------------------------------------------------------------

export function el(tag: string, attrs?: Record<string, string>, text?: string | null): HTMLElement {
  const node = document.createElement(tag);
  if (attrs) for (const k in attrs) node.setAttribute(k, attrs[k]);
  if (text != null) node.textContent = text;
  return node;
}

export function svg(tag: string, attrs?: Record<string, string | number>): SVGElement {
  const node = document.createElementNS(SVGNS, tag);
  if (attrs) for (const k in attrs) node.setAttribute(k, String(attrs[k]));
  return node;
}

export function svgText(x: number, y: number, cls: string, text: string, anchor = "start"): SVGElement {
  const t = svg("text", { class: cls, x, y, "text-anchor": anchor });
  t.textContent = text;
  return t;
}

export function clearNode(node: HTMLElement): void {
  while (node.firstChild) node.removeChild(node.firstChild);
}

export function showState(root: HTMLElement, msg: string, isError: boolean): void {
  clearNode(root);
  root.appendChild(el("div", { class: "ch-state" + (isError ? " error" : "") }, msg));
}

export function errMsg(e: unknown): string {
  if (e && typeof e === "object" && "message" in e) return String((e as { message: unknown }).message);
  return String(e);
}

export function fmtNum(n: number): string {
  if (!isFinite(n)) return String(n);
  if (n !== 0 && Math.abs(n) < 1e-3) return n.toExponential(2);
  const rounded = Math.round(n * 1000) / 1000;
  if (Number.isInteger(rounded)) return rounded.toLocaleString("en-US");
  return rounded.toLocaleString("en-US", { maximumFractionDigits: 3 });
}

// ---------------------------------------------------------------------------
// Axis math
// ---------------------------------------------------------------------------

function niceNum(range: number, round: boolean): number {
  const exp = Math.floor(Math.log10(range || 1));
  const frac = (range || 1) / Math.pow(10, exp);
  let nice: number;
  if (round) {
    if (frac < 1.5) nice = 1;
    else if (frac < 3) nice = 2;
    else if (frac < 7) nice = 5;
    else nice = 10;
  } else {
    if (frac <= 1) nice = 1;
    else if (frac <= 2) nice = 2;
    else if (frac <= 5) nice = 5;
    else nice = 10;
  }
  return nice * Math.pow(10, exp);
}

/** Round a [min,max] data range to a nice axis range with evenly spaced ticks. */
export function niceTicks(min: number, max: number, count = 5): { lo: number; hi: number; ticks: number[] } {
  if (!isFinite(min) || !isFinite(max)) { min = 0; max = 1; }
  if (min === max) { min = Math.min(0, min); max = Math.max(0, max || 0) + (max === 0 ? 1 : Math.abs(max)); }
  const step = niceNum(niceNum(max - min, false) / Math.max(1, count - 1), true) || 1;
  const lo = Math.floor(min / step) * step;
  const hi = Math.ceil(max / step) * step;
  const ticks: number[] = [];
  for (let v = lo; v <= hi + step * 0.5; v += step) ticks.push(Math.round(v / step) * step);
  return { lo, hi, ticks };
}

export function linMap(v: number, d0: number, d1: number, r0: number, r1: number): number {
  if (d1 === d0) return (r0 + r1) / 2;
  return r0 + ((v - d0) * (r1 - r0)) / (d1 - d0);
}

// ---------------------------------------------------------------------------
// Header / legend / footer
// ---------------------------------------------------------------------------

export function renderHeader(root: HTMLElement, data: BaseChart, fallbackTitle: string): void {
  const header = el("div", { class: "ch-header" });
  header.appendChild(el("div", { class: "ch-title" }, data.title || fallbackTitle));
  if (data.subtitle) header.appendChild(el("div", { class: "ch-subtitle" }, data.subtitle));
  root.appendChild(header);
}

export function renderLegend(root: HTMLElement, items: LegendItem[]): void {
  if (!items.length) return;
  const legend = el("div", { class: "ch-legend" });
  for (const it of items) {
    const item = el("div", { class: "ch-legend-item" });
    const sw = el("span", { class: "ch-swatch" });
    sw.style.backgroundColor = it.color;
    item.appendChild(sw);
    item.appendChild(el("span", undefined, it.label));
    legend.appendChild(item);
  }
  root.appendChild(legend);
}

export function renderFooter(root: HTMLElement, data: BaseChart): void {
  if (data.warnings && data.warnings.length) {
    const warn = el("div", { class: "ch-warnings" });
    warn.appendChild(document.createTextNode("Notes:"));
    const ul = el("ul");
    data.warnings.forEach((w) => ul.appendChild(el("li", undefined, w)));
    warn.appendChild(ul);
    root.appendChild(warn);
  }
  if (data.notes) root.appendChild(el("div", { class: "ch-notes" }, data.notes));
}

// ---------------------------------------------------------------------------
// Tooltip
// ---------------------------------------------------------------------------

export interface TipRow {
  color?: string;
  label: string;
}

export interface Tooltip {
  show(clientX: number, clientY: number, title: string, rows: TipRow[]): void;
  hide(): void;
}

export function makeTooltip(wrap: HTMLElement): Tooltip {
  const tip = el("div", { class: "ch-tooltip" });
  wrap.appendChild(tip);
  return {
    show(clientX, clientY, title, rows) {
      tip.replaceChildren();
      tip.appendChild(el("div", { class: "ch-tt-title" }, title));
      for (const r of rows) {
        const row = el("div", { class: "ch-tt-row" });
        if (r.color) {
          const sw = el("span", { class: "ch-tt-swatch" });
          sw.style.backgroundColor = r.color;
          row.appendChild(sw);
        }
        row.appendChild(el("span", undefined, r.label));
        tip.appendChild(row);
      }
      const rect = wrap.getBoundingClientRect();
      let left = clientX - rect.left;
      left = Math.min(rect.width - 8, Math.max(8, left));
      tip.style.left = left + "px";
      tip.style.top = clientY - rect.top + "px";
      tip.classList.add("ch-show");
    },
    hide() {
      tip.classList.remove("ch-show");
    },
  };
}

// ---------------------------------------------------------------------------
// Host wiring (MCP Apps App SDK) + bootstrap with an offline ?preview path
// ---------------------------------------------------------------------------

function extractData<T>(result: unknown): T | null {
  if (!result || typeof result !== "object") return null;
  const r = result as {
    isError?: boolean;
    structuredContent?: unknown;
    content?: Array<{ text?: string }>;
  };
  if (r.structuredContent && typeof r.structuredContent === "object") return r.structuredContent as T;
  const text = (r.content || []).map((c) => (c && c.text) || "").join("").trim();
  if (text) {
    try {
      const parsed = JSON.parse(text);
      if (parsed && typeof parsed === "object") return parsed as T;
    } catch { /* not JSON */ }
    return { error: text } as T;
  }
  if (r.isError) return { error: "Tool call failed." } as T;
  return null;
}

interface HostContextLike {
  theme?: "light" | "dark";
  styles?: { variables?: Record<string, string>; css?: { fonts?: string } };
}

function applyHostContext(ctx: HostContextLike | undefined): void {
  if (!ctx) return;
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  // The host sends a partial set of CSS variables; the SDK types the argument as
  // the full McpUiStyles map, so widen via the SDK's own parameter type.
  if (ctx.styles?.variables) {
    applyHostStyleVariables(ctx.styles.variables as Parameters<typeof applyHostStyleVariables>[0]);
  }
  if (ctx.styles?.css?.fonts) applyHostFonts(ctx.styles.css.fonts);
}

function detectInitialTheme(): "light" | "dark" {
  try {
    if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) return "dark";
  } catch { /* ignore */ }
  return "light";
}

async function connectToHost<T>(root: HTMLElement, renderSafe: (d: T | null) => void): Promise<void> {
  const app = new App(
    { name: "cbioportal-charts", version: "1.0.0" },
    {},
    { autoResize: true },
  );
  // Handlers must be registered BEFORE connect() to avoid missing notifications.
  app.ontoolresult = (params) => renderSafe(extractData<T>(params));
  app.ontoolcancelled = () => showState(root, "Cancelled.", false);
  app.onhostcontextchanged = (params) => applyHostContext(params as HostContextLike);
  try {
    await app.connect();
    applyHostContext(app.getHostContext() as HostContextLike | undefined);
  } catch (e) {
    showState(root, "Could not connect to host: " + errMsg(e), true);
  }
}

/**
 * Wire a chart's render function to the host. Renders the host's tool result,
 * or synthetic `sample()` data when opened locally with ?preview=1 (or when a
 * `window.__MCP_PREVIEW__` payload is injected, e.g. by tests).
 */
export function mountChart<T extends BaseChart>(
  render: (root: HTMLElement, data: T) => void,
  sample: () => T,
): void {
  const root = document.getElementById("root") as HTMLElement;
  const renderSafe = (data: T | null): void => {
    if (!data) {
      showState(root, "Unexpected empty tool result.", true);
      return;
    }
    if (data.error) { showState(root, data.error, true); return; }
    clearNode(root); // drop the "Loading…" placeholder / any prior render
    try { render(root, data); }
    catch (e) { showState(root, "Render error: " + errMsg(e), true); }
  };

  const run = (): void => {
    const params = new URLSearchParams(location.search);
    const injected = (window as unknown as { __MCP_PREVIEW__?: T }).__MCP_PREVIEW__;
    if (params.get("preview") === "1" || injected) {
      applyDocumentTheme(detectInitialTheme());
      renderSafe(injected || sample());
      return;
    }
    void connectToHost<T>(root, renderSafe);
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run);
  else run();
}
