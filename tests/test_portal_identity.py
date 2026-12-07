"""Portal-token identity and the per-route SQL_cbio_user value (study_user)."""

import httpx
import pytest
from starlette.datastructures import Headers

from cbioportal_mcp import identity, rollout
from cbioportal_mcp.env import validate_startup
from cbioportal_mcp.identity import CombinedAuth, google_identity
from cbioportal_mcp.portal_identity import PortalConfig, PortalVerifier
from cbioportal_mcp.study_authz import request

PORTAL = "https://portal.example.org"
ENV_NAMES = [
    "CBIOPORTAL_MCP_PORTAL_URL",
    "CBIOPORTAL_MCP_PORTAL_API_URL",
    "CBIOPORTAL_MCP_PORTAL_CACHE_SECONDS",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CBIOPORTAL_MCP_BRIDGE_SECRET", "unit-test-bridge-secret")
    monkeypatch.setenv(rollout.AUTH_ENFORCEMENT_ENV, "enforce")
    monkeypatch.setenv(rollout.AUTH_TEST_USERS_ENV, "")


class Portal:
    """A fake portal behind httpx.MockTransport, answering like the uuid controller."""

    def __init__(self, *, valid=("good",), username="jdoe123", entries=None):
        self.valid, self.username = set(valid), username
        self.entries = entries
        self.requests: list[httpx.Request] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        bearer = req.headers.get("authorization", "")
        if bearer.removeprefix("Bearer ") not in self.valid:
            return httpx.Response(401)
        if req.url.path != "/api/data-access-tokens":
            return httpx.Response(404)
        if self.entries is not None:
            return httpx.Response(200, json=self.entries)
        return httpx.Response(
            200,
            json=[
                {"token": "t1", "username": self.username},
                {"token": "t2", "username": self.username},
            ],
        )

    def factory(self):
        return lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


def verifier(fake, clock=None, **overrides):
    config = PortalConfig(base_url=PORTAL, **overrides)
    kwargs = {"clock": clock} if clock else {}
    return PortalVerifier(config, client_factory=fake.factory(), **kwargs)


def test_config_absent_invalid_and_present(monkeypatch):
    assert PortalConfig.from_env() is None
    monkeypatch.setenv("CBIOPORTAL_MCP_PORTAL_URL", "portal.example.org")
    with pytest.raises(ValueError, match="http"):
        PortalConfig.from_env()
    monkeypatch.setenv("CBIOPORTAL_MCP_PORTAL_URL", PORTAL + "/")
    monkeypatch.setenv("CBIOPORTAL_MCP_PORTAL_CACHE_SECONDS", "soon")
    with pytest.raises(ValueError, match="number"):
        PortalConfig.from_env()
    monkeypatch.setenv("CBIOPORTAL_MCP_PORTAL_CACHE_SECONDS", "30")
    assert PortalConfig.from_env() == PortalConfig(base_url=PORTAL, cache_seconds=30.0)


def test_api_url_overrides_where_the_portal_is_called(monkeypatch):
    monkeypatch.setenv("CBIOPORTAL_MCP_PORTAL_API_URL", "http://cbioportal:8080/cbioportal")
    with pytest.raises(ValueError, match="CBIOPORTAL_MCP_PORTAL_URL"):
        PortalConfig.from_env()
    monkeypatch.setenv("CBIOPORTAL_MCP_PORTAL_URL", PORTAL)
    assert PortalConfig.from_env().base_url == "http://cbioportal:8080/cbioportal"
    monkeypatch.setenv("CBIOPORTAL_MCP_PORTAL_API_URL", "cbioportal:8080")
    with pytest.raises(ValueError, match="CBIOPORTAL_MCP_PORTAL_API_URL"):
        PortalConfig.from_env()


@pytest.mark.asyncio
async def test_username_comes_from_one_portal_call_and_token_stays_out_of_urls():
    fake = Portal()
    assert await verifier(fake).username("good") == "jdoe123"
    assert await verifier(fake).username("revoked") is None
    assert [r.url.path for r in fake.requests] == ["/api/data-access-tokens"] * 2
    assert all(r.url.host == "portal.example.org" for r in fake.requests)
    assert all("good" not in str(r.url) for r in fake.requests)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "entries",
    [
        [],
        [{"username": "a"}, {"username": "b"}],
        [{"token": None, "username": " "}],
        {"username": "jdoe123"},
    ],
)
async def test_no_identity_unless_the_portal_names_exactly_one_user(entries):
    assert await verifier(Portal(entries=entries)).username("good") is None


@pytest.mark.asyncio
async def test_network_errors_and_blank_tokens_give_no_identity():
    def boom(_):
        raise httpx.ConnectError("down")

    config = PortalConfig(base_url=PORTAL)
    down = PortalVerifier(
        config, client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(boom))
    )
    assert await down.username("good") is None
    assert await verifier(Portal()).username("  ") is None


@pytest.mark.asyncio
async def test_confirmed_usernames_are_cached_briefly_failures_are_not():
    now = [0.0]
    fake = Portal()
    v = verifier(fake, clock=lambda: now[0], cache_seconds=60)
    assert await v.username("good") == "jdoe123"
    assert await v.username("good") == "jdoe123"
    assert len(fake.requests) == 1
    now[0] = 61
    assert await v.username("good") == "jdoe123"
    assert len(fake.requests) == 2
    await v.username("revoked")
    await v.username("revoked")
    assert len(fake.requests) == 4


@pytest.mark.asyncio
async def test_portal_route_sets_study_user_and_wins_over_bridge():
    validate_startup()
    auth = CombinedAuth(None, portal=verifier(Portal()))
    decision = await auth.decide(Headers({"x-auth-token": "good"}))
    assert decision.allowed
    assert (decision.identity.route, decision.identity.study_user) == ("portal", "jdoe123")
    assert decision.identity.email == ""  # a userid is not an email
    refused = await auth.decide(Headers({"x-auth-token": "revoked"}))
    assert not refused.allowed and refused.identity is None


@pytest.mark.asyncio
async def test_portal_token_without_configured_route_is_refused():
    validate_startup()
    decision = await CombinedAuth(None, portal=None).decide(Headers({"x-auth-token": "good"}))
    assert not decision.allowed


@pytest.mark.parametrize("hd", [None, "corp.example"])
def test_google_never_sets_study_user(hd):
    from fastmcp.server.auth import AccessToken

    user = {"verified_email": True} | ({"hd": hd} if hd else {})
    token = AccessToken(
        token="t",
        client_id="c",
        scopes=[],
        claims={"sub": "g", "email": "alice@corp.example", "google_user_data": user},
    )
    found = google_identity(token)
    assert (found.email, found.study_user) == ("alice@corp.example", None)


@pytest.mark.asyncio
async def test_bridge_never_sets_study_user():
    validate_startup()
    headers = {
        "x-user-email": "alice@example.org",
        "x-user-id": "bridge-id",
        "x-user-email-verified": "true",
        "x-cbioportal-mcp-bridge-secret": "unit-test-bridge-secret",
    }
    decision = await CombinedAuth(None, portal=None).decide(Headers(headers))
    assert decision.allowed
    assert (decision.identity.email, decision.identity.study_user) == ("alice@example.org", None)


def test_study_user_is_public_only_without_a_trusted_identity():
    def with_identity(found):
        token = identity._CURRENT.set(identity.Decision(found, True, True))
        try:
            return request.study_user()
        finally:
            identity._CURRENT.reset(token)

    assert with_identity(identity.Identity("g", "a@x.org", "oauth")) == ""
    assert with_identity(identity.Identity("p", "", "portal", " JDoe123 ")) == "jdoe123"
    with pytest.raises(RuntimeError, match="verified user identity"):
        with_identity(None)


def test_portal_token_header_never_reaches_the_app():
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    seen = []

    async def endpoint(req):
        seen.append(dict(req.headers))
        return JSONResponse({})

    validate_startup()
    app = Starlette(routes=[Route("/mcp", endpoint, methods=["POST"])])
    CombinedAuth(None, portal=verifier(Portal())).mount(app, ["/mcp"])
    with TestClient(app) as client:
        assert client.post("/mcp", headers={"x-auth-token": "good"}).status_code == 200
        assert client.post("/mcp", headers={"x-auth-token": "revoked"}).status_code == 401
    assert "x-auth-token" not in seen[0]
