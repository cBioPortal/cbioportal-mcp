#!/usr/bin/env python3
# Long tool descriptions and SQL templates retain their established layout.
# ruff: noqa: E501
"""cBioPortal MCP Server - FastMCP implementation."""

import contextvars
import functools
import os
import typing

import anyio.to_thread
from ddtrace.llmobs import LLMObs

from cbioportal_mcp import MAX_CONCURRENT_QUERIES, query_concurrency

_dd_api_key = os.getenv("DD_API_KEY")
if _dd_api_key:
    LLMObs.enable(
        ml_app=os.getenv("DD_LLMOBS_ML_APP", "cbioportal-mcp"),
        api_key=_dd_api_key,
        site=os.getenv("DD_SITE", "datadoghq.com"),
        agentless_enabled=True,
        integrations_enabled=True,
    )

import json  # noqa: E402
import logging  # noqa: E402
import re  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402 (after LLMObs.enable)
from functools import lru_cache  # noqa: E402
from importlib import resources as importlib_resources  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

import mcp.types as mt  # noqa: E402
from fastmcp import FastMCP  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402

from cbioportal_mcp import (  # noqa: E402
    logs,  # noqa: E402
    query_errors,  # noqa: E402 (after LLMObs.enable)
    redaction,  # noqa: E402
    result_format,  # noqa: E402 (after LLMObs.enable)
    rollout,  # noqa: E402 (after LLMObs.enable)
)
from cbioportal_mcp.auth import _build_auth_provider  # noqa: E402
from cbioportal_mcp.authentication.permissions import ensure_db_permissions  # noqa: E402
from cbioportal_mcp.env import (  # noqa: E402 (after LLMObs.enable)
    TransportType,
    get_mcp_config,
    validate_startup,
)
from cbioportal_mcp.identity import CombinedAuth, IdentityMiddleware  # noqa: E402
from cbioportal_mcp.metadata_cache import MetadataCache  # noqa: E402 (after LLMObs.enable)
from cbioportal_mcp.study_authz import availability  # noqa: E402
from cbioportal_mcp.study_authz import request as study_request  # noqa: E402
from cbioportal_mcp.telemetry import (  # noqa: E402
    TelemetryMiddleware,
    configure_telemetry,
    dogstatsd_metrics_configured,
    traced_db_query,
)

study_request.install()
# Scrub credentials from ClickHouse client-stack and package log records at
# creation, before upstream workers log raw exception text (see redaction.py).
redaction.install()

logger = logging.getLogger(__name__)

# Schema listings and generated study guides only change when the database is
# refreshed; see metadata_cache for the TTL knob. Only successes are stored.
_schema_cache = MetadataCache()
_study_guide_cache = MetadataCache()


def _clear_schema_cache() -> None:
    """Reset cached table lists and column descriptions. Test hook; not used at runtime."""
    _schema_cache.clear()


def _clear_study_guide_cache() -> None:
    """Reset cached dynamic study guides. Test hook; not used at runtime."""
    _study_guide_cache.clear()


def _cache_get(cache: MetadataCache, key):
    """Return a cached value, or None on a miss or any cache failure.

    The cache is only an optimization: a failure inside it must never turn an
    otherwise successful tool call into an error, so it is logged and bypassed.
    """
    try:
        value = cache.get(key)
    except Exception:
        logger.debug("metadata cache get failed for %r; bypassing", key, exc_info=True)
        return None
    if value is not None:
        logger.debug("metadata cache hit: %r", key)
    return value


def _cache_put(cache: MetadataCache, key, value) -> None:
    """Store a successful result; a cache failure is logged and ignored."""
    try:
        cache.put(key, value)
    except Exception:
        logger.debug("metadata cache put failed for %r; bypassing", key, exc_info=True)


# FastMCP 2.x calls a sync tool function directly on the event loop, so a
# batch of tool calls the client sends concurrently would otherwise run one
# after another. Every tool that does I/O (ClickHouse or the filesystem) is
# wrapped with run_off_event_loop so each call runs on a worker thread and a
# batch costs roughly its slowest call. How many ClickHouse queries run at
# once is bounded separately, by mcp-clickhouse's query pool (see
# query_concurrency).


def run_off_event_loop(fn):
    """Make a blocking tool function async by running it on a worker thread.

    Apply below @mcp.tool so FastMCP registers the async wrapper; the tool's
    schema still comes from fn's signature. The worker thread gets a copy of
    the caller's contextvars, so telemetry spans and the FastMCP request
    context still belong to the right tool call. The undecorated function is
    available as `.fn.__wrapped__` on the registered tool.
    """

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        return await anyio.to_thread.run_sync(functools.partial(fn, *args, **kwargs))

    # Resolve hints against fn itself: on Python 3.10, get_type_hints() turns
    # `x: str = None` into Optional[str] using the function's defaults, which
    # the *args/**kwargs wrapper doesn't have, so the schema would change.
    wrapper.__annotations__ = typing.get_type_hints(fn, include_extras=True)
    return wrapper

# Regex pattern for valid cBioPortal study identifiers
# Allows alphanumeric characters, underscores, and hyphens
VALID_STUDY_ID_PATTERN = re.compile(r'^[a-zA-Z0-9_-]+$')
VALID_TABLE_NAME_PATTERN = re.compile(r'^[a-zA-Z0-9_]+$')

def _validate_study_id(study_id: str) -> str:
    """Validate and sanitize a study ID to prevent SQL injection.

    Args:
        study_id: The study identifier to validate

    Returns:
        The validated study_id if valid

    Raises:
        ValueError: If study_id contains invalid characters
    """
    if not study_id:
        raise ValueError("study_id cannot be empty")
    if not VALID_STUDY_ID_PATTERN.match(study_id):
        raise ValueError(
            f"Invalid study_id '{study_id}'. "
            "Study IDs may only contain alphanumeric characters, underscores, and hyphens."
        )
    return study_id

def _validate_table_name(table: str) -> str:
    """Validate a table name to prevent SQL injection.

    Args:
        table: The table name to validate

    Returns:
        The validated table name if valid

    Raises:
        ValueError: If table name contains invalid characters
    """
    if not table:
        raise ValueError("Table name cannot be empty")
    if not VALID_TABLE_NAME_PATTERN.match(table):
        raise ValueError(
            f"Invalid table name '{table}'. "
            "Table names may only contain alphanumeric characters and underscores."
        )
    return table

# Resource loading using importlib.resources for proper package support
def _get_resources_path() -> Path:
    """Get the resources directory path, supporting both installed packages and dev mode."""
    try:
        # Python 3.9+ approach using importlib.resources.files
        return importlib_resources.files("cbioportal_mcp") / "resources"
    except (TypeError, AttributeError):
        # Fallback for older Python or if package isn't installed
        return Path(__file__).parent / "resources"

def _load_resource(filename: str) -> str:
    """Load a resource guide from the resources directory."""
    try:
        resources_path = _get_resources_path()
        resource_file = resources_path / filename
        # Use read_text() which works for both Traversable and Path
        return resource_file.read_text(encoding="utf-8")
    except FileNotFoundError:
        logger.error(f"Resource file not found: {filename}")
        return f"Error: Resource file not found: {filename}"
    except Exception as e:
        logger.error(f"Error loading resource {filename}: {e}")
        return f"Error: Could not load resource: {filename}"

def _load_study_guide(study_id: str) -> str | None:
    """Load a study guide from the study-guides directory if it exists.

    Study identifiers are lowercase by convention, but users and agents type them in
    any case. Resolving to the canonical on-disk name first lets us cleanly separate
    "no such guide" (None) from "guide exists but couldn't be read" (raises), rather
    than collapsing both into a silent None.
    """
    canonical = _resolve_study_guide_name(study_id)
    if canonical is None:
        return None
    resources_path = _get_resources_path()
    return (resources_path / "study-guides" / f"{canonical}.md").read_text(encoding="utf-8")

def _resolve_study_guide_name(study_id: str) -> str | None:
    """Return the on-disk guide name matching study_id ignoring case, if any."""
    wanted = study_id.lower()
    for name in _list_available_study_guides():
        if name.lower() == wanted:
            return name
    return None

@lru_cache(maxsize=1)
def _list_available_study_guides() -> list[str]:
    """List all available pre-generated study guides.

    Cached — guides are baked into the image and don't change at runtime.
    """
    try:
        resources_path = _get_resources_path()
        study_guides_path = resources_path / "study-guides"
        # For Traversable (importlib.resources), iterate contents
        # For Path, use glob
        if hasattr(study_guides_path, 'iterdir'):
            # It's a Path-like object
            return [f.stem for f in study_guides_path.iterdir()
                    if f.name.endswith('.md') and not f.name.startswith('_')]
        else:
            # It's a Traversable from importlib.resources
            return [f.name.removesuffix('.md') for f in study_guides_path.iterdir()
                    if f.name.endswith('.md') and not f.name.startswith('_')]
    except Exception as e:
        logger.error(f"Error listing study guides: {e}")
        return []

def _load_general_guide(name: str) -> str | None:
    """Load a general guide from the guides/ directory if it exists."""
    try:
        resources_path = _get_resources_path()
        guide_file = resources_path / "guides" / f"{name}.md"
        return guide_file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except Exception as e:
        logger.error(f"Error loading general guide {name}: {e}")
        return None

@lru_cache(maxsize=1)
def _list_available_general_guides() -> list[str]:
    """List general guide names available in resources/guides/.

    Cached — guides are baked into the image and don't change at runtime.
    """
    try:
        resources_path = _get_resources_path()
        guides_path = resources_path / "guides"
        if hasattr(guides_path, 'iterdir'):
            return [f.stem for f in guides_path.iterdir()
                    if f.name.endswith('.md') and not f.name.startswith('_')]
        else:
            return [f.name.removesuffix('.md') for f in guides_path.iterdir()
                    if f.name.endswith('.md') and not f.name.startswith('_')]
    except Exception as e:
        logger.error(f"Error listing general guides: {e}")
        return []

@lru_cache(maxsize=1)
def _load_oncotree_data() -> list[dict]:
    """Load and cache oncotree.json from resources."""
    try:
        resources_path = _get_resources_path()
        oncotree_file = resources_path / "oncotree.json"
        raw = oncotree_file.read_text(encoding="utf-8")
        return json.loads(raw)
    except Exception as e:
        logger.error(f"Failed to load oncotree.json: {e}")
        return []


def _build_hierarchy_path(code: str, entries_by_code: dict[str, dict]) -> str:
    """Walk parent chain to build a hierarchy path like 'TISSUE > PARENT > CODE'."""
    parts = []
    current = code
    seen = set()
    while current and current not in seen:
        seen.add(current)
        entry = entries_by_code.get(current)
        if not entry:
            break
        parts.append(entry.get("code", current))
        current = entry.get("parent")
    parts.reverse()
    return " > ".join(parts)


def _validate_server_startup(transport=None):
    """Shared startup gate for the console script, Inspector and ASGI servers."""
    filtering, effective_transport = validate_startup(transport)
    config = get_mcp_config()
    # Refuse to serve if mcp-clickhouse's query pool doesn't match the cap
    # (see query_concurrency); report the pool's actual size, not the env.
    try:
        query_concurrency.verify_query_pool(MAX_CONCURRENT_QUERIES)
    except RuntimeError as e:
        logger.critical("❌ %s", e)
        sys.exit(2)
    logger.info(
        "ClickHouse query pool: %d workers", query_concurrency.query_pool_size()
    )

    enforce_public_db_check()
    # If the public-database check failed, skip the separate permission check so an unreachable
    # database still allows the degraded server to start.
    if availability.reason() != "public_db_check_failed":
        _validate_db_permissions(config)
        if filtering == "off" and availability.reason() == "checks_pending":
            availability.complete("ready")

    enforce_study_policy_coverage(config.mcp_database)

    logger.info(
        "cBioPortal MCP startup: study_filtering=%s transport=%s", filtering, effective_transport
    )
    logger.info("cBioPortal MCP rollout switches: %s", rollout.summary(filtering))


def _validate_db_permissions(config):
    from cbioportal_mcp.study_authz.startup_check import redact

    try:
        ensure_db_permissions(config=config)
    except PermissionError as e:
        logger.critical("❌ ClickHouse permission check failed: %s", redact(e))
        sys.exit(2)
    except Exception as e:  # noqa: BLE001 - e.g. connection errors; never echo raw text
        logger.critical(
            "❌ ClickHouse permission check failed: %s (cannot run CHECK GRANT; "
            "check the CLICKHOUSE_* settings)",
            type(e).__name__,
        )
        sys.exit(2)


@asynccontextmanager
async def _startup_lifespan(server):
    logs.configure()
    _validate_server_startup(server.startup_transport)
    # Filtering-on study lists are request scoped; never preload them anonymously.
    if (
        getattr(server, "preload_studies", False)
        and not study_request.enabled()
        and availability.available()
    ):

        def warm():
            _refresh_studies_cache_once()
            _refresh_studies_cache_forever()

        threading.Thread(target=warm, daemon=True).start()
    yield


class ConfiguredFastMCP(FastMCP):
    """Keep alternate launchers subject to the same transport policy."""

    def __init__(self, **kwargs):
        _, self.startup_transport = validate_startup()
        provider = kwargs.pop("auth") if "auth" in kwargs else _build_auth_provider()
        self.identity_auth = CombinedAuth(provider)
        # CombinedAuth mounts OAuth routes itself: FastMCP 2's bearer-only
        # wrapper cannot admit bridge or rollout-exempt requests.
        super().__init__(**kwargs, auth=None, lifespan=_startup_lifespan)
        self.middleware.insert(0, IdentityMiddleware(self))
        self.middleware.insert(1, availability.StudyDataMiddleware())
        self.custom_route("/health", methods=["GET"])(study_data_health)

    async def run_async(self, transport=None, show_banner=True, **kwargs):
        # FastMCP's own default is stdio; use our configured HTTP default.
        transport = transport if transport is not None else get_mcp_config().mcp_server_transport
        validate_startup(transport)
        await super().run_async(transport=transport, show_banner=show_banner, **kwargs)

    async def run_stdio_async(self, show_banner=True, log_level=None):
        _, self.startup_transport = validate_startup("stdio")
        await super().run_stdio_async(show_banner=show_banner, log_level=log_level)

    def http_app(self, path=None, **kwargs):
        _, self.startup_transport = validate_startup(kwargs.get("transport", "http"))
        app = super().http_app(path=path, **kwargs)
        settings = self._deprecated_settings
        if self.startup_transport == "sse":
            paths = [path or settings.sse_path, settings.message_path]
        else:
            paths = [path or settings.streamable_http_path]
        self.identity_auth.mount(app, paths)
        return app

    def sse_app(self, path=None, message_path=None, middleware=None):
        _, self.startup_transport = validate_startup("sse")
        app = super().sse_app(path=path, message_path=message_path, middleware=middleware)
        self.identity_auth.mount(
            app,
            [path or self._deprecated_settings.sse_path,
             message_path or self._deprecated_settings.message_path],
        )
        return app


async def study_data_health(request):
    # Degraded is a serving state: keep readiness for login/schema/OncoTree.
    # Pending checks are not ready. Never expose check details here.
    return JSONResponse(
        {"study_data_available": availability.available(), "reason": availability.reason()},
        status_code=503 if availability.reason() == "checks_pending" else 200,
    )


# Construction validates even when main() is bypassed by fastmcp dev / ASGI.
mcp = ConfiguredFastMCP(
    name="cBioPortal MCP Server",
    instructions=_load_resource("system-prompt.md"),
    auth=_build_auth_provider(),
    website_url="https://www.cbioportal.org",
    icons=[
        mt.Icon(src="https://avatars.githubusercontent.com/u/9876251?s=48&v=4", mimeType="image/png")
    ],
)


def enforce_public_db_check() -> None:
    """Verify a filtering-off deployment once before admitting study data."""
    from cbioportal_mcp.study_authz import public_db_check

    if study_request.enabled() or availability.reason() != "checks_pending":
        return
    allowed_groups = rollout.get().public_db_allowed_groups
    if allowed_groups is None:
        return
    try:
        public_db_check.check(allowed_groups)
    except public_db_check.PublicDatabaseError as e:
        availability.complete("public_db_check_failed")
        logger.critical("Study data unavailable: public database startup check failed: %s", e)


def enforce_study_policy_coverage(database: str) -> None:
    """Run once at startup; filtering failures disable study data until restart."""
    from cbioportal_mcp.study_authz import startup_check

    if not study_request.enabled() or availability.reason() != "checks_pending":
        return
    settings = rollout.get()
    if (settings.auth_enforcement, settings.public_db_check) != ("enforce", "enforce"):
        availability.complete("rollout_not_enforced")
        logger.critical(
            "Study data unavailable: rollout_not_enforced "
            "(filtering requires both switches=enforce)"
        )
        return
    try:
        result = startup_check.run_startup_check(database)
        if result is None:
            raise RuntimeError("check did not complete")
    except startup_check.PolicyCoverageError as e:
        availability.complete("filtering_check_failed")
        logger.critical("❌ study filtering startup check failed: %s", startup_check.redact(e))
        return
    except Exception as e:  # noqa: BLE001 - fail closed, never echo raw text
        availability.complete("filtering_check_failed")
        logger.critical(
            "❌ study filtering startup check failed: unexpected %s", type(e).__name__
        )
        return
    availability.complete("ready")
    logger.info(
        "Study filtering: %s is covered by the row policies on %s (%s %s, %d objects)",
        result.user,
        database,
        "user" if result.target_is_user else "role",
        result.target,
        result.objects,
    )


def main():
    """Main entry point for the server."""
    config = get_mcp_config()
    logs.configure(config.mcp_server_transport)
    logger.info("🚀 Starting cBioPortal MCP Server with FastMCP...")

    # The lifespan starts the preload only after all startup checks.
    mcp.preload_studies = True

    # Set up OpenTelemetry → Datadog agent (no-op if env vars not set or agent unreachable).
    # DogStatsD tool metrics can still use the same middleware when only the
    # Datadog agent's UDP endpoint is configured.
    provider = configure_telemetry()
    if provider is not None or dogstatsd_metrics_configured():
        mcp.add_middleware(TelemetryMiddleware())

    transport = config.mcp_server_transport

    try:
        # For HTTP and SSE transports, we need to specify host and port
        http_transports = [TransportType.HTTP.value, TransportType.SSE.value]
        if transport in http_transports:
            # Use the configured bind host (defaults to 127.0.0.1, can be set to 0.0.0.0)
            # and bind port (defaults to 8000)
            run_kwargs = {
                "transport": transport,
                "host": config.mcp_bind_host,
                "port": config.mcp_bind_port,
            }
            if config.mcp_http_path:
                run_kwargs["path"] = config.mcp_http_path
            if transport == TransportType.HTTP.value and config.mcp_stateless_http:
                run_kwargs["stateless_http"] = True
            # Behind a TLS-terminating reverse proxy, uvicorn must trust
            # X-Forwarded-Proto or the trailing-slash 307 on /mcp will
            # downgrade https → http and strict clients (e.g. Claude
            # Desktop) refuse to follow. Opt-in via env so direct
            # deployments aren't asked to trust spoofed headers.
            uvicorn_config = {}
            if config.mcp_forwarded_allow_ips:
                uvicorn_config.update(
                    proxy_headers=True, forwarded_allow_ips=config.mcp_forwarded_allow_ips
                )
            if logs.use_json(transport):
                # uvicorn's own log config writes text to stderr; without it,
                # its records propagate to the root JSON handler.
                uvicorn_config["log_config"] = None
            if uvicorn_config:
                run_kwargs["uvicorn_config"] = uvicorn_config
            if logs.use_json(transport):
                # The banner is decorative text on stderr, which collectors read as an error.
                run_kwargs["show_banner"] = False
            mcp.run(**run_kwargs)
        else:
            # For stdio transport, no host or port is needed
            mcp.run(transport=transport)
    except ValueError as e:
        if "I/O operation on closed file" in str(e):
            # Handle the stdio buffer closed error gracefully
            logger.warning(f"Stdio transport initialization failed: {e}")
            logger.info("This may happen during subprocess cleanup. Server completed successfully.")
        else:
            # Re-raise other ValueError exceptions
            raise
    except Exception as e:
        logger.error(f"Failed to start MCP server: {e}")
        raise

def _mutation_frequency_guide_text() -> str:
    return _load_resource("mutation-frequency-guide.md")

def _clinical_data_guide_text() -> str:
    return _load_resource("clinical-data-guide.md")

def _sample_filtering_guide_text() -> str:
    return _load_resource("sample-filtering-guide.md")

def _common_pitfalls_guide_text() -> str:
    return _load_resource("common-pitfalls.md")

# Pitfall headers look like "### 1. 🚨 TITLE" or "### 5b. 🚨 TITLE".
_PITFALL_HEADER_RE = re.compile(r'^### (\d+[a-z]?)\.\s*.*$', re.MULTILINE)

def _pitfall_sort_key(number: str) -> tuple[int, str]:
    m = re.match(r'(\d+)(.*)', number)
    return (int(m.group(1)), m.group(2))

@lru_cache(maxsize=1)
def _common_pitfall_sections() -> dict[str, str]:
    """Split common-pitfalls.md into individually addressable sections by
    pitfall number.

    The full guide is ~4,300 words (~5,700 tokens), but callers that already
    know which pitfall applies — including system-prompt.md's own routing
    rules — only need one ~100-400 token section. Cached because the file is
    baked into the image and doesn't change at runtime.
    """
    text = _common_pitfalls_guide_text()
    headers = list(_PITFALL_HEADER_RE.finditer(text))
    sections: dict[str, str] = {}
    for i, m in enumerate(headers):
        start = m.start()
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        sections[m.group(1)] = text[start:end].rstrip()
    return sections

def _common_pitfall_fragment(number: str) -> str | None:
    """Return one pitfall's section text plus a short footer, or None if unknown."""
    section = _common_pitfall_sections().get(number)
    if section is None:
        return None
    return (
        f"{section}\n\n"
        f"---\n"
        f"(Excerpt of pitfall #{number} from cbioportal://common-pitfalls. "
        f"Read the full guide for the others.)"
    )

def _unknown_pitfall_message(number: str) -> str:
    available = ", ".join(
        sorted(_common_pitfall_sections().keys(), key=_pitfall_sort_key)
    )
    return (
        f"No pitfall numbered '{number}' in cbioportal://common-pitfalls.\n"
        f"Available pitfall numbers: {available}\n\n"
        'Use read_guide("cbioportal://common-pitfalls") for the full guide.'
    )

def _treatment_guide_text() -> str:
    return _load_resource("treatment-guide.md")

def _faq_guide_text() -> str:
    return _load_resource("faq-guide.md")

def _statistical_tests_guide_text() -> str:
    return _load_resource("statistical-tests-guide.md")

def _gene_expression_guide_text() -> str:
    return _load_resource("gene-expression-guide.md")

def _external_resources_guide_text() -> str:
    return _load_resource("external-resources-guide.md")

def _gene_resolution_guide_text() -> str:
    return _load_resource("gene-resolution-guide.md")

def _study_resolution_guide_text() -> str:
    return _load_resource("study-resolution-guide.md")

def _germline_guide_text() -> str:
    return _load_resource("germline-guide.md")

# --- MCP resources (decorator registers them) --------------------------------
@mcp.resource("cbioportal://mutation-frequency-guide")
def mutation_frequency_guide() -> str:
    return _mutation_frequency_guide_text()

@mcp.resource("cbioportal://clinical-data-guide")
def clinical_data_guide() -> str:
    return _clinical_data_guide_text()

@mcp.resource("cbioportal://sample-filtering-guide")
def sample_filtering_guide() -> str:
    return _sample_filtering_guide_text()

@mcp.resource("cbioportal://common-pitfalls")
def common_pitfalls_guide() -> str:
    return _common_pitfalls_guide_text()

@mcp.resource("cbioportal://treatment-guide")
def treatment_guide() -> str:
    return _treatment_guide_text()

@mcp.resource("cbioportal://faq-guide")
def faq_guide() -> str:
    return _faq_guide_text()

@mcp.resource("cbioportal://statistical-tests-guide")
def statistical_tests_guide() -> str:
    return _statistical_tests_guide_text()

@mcp.resource("cbioportal://gene-expression-guide")
def gene_expression_guide() -> str:
    return _gene_expression_guide_text()

@mcp.resource("cbioportal://external-resources-guide")
def external_resources_guide() -> str:
    return _external_resources_guide_text()

@mcp.resource("cbioportal://gene-resolution-guide")
def gene_resolution_guide() -> str:
    return _gene_resolution_guide_text()

@mcp.resource("cbioportal://study-resolution-guide")
def study_resolution_guide() -> str:
    return _study_resolution_guide_text()


@mcp.resource("cbioportal://germline-guide")
def germline_guide() -> str:
    return _germline_guide_text()


# Default and maximum rows clickhouse_run_select_query will return. A missing
# or overly broad LIMIT in agent-written SQL should not be able to flood the
# agent's context with an unbounded result set (mirrors MAX_LIST_LIMIT below).
# The default is CBIOPORTAL_MCP_MAX_RESULT_ROWS (100 when unset).
MAX_SELECT_MAX_ROWS = 10000
def _retry_dropped_connection(call):
    """Run a SELECT, once more after a dropped connection. A timeout is not retried: the query is just too heavy."""
    try:
        return call()
    except Exception as e:
        if not query_errors.is_transient_connection_error(str(e)):
            raise
        logger.warning("retrying a SELECT after a dropped connection: %s", e)
        time.sleep(0.5)
        return call()


def _column_names(table: str) -> list[str] | None:
    """Column names of a table for an error hint: from the schema cache, else DESCRIBE. None when unavailable."""
    try:
        table = _validate_table_name(table)
        cached = _cache_get(_schema_cache, ("columns", table))
        if cached is not None:
            return [c["name"] for c in cached["columns"]]
        from mcp_clickhouse.mcp_server import run_query

        raw = json.loads(run_query(f"DESCRIBE TABLE {table}"))
        return [row[0] for row in raw.get("rows", []) if row]
    except Exception:
        return None


def _table_names() -> list[str] | None:
    try:
        cached = _cache_get(_schema_cache, ("tables",))
        if cached is not None:
            return [t["name"] for t in cached["tables"]]
        from mcp_clickhouse.mcp_server import run_query

        return [row[0] for row in json.loads(run_query("SHOW TABLES")).get("rows", []) if row]
    except Exception:
        return None


DEFAULT_SELECT_MAX_ROWS = min(result_format.default_max_rows(), MAX_SELECT_MAX_ROWS)


@mcp.tool(
    description=f"""
    Execute a ClickHouse SQL SELECT query.

    ClickHouse dialect: function names are case-sensitive (median, quantile, countIf, toFloat64OrNull;
    not MEDIAN/QUANTILE/COUNTIF/TRY_CAST); use UNION ALL, never bare UNION; no correlated subqueries
    (use JOIN or IN); no quoted aliases (AS 'x'); check columns with clickhouse_list_table_columns
    before guessing. Details: cbioportal://common-pitfalls#24

    For complex analysis patterns, consult these query guides:
    - cbioportal://mutation-frequency-guide - Gene mutation frequency calculations with proper denominators
    - cbioportal://clinical-data-guide - Patient vs sample-level clinical data queries
    - cbioportal://sample-filtering-guide - Study/sample filtering; subtype in a mixed study: ONCOTREE_CODE
    - cbioportal://external-resources-guide - External linked resources: imaging, H&E / pathology slides, viewers
    - cbioportal://gene-resolution-guide - Ambiguous gene symbols and aliases
    - cbioportal://study-resolution-guide - Missing studies (e.g. HTAN OHSU), external portals, substitutes
    - cbioportal://treatment-guide - Treatments and drugs given to patients
    - cbioportal://gene-expression-guide - Expression, copy number, methylation, gene-pair correlation
    - cbioportal://germline-guide - Germline variants
    - cbioportal://statistical-tests-guide - Group comparisons and survival: return the data, hand off the test
    - cbioportal://faq-guide - What cancer types, data types and studies the database has
    - cbioportal://common-pitfalls - Common query mistakes and how to avoid them

    Args:
        max_rows: Maximum rows to return (default {DEFAULT_SELECT_MAX_ROWS}, max {MAX_SELECT_MAX_ROWS}).
            Prefer narrowing the query itself (add a LIMIT, aggregate, or filter) over raising this.

    Returns:
        - On success: {{"columns": [names], "rows": [[values in column order], ...],
          "row_count": n}}.
          Each row is an array aligned with "columns"; null is SQL NULL. If more rows matched
          than max_rows, "truncated": true and a "note" are added and row_count is the number
          returned (the exact total is not computed) — aggregate or filter instead of paging.
          Text cells over {result_format.max_cell_chars() or "unlimited"} chars end in
          "…[+N chars]"; "cut_cells" counts them per column and "cell_note" gives the
          substringUTF8 offsets that fetch the rest. Numbers and arrays are never cut.
        - On failure: {{"error_message": the ClickHouse error, "hint": how to fix the query}}.
          "hint" is present only for common errors. Fix the query and retry; if it keeps
          failing, tell the user in plain words which part of the request could not be run.
"""
)
@run_off_event_loop
def clickhouse_run_select_query(
    query: str, max_rows: int = DEFAULT_SELECT_MAX_ROWS
) -> dict[str, Any]:
    try:
        if study_request.enabled():
            study_request.email()
            study_request.guard_sql(query)
        safe_max_rows = max(1, min(int(max_rows), MAX_SELECT_MAX_ROWS))
        # run_select_query returns at most safe_max_rows + 1 rows (capped in
        # ClickHouse), so one extra row signals that the result was truncated.
        result = _retry_dropped_connection(
            lambda: run_select_query(
                query, query_label="clickhouse_run_select_query", max_rows=safe_max_rows
            )
        )
        public_note = _public_only_note()
        if result_format.is_compact():
            columns, rows = _select_table(result)
            response = result_format.select_result(
                columns, rows, max_rows=safe_max_rows, hard_max_rows=MAX_SELECT_MAX_ROWS
            )
            if public_note:
                response["study_scope_note"] = public_note
            return response
        if len(result) > safe_max_rows:
            return {
                **({"study_scope_note": public_note} if public_note else {}),
                "rows": result[:safe_max_rows],
                "truncated": True,
                "returned_rows": safe_max_rows,
                # No total_rows here: once ClickHouse stops scanning early, the
                # true total is unknown without a separate full COUNT(*), which
                # would defeat the point of stopping early.
                "note": (
                    f"Result truncated to {safe_max_rows} rows; more rows matched but the "
                    f"exact total is unknown because the query was capped during execution "
                    f"for efficiency. Narrow the query (add a LIMIT, aggregate, or filter) or "
                    f"pass a larger max_rows (up to {MAX_SELECT_MAX_ROWS}) to see more."
                ),
            }
        return {"rows": result, **({"study_scope_note": public_note} if public_note else {})}
    except Exception as e:
        logger.error(f"clickhouse_run_select_query: {e}")
        return query_errors.select_query_error(
            e, query, describe=_column_names, list_tables=_table_names
        )


@mcp.tool(
    description="""
    Retrieve a list of all tables in the current database.

    Returns:
        - On success: {"tables": [table names]}.
        - On failure: an object with a single field "error_message" containing a string describing the error.
"""
)
@run_off_event_loop
def clickhouse_list_tables() -> dict[str, Any]:
    logger.info("clickhouse_list_tables: called")

    try:
        cached = _cache_get(_schema_cache, ("tables",))
        if cached is not None:
            return _format_tables_response(cached)
        from mcp_clickhouse.mcp_server import run_query
        raw = json.loads(run_query("SHOW TABLES"))
        rows = raw.get("rows", [])
        result = [{"name": row[0]} for row in rows if row]
        logger.debug("clickhouse_list_tables result: %s", result)
        response = {"tables": result}
        _cache_put(_schema_cache, ("tables",), response)
        return _format_tables_response(response)
    except Exception as e:
        error_message = str(e)
        logger.error(f"clickhouse_list_tables: {error_message}")
        return {"error_message": error_message}


@mcp.tool(
    description="""
    Retrieve a list of all columns for the table in the current database.

    Returns:
        - On success: {"fields": ["name", "type", "comment"],
          "columns": [[name, type, comment], ...]}:
          one array per column, aligned with "fields". type is the ClickHouse data type;
          comment is the column description ("" when there is none).
        - On failure: an object with a single field "error_message" containing a string describing the error.
"""
)
@run_off_event_loop
def clickhouse_list_table_columns(table: str) -> dict[str, Any]:
    logger.info("clickhouse_list_table_columns: called")

    try:
        table = _validate_table_name(table)
        cached = _cache_get(_schema_cache, ("columns", table))
        if cached is not None:
            return _format_columns_response(cached)
        from mcp_clickhouse.mcp_server import run_query
        raw = json.loads(run_query(f"DESCRIBE TABLE {table}"))
        columns_list = raw.get("columns", [])
        rows = raw.get("rows", [])
        # DESCRIBE TABLE returns: name, type, default_type, default_expression, comment, ...
        col_idx = {name: i for i, name in enumerate(columns_list)}
        name_idx = col_idx.get("name", 0)
        type_idx = col_idx.get("type", 1)
        comment_idx = col_idx.get("comment", 4)
        result = []
        for row in rows:
            entry = {
                "name": row[name_idx] if len(row) > name_idx else "",
                "type": row[type_idx] if len(row) > type_idx else "",
            }
            if len(row) > comment_idx and row[comment_idx]:
                entry["comment"] = row[comment_idx]
            result.append(entry)
        logger.debug("clickhouse_list_table_columns result: %s", result)
        response = {"columns": result}
        _cache_put(_schema_cache, ("columns", table), response)
        return _format_columns_response(response)
    except Exception as e:
        error_message = str(e)
        logger.error(f"clickhouse_list_table_columns: {error_message}")
        return {"error_message": error_message}


# The schema cache stores the legacy shapes; these convert on the way out so
# CBIOPORTAL_MCP_RESULT_FORMAT never has to be part of a cache key.
_COLUMN_FIELDS = ("name", "type", "comment")


def _format_tables_response(response: dict) -> dict:
    if not result_format.is_compact():
        return response
    return {"tables": [t["name"] for t in response["tables"]]}


def _format_columns_response(response: dict) -> dict:
    if not result_format.is_compact():
        return response
    return {
        "fields": list(_COLUMN_FIELDS),
        "columns": [[c.get(f, "") for f in _COLUMN_FIELDS] for c in response["columns"]],
    }


def run_select_query(query: str, *, query_label: str, max_rows: int | None = None) -> list[dict]:
    """
    Execute arbitrary ClickHouse SQL SELECT query.

    Note: CTEs (WITH ... AS) are supported. Query validation is handled at the
    database level via read-only user permissions (see authentication/permissions.py).

    Args:
        query_label: Identifies the call site for telemetry (a Datadog span +
            metric tag), e.g. "study_guide.counts". run_select_query() is a
            single funnel for every SELECT this server runs, so without a
            per-call-site label its own latency metric would average a cheap
            lookup together with an expensive multi-table aggregate. Use
            "area.purpose", not the raw SQL text.
        max_rows: When given, ClickHouse returns at most max_rows + 1 rows (see
            _with_row_cap), so callers can detect truncation without fetching
            the full result.

    Returns:
        list: A list of rows, where each row is a dictionary with column names as keys and corresponding values.
    """
    from mcp_clickhouse.mcp_server import run_query

    # DB-level read-only permissions (enforced on startup) prevent non-SELECT queries,
    # so we don't need application-level query filtering. This allows CTEs (WITH ... AS).
    if max_rows is not None:
        query = _with_row_cap(query, max_rows)
    logger.debug("run_select_query: delegate the query to run_query tool of ClickHouse MCP")
    with study_request.user_query(), traced_db_query(query_label):
        ch_query_result = json.loads(run_query(query))
        result = zip_select_query_result(ch_query_result)
    return result


def _with_row_cap(query: str, max_rows: int) -> str:
    """Wrap a SELECT so ClickHouse returns at most max_rows + 1 rows.

    A LIMIT on an outer query works for any SELECT (CTEs, UNIONs, queries that already have their own
    LIMIT) and lets the engine stop early. Query-level settings such as max_result_rows can't be used
    here: mcp-clickhouse runs queries with readonly=1, which forbids changing settings.

    The inner query goes on its own lines so a comment on its last line ("LIMIT 10 -- top 10")
    ends at the newline instead of commenting out the closing parenthesis and outer LIMIT.
    """
    inner = query.strip().rstrip(";").strip()
    return f"SELECT * FROM (\n{inner}\n) LIMIT {int(max_rows) + 1}"


class SelectRows(list):
    """run_select_query's list of row dicts, plus the positional result it came from.

    The dicts drop empty and NULL values, so they lose the column order and
    any all-empty column; the compact tool format needs both. Carrying them
    here keeps run_select_query's signature (and its callers) unchanged.
    """

    def __init__(self, records, columns, raw_rows):
        super().__init__(records)
        self.columns = list(columns)
        self.raw_rows = raw_rows


def zip_select_query_result(ch_query_result) -> SelectRows:
    """
    Join columns and corresponding row values into dictionaries skipping dictionary entries if value is emtpy or None
    """
    columns = ch_query_result["columns"]
    rows = ch_query_result["rows"]
    result = []
    for row in rows:
        result.append({k: v for k, v in zip(columns, row, strict=False) if v not in ("", None)})
    return SelectRows(result, columns, rows)


def _select_table(result: list[dict]) -> tuple[list[str], list]:
    """(columns, positional rows) for a run_select_query result."""
    if isinstance(result, SelectRows):
        return result.columns, result.raw_rows
    # A plain list of dicts (e.g. a test double): best-effort column order.
    table = result_format.records_to_table(result)
    return table["columns"], table["rows"]


# Resource Access Tools for AI Agents
GENERAL_GUIDE_URI_PREFIX = "cbioportal://general-guide/"
STUDY_GUIDE_URI_PREFIX = "cbioportal://study-guide/"


@mcp.tool()
@run_off_event_loop
def list_guides() -> list[dict]:
    """List all available query guides with their URIs and descriptions.

    Lists every topical guide with its URI. Use it when no guide named in the instructions fits the question.

    Includes:
      - Core guides baked into the MCP image (mutation-frequency, clinical-data, etc.)
      - Deployment-specific general guides under resources/guides/, accessed via
        get_general_guide(name). Use these for anything that's specific to the
        local deployment (e.g. data-source provenance, institutional policies).
      - Study-specific guides under resources/study-guides/, accessed via
        get_study_guide(study_id).
    """
    deployment_guides = [
        {
            "uri": f"{GENERAL_GUIDE_URI_PREFIX}{name}",
            "description": f"Deployment-specific guide — call get_general_guide('{name}')"
        }
        for name in _list_available_general_guides()
    ]
    return deployment_guides + [
        {
            "uri": "cbioportal://mutation-frequency-guide",
            "description": "Comprehensive guide for calculating gene mutation frequencies with gene-specific profiling denominators"
        },
        {
            "uri": "cbioportal://clinical-data-guide",
            "description": "Guide for querying clinical data including patient vs sample level considerations"
        },
        {
            "uri": "cbioportal://sample-filtering-guide",
            "description": "Guide for filtering samples and studies in cBioPortal queries, including a subtype inside a multi-subtype study (e.g. adenoid cystic carcinoma in acc_2019: filter by ONCOTREE_CODE)"
        },
        {
            "uri": "cbioportal://common-pitfalls",
            "description": "Guide to avoid common mistakes when querying cBioPortal data. If you already know which numbered pitfall applies, fetch just that section via read_guide(\"cbioportal://common-pitfalls#<number>\") (e.g. #16) instead of the full guide"
        },
        {
            "uri": "cbioportal://treatment-guide",
            "description": "Guide for querying treatment/clinical event data including drug agents, timelines, and linking to genomic data"
        },
        {
            "uri": "cbioportal://faq-guide",
            "description": "General cBioPortal FAQ: what cancer types, data types and studies the database has, history, how to cite, reference genome, abbreviations, GISTIC thresholds, API access, germline support"
        },
        {
            "uri": "cbioportal://statistical-tests-guide",
            "description": "Statistical test selection guide — decision matrix for choosing Fisher's exact, Wilcoxon, chi-squared, t-test, ANOVA, etc. based on data type and group count"
        },
        {
            "uri": "cbioportal://gene-expression-guide",
            "description": "Gene expression / copy-number / methylation analysis. Covers genetic_alteration_derived, profile_type discovery, and the gene_pair_coexpression view for Spearman correlation between two genes"
        },
        {
            "uri": "cbioportal://external-resources-guide",
            "description": "Guide for finding external linked resources such as imaging, H&E or pathology slides, histology images, Minerva, HTAN, or other resource_* table links before declaring data unavailable"
        },
        {
            "uri": "cbioportal://gene-resolution-guide",
            "description": "Guide for resolving ambiguous gene symbols, aliases, gene families, and shorthand such as CD3 before querying expression or alteration data"
        },
        {
            "uri": "cbioportal://study-resolution-guide",
            "description": "Guide for resolving requested studies when list_studies finds nothing (e.g. HTAN centers such as OHSU, which appear only as atlas codes in study ids), avoiding silent substitute cohorts, and redirecting to known external cBioPortal instances when data is not in this deployment"
        },
        {
            "uri": "cbioportal://germline-guide",
            "description": "Guide for querying germline variant data — storage columns, study discovery, query patterns, and somatic vs germline considerations"
        },
        {
            "uri": "cbioportal://study-guide/{study_id}",
            "description": "Dynamic study-specific guide - use get_study_guide(study_id) tool to generate"
        }
    ]


@mcp.tool()
@run_off_event_loop
def read_guide(uri: str) -> str:
    """Read the content of a specific guide by URI.

    Use this after calling list_guides() to read the detailed content of guides.

    Args:
        uri: The guide URI (e.g., "cbioportal://mutation-frequency-guide"). For
            cbioportal://common-pitfalls, append "#<number>" (e.g.
            "cbioportal://common-pitfalls#16") to fetch a single pitfall
            instead of the full guide, when you already know which one applies.
            The cbioportal://general-guide/<name> and
            cbioportal://study-guide/<study_id> URIs from list_guides() work
            too, the same as get_general_guide(name) and get_study_guide(study_id).
    """
    if uri.startswith("cbioportal://common-pitfalls#"):
        number = uri.split("#", 1)[1]
        fragment = _common_pitfall_fragment(number)
        return fragment if fragment is not None else _unknown_pitfall_message(number)

    if uri.startswith(GENERAL_GUIDE_URI_PREFIX):
        return _general_guide_text(uri.removeprefix(GENERAL_GUIDE_URI_PREFIX))
    if uri.startswith(STUDY_GUIDE_URI_PREFIX):
        return _study_guide_text(uri.removeprefix(STUDY_GUIDE_URI_PREFIX))

    # Resource content mapping
    resources = {
        "cbioportal://mutation-frequency-guide": _mutation_frequency_guide_text(),
        "cbioportal://clinical-data-guide": _clinical_data_guide_text(),
        "cbioportal://sample-filtering-guide": _sample_filtering_guide_text(),
        "cbioportal://common-pitfalls": _common_pitfalls_guide_text(),
        "cbioportal://treatment-guide": _treatment_guide_text(),
        "cbioportal://faq-guide": _faq_guide_text(),
        "cbioportal://statistical-tests-guide": _statistical_tests_guide_text(),
        "cbioportal://gene-expression-guide": _gene_expression_guide_text(),
        "cbioportal://external-resources-guide": _external_resources_guide_text(),
        "cbioportal://gene-resolution-guide": _gene_resolution_guide_text(),
        "cbioportal://study-resolution-guide": _study_resolution_guide_text(),
        "cbioportal://germline-guide": _germline_guide_text()
    }

    if uri not in resources:
        available_list = "\n".join(f"  - {r}" for r in resources.keys())
        return (
            f"Resource not found: {uri}.\n"
            f"Available resources:\n{available_list}\n"
            f"  - {GENERAL_GUIDE_URI_PREFIX}<name> (deployment-specific guides)\n"
            f"  - {STUDY_GUIDE_URI_PREFIX}<study_id>\n\n"
            "Use list_guides() for descriptions, or get_study_guide(study_id) for study-specific guides."
        )

    return resources[uri]


@mcp.tool()
@run_off_event_loop
def get_general_guide(name: str) -> str:
    """Get a deployment-specific general guide by name.

    Reads `resources/guides/{name}.md`. Deployments can drop additional
    `.md` files into that directory (or replace its contents) to publish
    guides that aren't appropriate for the upstream image — e.g. local
    data governance, custom tool integrations, or deployment-specific
    data sources.

    Call list_guides() first to see what's available in this deployment.

    Args:
        name: The guide name without the .md extension (e.g. "cdsi-info").
    """
    return _general_guide_text(name)


def _general_guide_text(name: str) -> str:
    """get_general_guide's result; read_guide serves general-guide URIs with it too."""
    if not name or '/' in name or '\\' in name or name.startswith('.'):
        return f"Error: invalid guide name '{name}'"
    content = _load_general_guide(name)
    if content is None:
        available = _list_available_general_guides()
        if available:
            available_list = "\n".join(f"  - {n}" for n in available)
            return f"General guide '{name}' not found.\nAvailable:\n{available_list}"
        return f"General guide '{name}' not found. No deployment-specific guides are configured."
    return content


def _similar_study_identifiers(study_id: str, limit: int = 10) -> list[dict]:
    """Find studies whose identifier shares a token with study_id.

    Used only to help the agent recover from a near-miss identifier. Tokens come from
    an already-validated study_id, so they are safe to interpolate.
    """
    tokens = [t for t in re.split(r"[_-]+", study_id.lower()) if len(t) >= 3]
    if not tokens:
        return []
    clauses = " OR ".join(f"lower(cancer_study_identifier) LIKE '%{t}%'" for t in tokens)
    try:
        return run_select_query(f"""
            SELECT cancer_study_identifier, name
            FROM cancer_study
            WHERE {clauses}
            LIMIT {int(limit)}
        """, query_label="similar_study_identifiers") or []
    except Exception as e:
        logger.error(f"Error looking up studies similar to {study_id}: {e}")
        return []


def _study_not_in_deployment_message(study_id: str) -> str:
    """Explain a study-lookup miss without asserting the study does not exist.

    The previous wording ("Study 'X' not found") was relayed to users as "this study
    does not exist in cBioPortal", which was wrong for studies that are live on
    another instance or simply spelled differently. The text never mentions access:
    a study the caller cannot read must look exactly like one that is not there.
    """
    lines = [
        f"Identifier '{study_id}' did not match any study in the database this "
        f"deployment is connected to.",
        "",
        "This is NOT proof the study does not exist anywhere. Before you tell the user "
        "it was not found, rule out both of these:",
        "",
        "1. **Different identifier.** Search rather than guess: "
        "`SELECT cancer_study_identifier, name FROM cancer_study "
        "WHERE lower(name) LIKE '%<disease>%'`.",
        "2. **Another cBioPortal instance.** Public cbioportal.org, pedcbioportal, and "
        "GENIE hold different study sets — read `cbioportal://study-resolution-guide`.",
    ]

    candidates = _similar_study_identifiers(study_id)
    if candidates:
        lines += ["", "Studies in this deployment with a similar identifier:", ""]
        for row in candidates:
            ident = row.get("cancer_study_identifier", "?")
            name = row.get("name", "")
            lines.append(f"- `{ident}`" + (f" — {name}" if name else ""))

    lines += [
        "",
        f"Do not tell the user that '{study_id}' does not exist. If none of the above "
        f"resolves it, say you could not find a study matching '{study_id}' in this "
        f"database, and offer the candidates above or the other instances.",
    ]
    return "\n".join(lines)


@mcp.tool()
@run_off_event_loop
def get_study_guide(study_id: str) -> str:
    """Get a guide for a specific cBioPortal study.

    First checks for a pre-generated guide in resources/study-guides/{study_id}.md.
    If not found, dynamically generates one by querying the database.

    Pre-generated guides may include curated notes and tips specific to each study.

    Args:
        study_id: The cancer study identifier (e.g., "msk_chord_2024", "brca_tcga_pan_can_atlas_2018")

    Returns:
        A markdown-formatted guide specific to the requested study
    """
    return _study_guide_text(study_id)


def _submit_in_context(executor: ThreadPoolExecutor, fn, /, *args, **kwargs):
    """executor.submit(fn, ...) in a copy of the caller's contextvars.

    Pool threads don't inherit contextvars, so without this the query's
    db.query span loses its enclosing tool span (and the FastMCP request
    context). Each submission gets its own copy: a Context can't be entered
    by two threads at once.
    """
    return executor.submit(contextvars.copy_context().run, fn, *args, **kwargs)


def _study_guide_text(study_id: str) -> str:
    """get_study_guide's result; read_guide serves study-guide URIs with it too."""
    # Validate study_id to prevent SQL injection
    try:
        study_id = _validate_study_id(study_id)
    except ValueError as e:
        return f"Error: {str(e)}"

    if study_request.enabled():
        study_request.email()
        visible = run_select_query(
            f"SELECT 1 FROM cancer_study WHERE lower(cancer_study_identifier) = "
            f"lower('{study_id}') LIMIT 1",
            query_label="study_guide.visibility",
        )
        if not visible:
            return f"Study '{study_id}' is unavailable."

    # First, check for a pre-generated guide file. `_load_study_guide` returns
    # None when no guide file exists (fall through to dynamic); it raises when
    # a guide was resolved but couldn't be read — that's a real problem and
    # we surface it rather than silently degrading.
    try:
        static_guide = _load_study_guide(study_id)
    except Exception as e:
        logger.error(f"Error reading resolved static guide for {study_id}: {e}")
        return f"Error: A study guide was found for '{study_id}' but could not be read: {e}"
    if static_guide:
        logger.info(f"Loaded static study guide for {study_id}")
        return static_guide

    # Study ids match case-insensitively below, so key the cache the same way.
    cache_key = study_id.lower()
    cached = None if study_request.enabled() else _cache_get(_study_guide_cache, cache_key)
    if cached is not None:
        return cached

    # Fall back to dynamic generation
    logger.info(f"Generating dynamic study guide for {study_id}")
    try:
        guide_sections = []

        # 1. Basic study info
        # Match case-insensitively: identifiers are lowercase by convention, but a
        # user who types 'NBL_MSK_2023' must not be told the study is missing.
        study_info = run_select_query(f"""
            SELECT
                cancer_study_identifier,
                name,
                description,
                type_of_cancer_id
            FROM cancer_study
            WHERE lower(cancer_study_identifier) = lower('{study_id}')
        """, query_label="study_guide.study_info")

        if not study_info:
            return _study_not_in_deployment_message(study_id)

        info = study_info[0]
        # Adopt the identifier exactly as the database spells it, so every section
        # below queries the real study rather than the user's casing.
        study_id = info.get("cancer_study_identifier") or study_id
        guide_sections.append(f"""# Study Guide: {info.get('name', study_id)}

**Study ID:** `{study_id}`
**Cancer Type:** {info.get('type_of_cancer_id', 'N/A')}
**Description:** {info.get('description', 'N/A')}
""")

        # Sections 2-7 below only depend on study_id, not on each other or on
        # section order, so they're fired concurrently here instead of one
        # ClickHouse round trip at a time -- each pays the same fixed
        # per-call connection overhead (see run_select_query), so six
        # sequential calls cost roughly six times that overhead in wall
        # clock, while six concurrent ones cost roughly one. Results are
        # still consumed in the original section order below, so the guide's
        # output is unchanged regardless of which query finishes first.
        with ThreadPoolExecutor(max_workers=6) as executor:
            counts_future = _submit_in_context(
                executor,
                run_select_query,
                f"""
                    SELECT
                        COUNT(DISTINCT patient_unique_id) as patient_count,
                        COUNT(DISTINCT sample_unique_id) as sample_count
                    FROM clinical_data_derived
                    WHERE cancer_study_identifier = '{study_id}'
                """,
                query_label="study_guide.counts",
            )
            profiles_future = _submit_in_context(
                executor,
                run_select_query,
                f"""
                    SELECT DISTINCT
                        gp.genetic_alteration_type,
                        gp.datatype,
                        gp.name
                    FROM genetic_profile gp
                    WHERE gp.cancer_study_identifier = '{study_id}'
                """,
                query_label="study_guide.profiles",
            )
            panels_future = _submit_in_context(
                executor,
                run_select_query,
                f"""
                    SELECT DISTINCT gene_panel_id, COUNT(DISTINCT sample_unique_id) as sample_count
                    FROM sample_to_gene_panel_derived
                    WHERE cancer_study_identifier = '{study_id}'
                    GROUP BY gene_panel_id
                    ORDER BY sample_count DESC
                    LIMIT 10
                """,
                query_label="study_guide.panels",
            )
            attrs_future = _submit_in_context(
                executor,
                run_select_query,
                f"""
                    SELECT DISTINCT attribute_name, COUNT(DISTINCT sample_unique_id) as coverage
                    FROM clinical_data_derived
                    WHERE cancer_study_identifier = '{study_id}'
                    GROUP BY attribute_name
                    ORDER BY coverage DESC
                    LIMIT 20
                """,
                query_label="study_guide.attrs",
            )
            top_genes_future = _submit_in_context(
                executor,
                run_select_query,
                f"""
                    SELECT
                        hugo_gene_symbol,
                        COUNT(DISTINCT sample_unique_id) as altered_samples
                    FROM genomic_event_derived
                    WHERE cancer_study_identifier = '{study_id}'
                        AND variant_type = 'mutation'
                        AND mutation_status != 'UNCALLED'
                    GROUP BY hugo_gene_symbol
                    ORDER BY altered_samples DESC
                    LIMIT 10
                """,
                query_label="study_guide.top_genes",
            )
            sample_types_future = _submit_in_context(
                executor,
                run_select_query,
                f"""
                    SELECT attribute_value as sample_type, COUNT(DISTINCT sample_unique_id) as count
                    FROM clinical_data_derived
                    WHERE cancer_study_identifier = '{study_id}'
                        AND attribute_name = 'SAMPLE_TYPE'
                    GROUP BY attribute_value
                    ORDER BY count DESC
                """,
                query_label="study_guide.sample_types",
            )

            # 2. Patient and sample counts
            counts = counts_future.result()
        if counts:
            c = counts[0]
            guide_sections.append(f"""## Cohort Statistics
- **Patients:** {c.get('patient_count', 'N/A'):,}
- **Samples:** {c.get('sample_count', 'N/A'):,}
""")

        # 3. Available data types
        profiles = profiles_future.result()
        if profiles:
            guide_sections.append("## Available Data Types\n")
            for p in profiles:
                guide_sections.append(f"- **{p.get('genetic_alteration_type', 'Unknown')}**: {p.get('name', 'N/A')}")
            guide_sections.append("")

        # 4. Gene panels used
        panels = panels_future.result()
        if panels:
            guide_sections.append("## Gene Panels\n")
            for p in panels:
                panel_id = p.get('gene_panel_id', 'Unknown')
                count = p.get('sample_count', 0)
                if panel_id == 'WES':
                    guide_sections.append(f"- **{panel_id}** (Whole Exome): {count:,} samples — all genes profiled")
                else:
                    guide_sections.append(f"- **{panel_id}**: {count:,} samples")
            guide_sections.append("")

        # 5. Clinical attributes available
        attrs = attrs_future.result()
        if attrs:
            guide_sections.append("## Available Clinical Attributes\n")
            guide_sections.append("| Attribute | Samples with Data |")
            guide_sections.append("|-----------|------------------|")
            for a in attrs:
                guide_sections.append(f"| {a.get('attribute_name', 'Unknown')} | {a.get('coverage', 0):,} |")
            guide_sections.append("")

        # 6. Top mutated genes (if mutation data exists)
        top_genes = top_genes_future.result()
        if top_genes:
            guide_sections.append("## Top Mutated Genes\n")
            guide_sections.append("| Gene | Altered Samples |")
            guide_sections.append("|------|----------------|")
            for g in top_genes:
                guide_sections.append(f"| {g.get('hugo_gene_symbol', 'Unknown')} | {g.get('altered_samples', 0):,} |")
            guide_sections.append("")

        # 7. Sample type distribution
        sample_types = sample_types_future.result()
        if sample_types:
            guide_sections.append("## Sample Types\n")
            for st in sample_types:
                guide_sections.append(f"- **{st.get('sample_type', 'Unknown')}**: {st.get('count', 0):,} samples")
            guide_sections.append("")

        # 8. Query tips for this study
        guide_sections.append(f"""## Query Tips for {study_id}

```sql
-- Get all samples in this study
SELECT DISTINCT sample_unique_id, patient_unique_id
FROM clinical_data_derived
WHERE cancer_study_identifier = '{study_id}';

-- Get mutations for a specific gene
SELECT sample_unique_id, hugo_gene_symbol, mutation_variant, mutation_type
FROM genomic_event_derived
WHERE cancer_study_identifier = '{study_id}'
    AND hugo_gene_symbol = 'TP53'
    AND variant_type = 'mutation';

-- Get clinical data for specific attributes
SELECT sample_unique_id, attribute_name, attribute_value
FROM clinical_data_derived
WHERE cancer_study_identifier = '{study_id}'
    AND attribute_name IN ('CANCER_TYPE', 'SAMPLE_TYPE', 'OS_MONTHS');
```
""")

        guide = "\n".join(guide_sections)
        if not study_request.enabled():
            _cache_put(_study_guide_cache, cache_key, guide)
        return guide

    except Exception as e:
        logger.error(f"get_study_guide error: {e}")
        return f"Error generating study guide for '{study_id}': {str(e)}"


# Maximum allowed limit for list queries to prevent expensive unbounded queries
MAX_LIST_LIMIT = 100
CBIOPORTAL_STUDY_SUMMARY_URL_TEMPLATE = "https://www.cbioportal.org/study/summary?id={study_id}"


def _study_summary_url(study_id: str) -> str:
    return CBIOPORTAL_STUDY_SUMMARY_URL_TEMPLATE.format(study_id=study_id)


def _public_only_note() -> str | None:
    if not study_request.enabled():
        return None
    # The row policy exposes only caller + public rows; exclude the public email.
    try:
        rows = run_select_query(
            "SELECT 1 FROM user_study WHERE email != '' AND valid_until > now() LIMIT 1",
            query_label="study_scope.private_grants",
        )
    except Exception:
        # Do not log database exception text: it may contain a caller's email.
        logger.warning("Could not determine public-only study status")
        return "Public-only study status could not be determined; interpret frequencies with care."
    return None if rows else study_request.PUBLIC_ONLY_NOTE


# How long a cached study snapshot is served before an on-demand call
# refetches it. The underlying data only changes via the daily clone job, so
# this is a fallback staleness bound, not the primary refresh mechanism: see
# STUDIES_CACHE_REFRESH_INTERVAL_SECONDS below for that.
STUDIES_CACHE_TTL_SECONDS = 900

# How often the background loop started in main() proactively refetches,
# well ahead of STUDIES_CACHE_TTL_SECONDS expiry, so a live list_studies()
# call almost never lands on the request that pays for the ClickHouse round
# trip -- only the periodic background refresh does. Kept with headroom
# below the TTL so a slow or delayed refresh cycle doesn't still let the
# cache go stale before the next one lands.
STUDIES_CACHE_REFRESH_INTERVAL_SECONDS = 600

_studies_cache_lock = threading.Lock()
_studies_cache_rows: tuple[tuple[tuple[str, object], ...], ...] | None = None
_studies_cache_fetched_at: float = 0.0


def _clear_studies_cache() -> None:
    """Reset the cached study snapshot. Test hook; not used at runtime."""
    global _studies_cache_rows, _studies_cache_fetched_at
    with _studies_cache_lock:
        _studies_cache_rows = None
        _studies_cache_fetched_at = 0.0


def _fetch_and_store_studies() -> tuple[tuple[tuple[str, object], ...], ...]:
    """Query ClickHouse for every study's full detail and store it as the
    cache snapshot. Caller must hold _studies_cache_lock.

    sample_count is precomputed onto cancer_study by
    sql/6-add-study-data-type-counts.sql in the daily clone pipeline, so this
    is a single-table scan with no joins or aggregation.
    """
    global _studies_cache_rows, _studies_cache_fetched_at
    query = """
                SELECT
                    cs.cancer_study_identifier,
                    cs.name,
                    cs.description,
                    cs.type_of_cancer_id,
                    cs.sample_count
                FROM cancer_study cs
                ORDER BY cs.sample_count DESC
            """
    rows = run_select_query(query, query_label="list_studies.all_studies")
    _studies_cache_rows = tuple(tuple(row.items()) for row in rows)
    _studies_cache_fetched_at = time.monotonic()
    return _studies_cache_rows


def _all_studies_query() -> tuple[tuple[tuple[str, object], ...], ...]:
    """Return every study's full detail, refetched on-demand if the cache is
    missing or older than STUDIES_CACHE_TTL_SECONDS.

    Mirrors cbioportal's own /api/studies?projection=DETAILED, which caches
    the entire study list rather than one entry per distinct query shape.
    list_studies() filters this single snapshot in Python by search/limit/
    verbose, so every call is a cache hit regardless of the search term used.

    In steady state the background loop started by _startup_lifespan keeps this fresh before
    TTL ever expires (see STUDIES_CACHE_REFRESH_INTERVAL_SECONDS), so this
    on-demand path is normally only exercised on the very first call after a
    cold start, or if that background loop has stalled.

    Holds the lock across the refetch (not just the cache read) so concurrent
    callers past TTL expiry queue behind one refresh instead of each firing
    their own identical ClickHouse query.
    """
    with _studies_cache_lock:
        now = time.monotonic()
        if (
            _studies_cache_rows is not None
            and (now - _studies_cache_fetched_at) < STUDIES_CACHE_TTL_SECONDS
        ):
            return _studies_cache_rows

        return _fetch_and_store_studies()


def _refresh_studies_cache_once() -> None:
    """Run a single proactive background refresh cycle. Best-effort: a
    failed fetch is logged and left for the next cycle rather than raised,
    so one bad refresh doesn't take down the background loop.
    """
    availability.require()
    if study_request.enabled():
        return
    try:
        with _studies_cache_lock:
            _fetch_and_store_studies()
    except Exception as e:
        logger.warning(f"Background list_studies cache refresh failed: {e}")


def _refresh_studies_cache_forever() -> None:
    """Background loop: proactively refetch the study cache every
    STUDIES_CACHE_REFRESH_INTERVAL_SECONDS for the life of the process. Runs
    on a daemon thread started by _startup_lifespan after startup checks,
    when main() requests preload; it follows the initial startup warm-up.
    """
    while True:
        time.sleep(STUDIES_CACHE_REFRESH_INTERVAL_SECONDS)
        _refresh_studies_cache_once()


def _filter_studies(search: str | None, limit: int, verbose: bool) -> list[dict]:
    """Filter, limit, and shape the cached full study list for list_studies()."""
    if study_request.enabled():
        study_request.email()
        fields = "cancer_study_identifier, name, type_of_cancer_id, sample_count"
        if verbose:
            fields += ", description"
        haystack = (
            "lower(concat(cancer_study_identifier, ' ', name, ' ', "
            "type_of_cancer_id, ' ', coalesce(description, '')))"
        )
        tokens = re.findall(r"[a-z0-9]+", (search or "").lower())
        where = " AND ".join(f"position({haystack}, '{t}') > 0" for t in tokens) or "1"
        return run_select_query(
            f"SELECT {fields} FROM cancer_study WHERE {where} "
            f"ORDER BY sample_count DESC LIMIT {int(limit)}",
            query_label="list_studies.visible",
        )
    rows = [dict(row) for row in _all_studies_query()]

    if search:
        # Every word must appear somewhere ("TARGET neuroblastoma" matches "Pediatric
        # Neuroblastoma (TARGET, 2018)"); rows containing the whole phrase come first.
        needle = search.lower().strip()
        tokens = re.findall(r"[a-z0-9]+", needle)

        def haystack(row: dict) -> str:
            return " ".join(
                [row["cancer_study_identifier"], row["name"], row["type_of_cancer_id"], row["description"] or ""]
            ).lower()

        phrase = [row for row in rows if needle in haystack(row)]
        words = [row for row in rows if needle not in haystack(row) and all(t in haystack(row) for t in tokens)]
        rows = phrase + words

    rows = rows[:limit]

    if not verbose:
        for row in rows:
            row.pop("description", None)

    return rows


NO_STUDY_MATCH_NOTE = (
    "No studies matched {search!r}. Before saying the study isn't available, read "
    "cbioportal://study-resolution-guide: names can omit centers or consortia (HTAN centers appear only "
    "as atlas codes in study ids, e.g. hta9 = OHSU), try fewer words, or it may be on another cBioPortal "
    "instance."
)


@mcp.tool()
@run_off_event_loop
def list_studies(search: str = None, limit: int = 20, verbose: bool = False) -> list[dict]:
    """List available cBioPortal studies.

    Studies with pre-generated guides (in resources/study-guides/) will have has_guide=True.

    Args:
        search: Optional words to filter studies by; every word must appear in the name, identifier, cancer type, or description (any order). Search one study at a time.
        limit: Maximum number of studies to return (default 20, max 100)
        verbose: Include longer study description text. Defaults to false for faster first-connect discovery.

    Returns:
        List of studies with identifiers, names, cancer types, sample counts, cBioPortal URLs,
        and guide availability. Descriptions are included only when verbose=true. A search
        with no matches returns a single {"note": ...} pointing to the study-resolution-guide.
    """
    available_guides = set(_list_available_study_guides())

    # Clamp limit to safe bounds
    safe_limit = max(1, min(int(limit), MAX_LIST_LIMIT))

    try:
        results = _filter_studies(search, safe_limit, bool(verbose))
        public_note = _public_only_note()
        if search and not results:
            return [{
                "note": NO_STUDY_MATCH_NOTE.format(search=search),
                **({"study_scope_note": public_note} if public_note else {}),
            }]

        # Add has_guide field
        for study in results:
            study_id = study.get('cancer_study_identifier', '')
            study['has_guide'] = study_id in available_guides
            if study_id:
                study['url'] = _study_summary_url(study_id)

        if public_note:
            results.append({"note": public_note})
        return results

    except Exception as e:
        logger.error(f"list_studies error: {e}")
        return [{"error": str(e)}]


@mcp.tool()
@run_off_event_loop
def list_study_guides() -> list[str]:
    """List all studies that have pre-generated guides available.

    Returns:
        List of study identifiers that have curated guides in resources/study-guides/
    """
    guides = _list_available_study_guides()
    if study_request.enabled():
        study_request.email()
        identifiers = ", ".join(f"'{_validate_study_id(g)}'" for g in guides)
        if not identifiers:
            return []
        visible = run_select_query(
            f"SELECT cancer_study_identifier FROM cancer_study "
            f"WHERE cancer_study_identifier IN ({identifiers})",
            query_label="study_guides.visible",
        )
        allowed = {row["cancer_study_identifier"] for row in visible}
        return [g for g in guides if g in allowed]
    return guides


_ONCOTREE_CODE_LOOKUP_LIMIT = 500
_HEMATOLOGIC_TISSUES = {"Myeloid", "Lymphoid"}


def _lookup_oncotree_codes(
    codes: list[str], entries: list[dict], entries_by_code: dict[str, dict]
) -> list[dict]:
    """Exact lookup of OncoTree codes, in input order, with deprecated codes mapped."""
    if len(codes) > _ONCOTREE_CODE_LOOKUP_LIMIT:
        return [{"error": f"at most {_ONCOTREE_CODE_LOOKUP_LIMIT} codes per call"}]

    by_upper = {code.upper(): entry for code, entry in entries_by_code.items()}
    replaced_by: dict[str, list[str]] = {}
    for entry in entries:
        for old in entry.get("revocations", []) + entry.get("precursors", []):
            replaced_by.setdefault(old.upper(), []).append(entry["code"])

    results: list[dict] = []
    seen: set[str] = set()
    for raw in codes:
        code = str(raw).strip()
        key = code.upper()
        if not code or key in seen:
            continue
        seen.add(key)
        entry = by_upper.get(key)
        if entry is None:
            if key in replaced_by:
                results.append({"code": code, "found": False, "replacedBy": replaced_by[key]})
            else:
                results.append({"code": code, "found": False})
            continue
        tissue = entry.get("tissue", "")
        result = {
            "code": entry["code"],
            "found": True,
            "name": entry.get("name", ""),
            "mainType": entry.get("mainType", ""),
            "tissue": tissue,
            "hematologic": tissue in _HEMATOLOGIC_TISSUES,
        }
        path = _build_hierarchy_path(entry["code"], entries_by_code)
        if path:
            result["hierarchy"] = path
        results.append(result)
    return results


@mcp.tool()
@run_off_event_loop
def search_oncotree(search_term: str = "", codes: list[str] | None = None) -> list[dict]:
    """Search OncoTree cancer types by code, name, or tissue, or look up a list of codes.

    Use this BEFORE querying cancer type data to resolve abbreviations and
    find the correct OncoTree codes used in the type_of_cancer table.

    Handles deprecated codes (e.g. "ALL" → BLL + TLL via revocations).
    Returns up to 25 results ranked by relevance.

    To label query results that are keyed by ONCOTREE_CODE, pass all the codes
    at once in `codes` (up to 500). Each code comes back with its full name,
    mainType, tissue and `hematologic` (true when tissue is Myeloid or
    Lymphoid). Never expand OncoTree codes from memory: similar-looking codes
    mean unrelated diseases (PCM is Plasma Cell Myeloma, PHC is
    Pheochromocytoma, PAST is Pilocytic Astrocytoma). Split hematologic vs
    solid tumors by `hematologic`, not by the name.

    Args:
        search_term: Cancer type code, name, or abbreviation to search for
        codes: Exact OncoTree codes to look up in one call (e.g. ["PCM", "LUAD"])
    """
    entries = _load_oncotree_data()
    if not entries:
        return [{"error": "OncoTree data not available"}]

    entries_by_code = {e["code"]: e for e in entries if "code" in e}

    if codes:
        return _lookup_oncotree_codes(codes, entries, entries_by_code)

    term_lower = search_term.strip().lower()
    if not term_lower:
        return [{"error": "search_term or codes is required"}]
    term_tokens = re.findall(r"[a-z0-9]+", term_lower)

    scored: list[tuple[int, dict]] = []
    for entry in entries:
        code = entry.get("code", "")
        code_lower = code.lower()
        name = entry.get("name", "")
        name_lower = name.lower()
        main_type = entry.get("mainType", "")
        main_type_lower = main_type.lower()
        tissue = entry.get("tissue", "")
        tissue_lower = tissue.lower()
        combined_text = f"{code_lower} {name_lower} {main_type_lower} {tissue_lower}"
        revocations = [r.lower() for r in entry.get("revocations", [])]
        precursors = [p.lower() for p in entry.get("precursors", [])]

        score = 0

        # Exact code match (highest priority)
        if term_lower == code_lower:
            score = 100
        # Revoked/deprecated code match
        elif term_lower in revocations or term_lower in precursors:
            score = 90
        # Exact name match
        elif term_lower == name_lower:
            score = 80
        # Code starts with search term
        elif code_lower.startswith(term_lower):
            score = 70
        # Exact mainType match
        elif term_lower == main_type_lower:
            score = 65
        # Name starts with search term
        elif name_lower.startswith(term_lower):
            score = 60
        # Partial name/mainType match
        elif term_lower in name_lower:
            score = 50
        elif term_lower in main_type_lower:
            score = 45
        # Tissue match
        elif term_lower in tissue_lower:
            score = 40
        # Multi-word clinical phrasing often combines histology and site, e.g.
        # "salivary adenoid cystic carcinoma" spans name + mainType.
        elif term_tokens and all(token in combined_text for token in term_tokens):
            score = 55

        if score > 0:
            result = {
                "code": code,
                "name": name,
                "score": score,
            }
            if main_type:
                result["mainType"] = main_type
            if tissue:
                result["tissue"] = tissue

            # Build hierarchy path
            path = _build_hierarchy_path(code, entries_by_code)
            if path:
                result["hierarchy"] = path

            # Show what deprecated codes this replaces
            replaced = entry.get("revocations", []) + entry.get("precursors", [])
            if replaced:
                result["replacedCodes"] = replaced

            scored.append((score, result))

    # Sort by score desc, then by code for stability
    scored.sort(key=lambda x: (-x[0], x[1]["code"]))
    return [item for _, item in scored[:25]]


# Registers the purpose-built frequency tools (get_alteration_frequency, ...) on `mcp`.
# Imported last because domain_tools uses the helpers defined above.
from cbioportal_mcp import domain_tools  # noqa: E402,F401

if __name__ == "__main__":
    main()
