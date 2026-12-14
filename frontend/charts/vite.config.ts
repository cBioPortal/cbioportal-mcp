import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

const here = dirname(fileURLToPath(import.meta.url));

// Build the generic chart widget into ONE self-contained HTML file (inline JS +
// CSS, with the ext-apps App SDK and its deps bundled in), written directly to
// the Python package's resources/widgets/ dir, where the server loads it via
// ui.load_widget("charts.html") for the pie/bar/line ui:// resources. A single
// entry keeps the whole bundle inlined (no external chunks); the widget picks
// pie/bar/line at runtime from the tool result's `kind`. `emptyOutDir: false`
// so sibling widgets (survival/oncoprint) are not wiped.
export default defineConfig({
  root: here,
  plugins: [viteSingleFile()],
  build: {
    target: "es2020",
    outDir: resolve(here, "../../src/cbioportal_mcp/resources/widgets"),
    emptyOutDir: false,
    cssCodeSplit: false,
    assetsInlineLimit: 100_000_000,
    rollupOptions: {
      input: resolve(here, "charts.html"),
    },
  },
});
