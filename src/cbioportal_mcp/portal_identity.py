"""Portal-token identity: the caller's cBioPortal username, confirmed by the portal.

The caller sends its own cBioPortal data access token (``dat.method=uuid``,
downloaded from the portal) in ``x-auth-token``. The username is what study
filtering sends as ``SQL_cbio_user``, so it must be the key the portal's
``authorities`` rows use.

The server calls ``GET <portal>/api/data-access-tokens`` with the token, at
``CBIOPORTAL_MCP_PORTAL_API_URL`` (default: ``CBIOPORTAL_MCP_PORTAL_URL``). The
portal authenticates the token and lists the caller's tokens, each carrying
the username it authenticated (``getName()``). A revoked or expired token is
refused.

A confirmed username is cached per token for ``CBIOPORTAL_MCP_PORTAL_CACHE_SECONDS``
(default 60). Any failure (network, non-200, missing username) gives no
identity, so the request is refused. Tokens never appear in URLs or logs.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

TOKEN_HEADER = "x-auth-token"
URL_ENV = "CBIOPORTAL_MCP_PORTAL_URL"
API_URL_ENV = "CBIOPORTAL_MCP_PORTAL_API_URL"
CACHE_SECONDS_ENV = "CBIOPORTAL_MCP_PORTAL_CACHE_SECONDS"
TIMEOUT_SECONDS = 10.0
DEFAULT_PORTAL_URL = "https://www.cbioportal.org"


def portal_url() -> str:
    """The portal users open, for links: ``CBIOPORTAL_MCP_PORTAL_URL``, else public cBioPortal."""
    return os.getenv(URL_ENV, "").strip().rstrip("/") or DEFAULT_PORTAL_URL


@dataclass(frozen=True)
class PortalConfig:
    base_url: str
    cache_seconds: float = 60.0

    @classmethod
    def from_env(cls) -> PortalConfig | None:
        """None when the portal route is not configured; ValueError when misconfigured."""
        url = os.getenv(URL_ENV, "").strip().rstrip("/")
        api_url = os.getenv(API_URL_ENV, "").strip().rstrip("/")
        if not url:
            if api_url:
                raise ValueError(f"{API_URL_ENV} also needs {URL_ENV}")
            return None
        for name, value in ((URL_ENV, url), (API_URL_ENV, api_url)):
            if value and not value.startswith(("https://", "http://")):
                raise ValueError(f"{name} must be the portal's http(s) base URL")
        try:
            cache_seconds = float(os.getenv(CACHE_SECONDS_ENV, "60"))
        except ValueError as e:
            raise ValueError(f"{CACHE_SECONDS_ENV} must be a number") from e
        if not 0 <= cache_seconds <= 3600:
            raise ValueError(f"{CACHE_SECONDS_ENV} must be in 0..3600")
        return cls(base_url=api_url or url, cache_seconds=cache_seconds)


def _nonblank(value) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


class PortalVerifier:
    def __init__(self, config: PortalConfig, client_factory=None, clock=time.monotonic):
        self.config = config
        self._client_factory = client_factory or (
            lambda: httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False)
        )
        self._clock = clock
        self._cache: dict[str, tuple[str, float]] = {}

    @classmethod
    def from_env(cls) -> PortalVerifier | None:
        config = PortalConfig.from_env()
        return cls(config) if config else None

    async def username(self, token: str) -> str | None:
        if not _nonblank(token):
            return None
        key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = self._clock()
        hit = self._cache.get(key)
        if hit and hit[1] > now:
            return hit[0]
        try:
            async with self._client_factory() as client:
                user = await self._portal_username(client, token)
        except Exception as e:
            # Never log the exception text: it may echo request data.
            logger.warning("portal token check failed: %s", type(e).__name__)
            user = None
        if user:
            if self.config.cache_seconds > 0:
                self._cache = {k: v for k, v in self._cache.items() if v[1] > now}
                self._cache[key] = (user, now + self.config.cache_seconds)
        else:
            self._cache.pop(key, None)
        return user

    async def _portal_username(self, client, token: str) -> str | None:
        response = await client.get(
            f"{self.config.base_url}/api/data-access-tokens",
            headers={"Authorization": f"Bearer {token}"},
        )
        if response.status_code != 200:
            logger.info("portal refused the data access token (HTTP %s)", response.status_code)
            return None
        tokens = response.json()
        names = (
            {entry.get("username") for entry in tokens if isinstance(entry, dict)}
            if isinstance(tokens, list)
            else set()
        )
        return _nonblank(names.pop()) if len(names) == 1 else None
