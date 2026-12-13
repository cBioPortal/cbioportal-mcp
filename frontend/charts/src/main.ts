/**
 * cBioPortal MCP — generic chart widget entry point.
 *
 * One self-contained bundle backs the pie, bar, line and histogram ui:// resources. It
 * receives a chart tool's structured result from the host (via the shared
 * runtime in common.ts) and dispatches to the matching renderer based on the
 * payload's `kind` field.
 *
 * Offline preview: open the built charts.html with `?preview=1` (optionally
 * `&chart=bar`, `&chart=line` or `&chart=histogram`) to render synthetic sample data.
 */

import { BaseChart, mountChart, showState } from "./common";
import { BarData, renderBar, sampleBar } from "./bar";
import { HistogramData, renderHistogram, sampleHistogram } from "./histogram";
import { LineData, renderLine, sampleLine } from "./line";
import { PieData, renderPie, samplePie } from "./pie";

// Loose superset: a payload carries exactly one chart's fields; we narrow by the
// `kind` (or shape) at render time, so the discriminating fields are unknown[].
type AnyChart = BaseChart & {
  slices?: unknown[];
  categories?: unknown[];
  series?: unknown[];
  bins?: unknown[];
};

function render(root: HTMLElement, data: AnyChart): void {
  switch (data.kind) {
    case "pie":
      renderPie(root, data as PieData);
      return;
    case "bar":
      renderBar(root, data as BarData);
      return;
    case "line":
      renderLine(root, data as LineData);
      return;
    case "histogram":
      renderHistogram(root, data as HistogramData);
      return;
  }
  // No (or unknown) kind: infer from the shape of the payload.
  if (Array.isArray(data.slices)) renderPie(root, data as PieData);
  else if (Array.isArray(data.categories)) renderBar(root, data as BarData);
  else if (Array.isArray(data.series)) renderLine(root, data as LineData);
  else if (Array.isArray(data.bins)) renderHistogram(root, data as HistogramData);
  else showState(root, "Unsupported chart payload.", true);
}

function sample(): AnyChart {
  const q = new URLSearchParams(location.search);
  switch (q.get("chart")) {
    case "bar": {
      const d = sampleBar();
      if (q.get("orientation") === "horizontal") d.orientation = "horizontal";
      if (q.get("stacked") === "1") d.stacked = true;
      if (q.get("values") === "1") d.show_values = true;
      return d;
    }
    case "histogram":
      return sampleHistogram();
    case "line": {
      const d = sampleLine();
      if (q.get("smooth") === "1") d.smooth = true;
      if (q.get("markers") === "0") d.markers = false;
      return d;
    }
    default: {
      const d = samplePie();
      if (q.get("donut") === "1") d.donut = true;
      return d;
    }
  }
}

mountChart<AnyChart>(render, sample);
