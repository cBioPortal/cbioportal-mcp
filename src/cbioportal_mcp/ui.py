"""Helpers for MCP Apps (``ui://``) interactive widgets.

Implements the MCP Apps extension (``io.modelcontextprotocol/ui``) wire
contract on FastMCP 2.14.x so ``cbioportal-mcp`` stays compatible with
``mcp-clickhouse==0.5.0`` and its FastMCP 2.x OAuth/concurrency stack:

1. A ``ui://`` resource returning self-contained HTML with MIME type
   ``text/html;profile=mcp-app`` and ``meta=resource_meta(...)``.
2. A tool that shapes data via ``run_select_query()`` and declares
   ``meta=tool_meta("ui://...")`` so the host renders the widget.
3. :func:`enable_mcp_apps` advertises ``io.modelcontextprotocol/ui`` in server
   capabilities and forwards resource ``_meta.ui`` (e.g. CSP ``connectDomains``)
   onto ``resources/read`` content items.

Widget HTML bundles are shipped under ``resources/widgets/`` via the existing
force-include in ``pyproject.toml``.
"""

from __future__ import annotations

import html
import logging
from functools import lru_cache
from importlib import resources as importlib_resources
from typing import Any

try:
    from importlib.resources.abc import Traversable
except ImportError:  # Python 3.10: importlib.resources.abc was added in 3.11
    from importlib.abc import Traversable
from pathlib import Path

import mcp.types as mt

logger = logging.getLogger(__name__)

# MCP Apps extension identifier and widget resource MIME type.
UI_EXTENSION_ID = "io.modelcontextprotocol/ui"
UI_MIME_TYPE = "text/html;profile=mcp-app"

# ui:// resource URIs for the interactive apps.
SURVIVAL_UI_URI = "ui://cbioportal/survival"
ONCOPRINT_UI_URI = "ui://cbioportal/oncoprint"
LOLLIPOP_UI_URI = "ui://cbioportal/lollipop"
COOCCURRENCE_UI_URI = "ui://cbioportal/cooccurrence"
# Cross-study alteration-frequency forest plot (meta-analysis app).
FOREST_UI_URI = "ui://cbioportal/forest"
# Generic, model-driven chart widgets (data supplied by the tool caller, not a DB
# query). One ui:// resource + tool metadata entry per chart type.
PIE_UI_URI = "ui://cbioportal/pie"
BAR_UI_URI = "ui://cbioportal/bar"
LINE_UI_URI = "ui://cbioportal/line"
# Histogram with reference lines (generic histogram_chart and the data-backed
# mutation_allele_frequency tool); served by the same shared charts bundle.
HISTOGRAM_UI_URI = "ui://cbioportal/histogram"

# The lollipop widget is the only app that talks to the network: it fetches the
# canonical transcript's protein length + Pfam domains live from Genome Nexus
# (react-mutation-mapper style). Its resource metadata declares this origin in
# the iframe CSP connect-src allowlist; every other widget is self-contained.
GENOME_NEXUS_ORIGIN = "https://www.genomenexus.org"


def _widgets_path() -> Traversable:
    """Resources/widgets directory, for both installed packages and dev mode."""
    try:
        return importlib_resources.files("cbioportal_mcp") / "resources" / "widgets"
    except (TypeError, AttributeError):
        return Path(__file__).parent / "resources" / "widgets"


@lru_cache(maxsize=16)
def _load_widget_cached(filename: str) -> str:
    return (_widgets_path() / filename).read_text(encoding="utf-8")


def load_widget(filename: str) -> str:
    """Load a self-contained widget HTML bundle from resources/widgets/."""
    try:
        return _load_widget_cached(filename)
    except FileNotFoundError:
        logger.error("Widget asset not found: %s", filename)
        safe_name = html.escape(filename)
        return (
            "<!doctype html><html><head><meta charset='utf-8'></head>"
            f"<body><p>Widget asset not found: {safe_name}</p></body></html>"
        )
    except Exception as e:  # pragma: no cover - defensive
        logger.error("Error loading widget %s: %s", filename, e)
        return (
            "<!doctype html><html><head><meta charset='utf-8'></head>"
            "<body><p>Error loading widget.</p></body></html>"
        )


def tool_meta(resource_uri: str) -> dict[str, Any]:
    """``meta`` dict for a ``@mcp.tool`` linked to a ``ui://`` widget resource.

    Per the MCP Apps spec (``McpUiToolMeta``), tool metadata carries only
    ``resourceUri`` and ``visibility``; iframe CSP and ``prefersBorder`` live
    on the ``ui://`` resource itself (see :func:`resource_meta`).
    """
    return {
        "ui": {
            "resourceUri": resource_uri,
            "visibility": ["model"],
        }
    }


def resource_meta(connect_domains: list[str] | None = None) -> dict[str, Any]:
    """``meta`` dict for a ``@mcp.resource("ui://...")`` widget definition.

    ``connect_domains`` is only for widgets that talk to the network: currently
    just the lollipop widget, which fetches canonical-transcript protein length
    and Pfam domains live from Genome Nexus, so ``GENOME_NEXUS_ORIGIN`` must be
    declared on the resource's iframe CSP ``connectDomains`` allowlist.
    """
    ui_block: dict[str, Any] = {"prefersBorder": True}
    if connect_domains:
        ui_block["csp"] = {"connectDomains": list(connect_domains)}
    return {"ui": ui_block}


def enable_mcp_apps(mcp_server: Any) -> None:
    """Wire MCP Apps extension negotiation and resource ``_meta`` on FastMCP 2.x.

    FastMCP 2.14 natively accepts ``meta=`` on tools/resources and the
    ``text/html;profile=mcp-app`` MIME type, but does not advertise
    ``capabilities.extensions["io.modelcontextprotocol/ui"]`` or copy a
    resource's ``meta["ui"]`` onto ``ReadResourceResult.contents[]._meta``.
    This hook fills both protocol gaps idempotently.
    """
    low_level = getattr(mcp_server, "_mcp_server", None)
    if low_level is None or getattr(low_level, "_cbioportal_mcp_apps_enabled", False):
        return

    orig_get_capabilities = low_level.get_capabilities

    def _get_capabilities(notification_options: Any, experimental_capabilities: Any) -> Any:
        caps = orig_get_capabilities(notification_options, experimental_capabilities)
        existing = getattr(caps, "extensions", None) or {}
        caps.extensions = {**existing, UI_EXTENSION_ID: {}}
        return caps

    low_level.get_capabilities = _get_capabilities

    orig_read_handler = low_level.request_handlers.get(mt.ReadResourceRequest)
    if orig_read_handler is not None:

        async def _read_resource_with_ui_meta(req: mt.ReadResourceRequest) -> mt.ServerResult:
            result = await orig_read_handler(req)
            root = getattr(result, "root", None)
            if not isinstance(root, mt.ReadResourceResult):
                return result
            uri_str = str(req.params.uri)
            resource = await mcp_server._get_resource_or_template_or_none(uri_str)
            res_meta = getattr(resource, "meta", None) if resource is not None else None
            ui_meta = res_meta.get("ui") if isinstance(res_meta, dict) else None
            if not ui_meta:
                return result
            updated = []
            for item in root.contents:
                existing_meta = dict(item.meta) if item.meta else {}
                existing_meta.setdefault("ui", ui_meta)
                updated.append(item.model_copy(update={"meta": existing_meta}))
            return mt.ServerResult(root.model_copy(update={"contents": updated}))

        low_level.request_handlers[mt.ReadResourceRequest] = _read_resource_with_ui_meta

    low_level._cbioportal_mcp_apps_enabled = True
