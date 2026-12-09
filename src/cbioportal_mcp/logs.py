"""Process-wide logging setup.

HTTP servers that are not attached to a terminal (containers) write one JSON
object per line to stdout, so a log collector reads each record's level from
its ``level`` field and keeps tracebacks inside the record. Everything else
keeps the human-readable text format on stderr; under the stdio transport,
stdout carries the MCP protocol and must never receive log lines.

``CBIOPORTAL_MCP_LOG_FORMAT`` (``json`` or ``text``) overrides the choice.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone

TEXT_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
LOG_FORMAT_ENV = "CBIOPORTAL_MCP_LOG_FORMAT"

# Per-request chatter from the MCP SDK ("Processing request of type ...",
# "Terminating session: None").
QUIET_LOGGERS = ("mcp.server.lowlevel.server", "mcp.server.streamable_http", "mcp.server.sse")
# httpx logs full request URLs at INFO, and the OAuth token checks put the
# caller's access token in the query string.
SECRET_URL_LOGGERS = ("httpx", "httpcore")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": {"name": record.name},
            "message": record.getMessage(),
        }
        stack = record.exc_text
        if record.exc_info and record.exc_info[0] is not None:
            stack = self.formatException(record.exc_info)
            entry["error"] = {
                "kind": record.exc_info[0].__name__,
                "message": str(record.exc_info[1]),
            }
        if stack:
            entry.setdefault("error", {})["stack"] = stack
        if record.stack_info:
            entry["stack_info"] = record.stack_info
        return json.dumps(entry, ensure_ascii=False, default=str)


class ClientDisconnectFilter(logging.Filter):
    """Log a client that hangs up mid-response as a one-line warning.

    The streamable HTTP message router logs ``anyio.ClosedResourceError`` with a
    full traceback at ERROR when the client closes the stream before the reply is
    written; nothing on the server failed.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        if exc is not None and type(exc).__name__ == "ClosedResourceError":
            record.levelno, record.levelname = logging.WARNING, "WARNING"
            record.msg = (
                f"{record.getMessage()}: client closed the stream before the reply was sent"
            )
            record.args = ()
            record.exc_info = None
            record.exc_text = None
        return True


def use_json(transport: str | None) -> bool:
    chosen = os.getenv(LOG_FORMAT_ENV, "").strip().lower()
    if chosen in ("json", "text"):
        return chosen == "json"
    return transport not in (None, "stdio") and not sys.stdout.isatty()


_CONFIGURED = False


def _console_streams():
    return (sys.stderr, sys.stdout, sys.__stderr__, sys.__stdout__)


def configure(transport: str | None = None) -> None:
    """Install the root handler once; later calls only re-apply logger levels."""
    global _CONFIGURED
    if not _CONFIGURED:
        if use_json(transport):
            handler = logging.StreamHandler(sys.stdout)
            handler.setFormatter(JsonFormatter())
            # FastMCP logs through its own rich handler on stderr and stops
            # propagation; send its records to the JSON handler instead.
            fastmcp_logger = logging.getLogger("fastmcp")
            for existing in list(fastmcp_logger.handlers):
                fastmcp_logger.removeHandler(existing)
            fastmcp_logger.propagate = True
        else:
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(logging.Formatter(TEXT_FORMAT))
        root = logging.getLogger()
        # mcp_clickhouse calls basicConfig at import, which installs a plain
        # stderr handler; replace it so every record is written once. Other
        # handlers (test capture, tracing integrations) stay.
        for existing in list(root.handlers):
            if type(existing) is logging.StreamHandler and existing.stream in _console_streams():
                root.removeHandler(existing)
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        logging.getLogger("mcp.server.streamable_http").addFilter(ClientDisconnectFilter())
        _CONFIGURED = True
    for name in QUIET_LOGGERS + SECRET_URL_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
