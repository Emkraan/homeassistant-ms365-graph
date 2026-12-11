"""Minimal Microsoft Graph client using app-only (client credentials) auth."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import aiohttp

from .const import GRAPH_URL, LOGIN_URL, MAX_RETRIES, SCOPE

_LOGGER = logging.getLogger(__name__)


def read_secret(value: str) -> str:
    """Return the client secret; a value of the form file:/path is read from that file."""
    value = value.strip()
    if value.startswith("file:"):
        with open(value[5:], encoding="utf-8") as handle:
            return handle.read().strip()
    return value


class GraphError(Exception):
    """Any Graph or token failure."""


class GraphAuthError(GraphError):
    """The credential is invalid or expired (token endpoint rejected it)."""


class GraphForbiddenError(GraphError):
    """Graph answered 403/ErrorAccessDenied for a resource."""


class GraphNotFoundError(GraphError):
    """Graph answered 404 for a resource."""


class GraphClient:
    """Client credentials flow plus throttling-aware GET with paging."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        tenant_id: str,
        client_id: str,
        client_secret: str,
    ) -> None:
        self._session = session
        self._tenant = tenant_id
        self._client_id = client_id
        self._secret = client_secret
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def _ensure_token(self, force: bool = False) -> str:
        async with self._lock:
            if not force and self._token and time.monotonic() < self._expires_at - 120:
                return self._token
            try:
                async with self._session.post(
                    LOGIN_URL.format(tenant=self._tenant),
                    data={
                        "grant_type": "client_credentials",
                        "client_id": self._client_id,
                        "client_secret": self._secret,
                        "scope": SCOPE,
                    },
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    body = await resp.json(content_type=None)
                    if resp.status in (400, 401):
                        raise GraphAuthError(
                            f"{body.get('error', resp.status)}: "
                            f"{str(body.get('error_description', ''))[:160]}"
                        )
                    if resp.status >= 400:
                        raise GraphError(f"token endpoint HTTP {resp.status}")
            except (aiohttp.ClientError, TimeoutError) as err:
                raise GraphError(f"token request failed: {err}") from err
            self._token = body["access_token"]
            self._expires_at = time.monotonic() + int(body.get("expires_in", 3600))
            return self._token

    async def get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        """GET one Graph resource, retrying on throttling and transient errors."""
        url = path if path.startswith("http") else f"{GRAPH_URL}{path}"
        refreshed = False
        for attempt in range(MAX_RETRIES):
            token = await self._ensure_token()
            try:
                async with self._session.get(
                    url,
                    params=params if url.startswith(GRAPH_URL) and "?" not in url else None,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Prefer": 'outlook.timezone="UTC"',
                    },
                    timeout=aiohttp.ClientTimeout(total=60),
                ) as resp:
                    if resp.status == 401 and not refreshed:
                        refreshed = True
                        await self._ensure_token(force=True)
                        continue
                    if resp.status in (429, 503, 504):
                        wait = min(int(resp.headers.get("Retry-After", 2 ** (attempt + 1))), 60)
                        _LOGGER.debug("Graph throttled (%s), waiting %ss", resp.status, wait)
                        await asyncio.sleep(wait)
                        continue
                    if resp.status == 403:
                        raise GraphForbiddenError(f"403 for {path}")
                    if resp.status == 404:
                        raise GraphNotFoundError(f"404 for {path}")
                    if resp.status >= 400:
                        raise GraphError(f"HTTP {resp.status} for {path}")
                    return await resp.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError) as err:
                if attempt == MAX_RETRIES - 1:
                    raise GraphError(f"request failed: {err}") from err
                await asyncio.sleep(2 ** (attempt + 1))
        raise GraphError(f"gave up after {MAX_RETRIES} attempts for {path}")

    async def get_all(self, path: str, params: dict[str, str] | None = None) -> list[dict]:
        """GET a collection following @odata.nextLink."""
        items: list[dict] = []
        data = await self.get(path, params)
        items.extend(data.get("value", []))
        while nxt := data.get("@odata.nextLink"):
            data = await self.get(nxt)
            items.extend(data.get("value", []))
        return items
