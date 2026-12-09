import io
import json
import logging

import anyio
import pytest

from cbioportal_mcp import logs


@pytest.fixture
def fresh(monkeypatch):
    """Run configure() against a clean root logger and restore it afterwards."""
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    router = logging.getLogger("mcp.server.streamable_http")
    saved_filters = list(router.filters)
    fastmcp_logger = logging.getLogger("fastmcp")
    saved_fastmcp = (list(fastmcp_logger.handlers), fastmcp_logger.propagate)
    monkeypatch.setattr(logs, "_CONFIGURED", False)
    monkeypatch.delenv(logs.LOG_FORMAT_ENV, raising=False)
    yield
    root.handlers[:] = saved_handlers
    root.setLevel(saved_level)
    router.filters[:] = saved_filters
    fastmcp_logger.handlers[:], fastmcp_logger.propagate = saved_fastmcp


def _capture(monkeypatch, transport, *, tty=False):
    out, err = io.StringIO(), io.StringIO()
    out.isatty = lambda: tty
    monkeypatch.setattr(logs.sys, "stdout", out)
    monkeypatch.setattr(logs.sys, "stderr", err)
    logs.configure(transport)
    return out, err


def test_http_without_a_terminal_writes_one_json_object_per_record(fresh, monkeypatch):
    out, err = _capture(monkeypatch, "http")
    log = logging.getLogger("cbioportal_mcp.test_logs")
    log.info("hello %s", "world")
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("some.library").exception("query\nfailed")

    lines = out.getvalue().splitlines()
    assert err.getvalue() == ""
    assert len(lines) == 2
    first, second = (json.loads(line) for line in lines)
    assert first["level"] == "INFO" and first["message"] == "hello world"
    assert first["logger"]["name"] == "cbioportal_mcp.test_logs"
    assert second["level"] == "ERROR" and second["message"] == "query\nfailed"
    assert second["error"]["kind"] == "ValueError"
    assert "Traceback" in second["error"]["stack"]


@pytest.mark.parametrize(("transport", "tty"), [("stdio", False), (None, False), ("http", True)])
def test_stdio_and_terminals_keep_text_on_stderr(fresh, monkeypatch, transport, tty):
    out, err = _capture(monkeypatch, transport, tty=tty)
    logging.getLogger("cbioportal_mcp.test_logs").warning("careful")
    assert out.getvalue() == ""
    assert " - cbioportal_mcp.test_logs - WARNING - careful" in err.getvalue()


@pytest.mark.parametrize(("value", "is_json"), [("json", True), ("text", False)])
def test_the_env_var_overrides_the_choice(fresh, monkeypatch, value, is_json):
    monkeypatch.setenv(logs.LOG_FORMAT_ENV, value)
    assert logs.use_json("stdio" if is_json else "http") is is_json


def test_configure_replaces_the_basicconfig_handler_and_keeps_others(fresh, monkeypatch):
    root = logging.getLogger()
    root.handlers[:] = []
    console = io.StringIO()
    monkeypatch.setattr(logs.sys, "stderr", console)
    root.addHandler(logging.StreamHandler(console))
    kept = logging.StreamHandler(io.StringIO())
    root.addHandler(kept)
    out = io.StringIO()
    out.isatty = lambda: False
    monkeypatch.setattr(logs.sys, "stdout", out)
    logs.configure("http")
    assert len(root.handlers) == 2
    assert kept in root.handlers
    assert isinstance(root.handlers[-1].formatter, logs.JsonFormatter)


def test_request_chatter_is_quiet(fresh, monkeypatch):
    out, _ = _capture(monkeypatch, "http")
    logging.getLogger("mcp.server.lowlevel.server").info("Processing request of type PingRequest")
    logging.getLogger("mcp.server.streamable_http").info("Terminating session: None")
    logging.getLogger("httpx").info("GET https://example.org/?token=secret")
    assert out.getvalue() == ""


def test_a_client_disconnect_is_a_one_line_warning(fresh, monkeypatch):
    out, _ = _capture(monkeypatch, "http")
    router = logging.getLogger("mcp.server.streamable_http")
    try:
        raise anyio.ClosedResourceError
    except anyio.ClosedResourceError:
        router.exception("Error in message router")
    try:
        raise RuntimeError("real")
    except RuntimeError:
        router.exception("Error in message router")

    disconnect, real = (json.loads(line) for line in out.getvalue().splitlines())
    assert disconnect["level"] == "WARNING"
    assert "client closed the stream" in disconnect["message"]
    assert "error" not in disconnect
    assert real["level"] == "ERROR" and real["error"]["kind"] == "RuntimeError"


def test_fastmcp_records_join_the_json_stream(fresh, monkeypatch):
    import fastmcp  # noqa: F401 - installs FastMCP's rich stderr handler

    out, err = _capture(monkeypatch, "http")
    logging.getLogger("fastmcp.server.auth.oauth_proxy").info("Issued new FastMCP tokens")
    (line,) = out.getvalue().splitlines()
    record = json.loads(line)
    assert record["logger"]["name"] == "fastmcp.server.auth.oauth_proxy"
    assert record["message"] == "Issued new FastMCP tokens"
    assert err.getvalue() == ""


def test_fastmcp_keeps_its_own_handler_in_text_mode(fresh, monkeypatch):
    import fastmcp  # noqa: F401

    before = list(logging.getLogger("fastmcp").handlers)
    _capture(monkeypatch, "stdio")
    assert logging.getLogger("fastmcp").handlers == before
