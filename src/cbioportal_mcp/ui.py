"""Helpers for MCP Apps (``ui://``) interactive widgets.

FastMCP 3.3.1 implements the MCP Apps extension (``io.modelcontextprotocol/ui``).
The pattern is three pieces (mirroring the existing guide resources):

1. A ``ui://`` resource returning self-contained HTML (the widget bundle).
2. A tool that shapes data via ``run_select_query()`` and declares
   ``app=AppConfig(resource_uri="ui://...")`` so the host renders the widget.
3. The widget JS reads the tool's structured result and renders it.

These helpers load the widget HTML (shipped under ``resources/widgets/`` via the
existing force-include in ``pyproject.toml``) and build the ``AppConfig``
consistently, so each UI tool wires its ``_meta`` the same way.
"""

from __future__ import annotations

import html
import logging
from functools import lru_cache
from importlib import resources as importlib_resources

try:
    from importlib.resources.abc import Traversable
except ImportError:  # Python 3.10: importlib.resources.abc was added in 3.11
    from importlib.abc import Traversable
from pathlib import Path

from fastmcp.apps import AppConfig
from fastmcp.apps.config import ResourceCSP

logger = logging.getLogger(__name__)

# ui:// resource URIs for the interactive apps.
SURVIVAL_UI_URI = "ui://cbioportal/survival"
ONCOPRINT_UI_URI = "ui://cbioportal/oncoprint"
LOLLIPOP_UI_URI = "ui://cbioportal/lollipop"
COOCCURRENCE_UI_URI = "ui://cbioportal/cooccurrence"
# Cross-study alteration-frequency forest plot (meta-analysis app).
FOREST_UI_URI = "ui://cbioportal/forest"
# Generic, model-driven chart widgets (data supplied by the tool caller, not a DB
# query). One ui:// resource + AppConfig per chart type.
PIE_UI_URI = "ui://cbioportal/pie"
BAR_UI_URI = "ui://cbioportal/bar"
LINE_UI_URI = "ui://cbioportal/line"
# Histogram with reference lines (generic histogram_chart and the data-backed
# mutation_allele_frequency tool); served by the same shared charts bundle.
HISTOGRAM_UI_URI = "ui://cbioportal/histogram"

# The lollipop widget is the only app that talks to the network: it fetches the
# canonical transcript's protein length + Pfam domains live from Genome Nexus
# (react-mutation-mapper style). Its AppConfig declares this origin in the iframe
# CSP connect-src allowlist; every other widget is fully self-contained.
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


def tool_app_config(resource_uri: str) -> AppConfig:
    """AppConfig for a ``@mcp.tool`` linked to a ``ui://`` widget resource.

    Per the MCP Apps spec (``McpUiToolMeta``), tool metadata carries only
    ``resourceUri`` and ``visibility``; iframe CSP and ``prefersBorder`` live
    on the ``ui://`` resource itself (see :func:`resource_app_config`).
    """
    return AppConfig(
        resource_uri=resource_uri,
        visibility=["model"],
    )


def resource_app_config(connect_domains: list[str] | None = None) -> AppConfig:
    """AppConfig for a ``@mcp.resource("ui://...")`` widget definition.

    ``connect_domains`` is only for widgets that talk to the network: currently
    just the lollipop widget, which fetches canonical-transcript protein length
    and Pfam domains live from Genome Nexus, so ``GENOME_NEXUS_ORIGIN`` must be
    declared on the resource's iframe CSP ``connectDomains`` allowlist.
    """
    return AppConfig(
        prefers_border=True,
        csp=ResourceCSP(connect_domains=connect_domains) if connect_domains else None,
    )


def app_config(resource_uri: str, connect_domains: list[str] | None = None) -> AppConfig:
    """Combined AppConfig helper (prefer ``tool_app_config`` / ``resource_app_config``)."""
    return AppConfig(
        resource_uri=resource_uri,
        visibility=["model"],
        prefers_border=True,
        csp=ResourceCSP(connect_domains=connect_domains) if connect_domains else None,
    )
