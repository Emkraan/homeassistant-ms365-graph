"""Delegated (signed-in user) Graph client used only for To Do writes.

Graph does not allow app-only writes to To Do, so writes use a refresh token that the user
granted through the device code flow. Reads never depend on it. A refresh failure is classified:
only invalid_grant / interaction_required mean the sign-in is gone (``GraphReauthError``);
network errors and Conditional Access blocks are transient and never discard the token.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import aiohttp

from .const import GRAPH_URL, LOGIN_URL, MAX_RETRIES, TRANSIENT_AADSTS, WRITE_SCOPE
from .graph import GraphError, GraphForbiddenError, GraphNotFoundError

_LOGGER = logging.getLogger(__name__)

REAUTH_ERRORS = {"invalid_grant", "interaction_required"}


class GraphReauthError(GraphError):
    """The delegated sign-in is gone and the user must sign in again."""


class GraphTransientError(GraphError):
    """Could not refresh right now (network, throttling, Conditional Access); retry later."""


@dataclass
class WriteHealth:
    """What the write credential has been doing, exposed through a sensor."""

    state: str = "unknown"  # unknown | ok | transient | reauth
    last_success: datetime | None = None
    failing_since: datetime | None = None
    last_error: str | None = None

    def ok(self) -> None:
        self.state = "ok"
        self.last_success = datetime.now(UTC)
        self.failing_since = None
        self.last_error = None

    def fail(self, state: str, error: str) -> None:
        if self.failing_since is None:
            self.failing_since = datetime.now(UTC)
        self.state = state
        self.last_error = error[:200]

    @property
    def hours_failing(self) -> float:
        if self.failing_since is None:
            return 0.0
        return round((datetime.now(UTC) - self.failing_since).total_seconds() / 3600, 2)


def classify_token_error(status: int, body: dict[str, Any]) -> GraphError:
    """Map a token endpoint failure to reauth (token dead) or transient (retry later)."""
    err = str(body.get("error", ""))
    codes = {int(c) for c in body.get("error_codes", []) if str(c).isdigit()}
    desc = str(body.get("error_description", ""))[:160]
    if codes & TRANSIENT_AADSTS:
        return GraphTransientError(f"blocked by Conditional Access: {desc}")
    if err in REAUTH_ERRORS:
        return GraphReauthError(f"{err}: {desc}")
    return GraphTransientError(f"token endpoint {status} {err}: {desc}")


class DelegatedGraph:
    """Refresh-token client; rotated refresh tokens are handed to ``save`` immediately."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        tenant_id: str,
        client_id: str,
        refresh_token: str,
        save: Callable[[str], Awaitable[None]],
    ) -> None:
        self._session = session
        self._tenant = tenant_id
        self._client_id = client_id
        self._refresh = refresh_token
        self._save = save
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()
        self.health = WriteHealth()

    async def refresh(self, force: bool = False) -> str:
        """Return a valid access token, refreshing (and recording health) when needed."""
        async with self._lock:
            if not force and self._token and time.monotonic() < self._expires_at - 120:
                return self._token
            try:
                async with self._session.post(
                    LOGIN_URL.format(tenant=self._tenant),
                    data={
                        "grant_type": "refresh_token",
                        "client_id": self._client_id,
                        "refresh_token": self._refresh,
                        "scope": WRITE_SCOPE,
                    },
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    body = await resp.json(content_type=None)
                    if resp.status >= 400:
                        raise classify_token_error(resp.status, body)
            except (aiohttp.ClientError, TimeoutError) as err:
                exc = GraphTransientError(f"token request failed: {err}")
                self.health.fail("transient", str(exc))
                raise exc from err
            except GraphReauthError as err:
                self.health.fail("reauth", str(err))
                raise
            except GraphTransientError as err:
                self.health.fail("transient", str(err))
                raise
            self._token = body["access_token"]
            self._expires_at = time.monotonic() + int(body.get("expires_in", 3600))
            new = body.get("refresh_token")
            if new and new != self._refresh:
                self._refresh = new
                await self._save(new)
            self.health.ok()
            return self._token

    async def request(
        self, method: str, path: str, json: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """One delegated Graph call with throttling retries; errors surface to the caller."""
        url = f"{GRAPH_URL}{path}"
        refreshed = False
        for attempt in range(MAX_RETRIES):
            token = await self.refresh()
            try:
                async with self._session.request(
                    method,
                    url,
                    json=json,
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=aiohttp.ClientTimeout(total=60),
                ) as resp:
                    if resp.status == 401 and not refreshed:
                        refreshed = True
                        await self.refresh(force=True)
                        continue
                    if resp.status in (429, 503, 504):
                        wait = min(int(resp.headers.get("Retry-After", 2 ** (attempt + 1))), 60)
                        await asyncio.sleep(wait)
                        continue
                    if resp.status == 403:
                        raise GraphForbiddenError(f"403 for {path}")
                    if resp.status == 404:
                        raise GraphNotFoundError(f"404 for {path}")
                    if resp.status >= 400:
                        raise GraphError(f"HTTP {resp.status} for {path}")
                    if resp.status == 204:
                        return {}
                    return await resp.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError) as err:
                if attempt == MAX_RETRIES - 1:
                    raise GraphError(f"request failed: {err}") from err
                await asyncio.sleep(2 ** (attempt + 1))
        raise GraphError(f"gave up after {MAX_RETRIES} attempts for {path}")
