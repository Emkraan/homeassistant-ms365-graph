"""Microsoft 365 (Graph, app-only) integration for Home Assistant."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_EXCLUDED_LISTS,
    CONF_MAILBOXES,
    CONF_TENANT_ID,
    CONF_TODO_USERS,
    CONF_WRITE_CLIENT_ID,
    CONF_WRITE_USER,
    DOMAIN,
    WRITE_REFRESH_INTERVAL,
)
from .coordinator import Ms365Coordinator
from .delegated import DelegatedGraph, GraphReauthError
from .graph import GraphClient, GraphError, read_secret

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.CALENDAR, Platform.SENSOR, Platform.TODO]
STORE_VERSION = 1


def token_store(hass: HomeAssistant, entry_id: str) -> Store:
    """Where the rotating delegated refresh token lives (not the entry: a refresh must not reload)."""
    return Store(hass, STORE_VERSION, f"{DOMAIN}.{entry_id}", private=True)


type Ms365ConfigEntry = ConfigEntry[Ms365Coordinator]


async def async_setup_entry(hass: HomeAssistant, entry: Ms365ConfigEntry) -> bool:
    """Set up from a config entry."""
    try:
        secret = await hass.async_add_executor_job(read_secret, entry.data[CONF_CLIENT_SECRET])
    except OSError as err:
        raise ConfigEntryNotReady(f"Cannot read the client secret file: {err}") from err
    client = GraphClient(
        async_get_clientsession(hass),
        entry.data[CONF_TENANT_ID],
        entry.data[CONF_CLIENT_ID],
        secret,
    )
    coordinator = Ms365Coordinator(
        hass,
        entry,
        client,
        entry.options.get(CONF_MAILBOXES, entry.data.get(CONF_MAILBOXES, [])),
        entry.options.get(CONF_TODO_USERS, entry.data.get(CONF_TODO_USERS, [])),
        entry.options.get(CONF_EXCLUDED_LISTS, []),
    )
    await _setup_write(hass, entry, coordinator)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _reload(hass: HomeAssistant, entry: Ms365ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: Ms365ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _setup_write(hass: HomeAssistant, entry: Ms365ConfigEntry, coordinator) -> None:
    """Attach the optional delegated write credential; reads never depend on it."""
    stored = await token_store(hass, entry.entry_id).async_load()
    client_id = entry.options.get(CONF_WRITE_CLIENT_ID)
    user = entry.options.get(CONF_WRITE_USER)
    if not (stored and stored.get("refresh_token") and client_id and user):
        return

    async def _save(token: str) -> None:
        await token_store(hass, entry.entry_id).async_save({"refresh_token": token})

    write = DelegatedGraph(
        async_get_clientsession(hass),
        entry.data[CONF_TENANT_ID],
        client_id,
        stored["refresh_token"],
        _save,
    )
    coordinator.write = write
    coordinator.write_user = user.lower()

    async def _keepalive(_now=None) -> None:
        """Refresh daily so the 90-day sliding window of the refresh token never lapses."""
        try:
            await write.refresh(force=True)
        except GraphReauthError as err:
            _raise_reauth_issue(hass, True, str(err))
        except GraphError as err:
            _LOGGER.warning("To Do write credential refresh failed (will retry): %s", err)
        else:
            _raise_reauth_issue(hass, False, "")
        coordinator.async_update_listeners()

    entry.async_on_unload(async_track_time_interval(hass, _keepalive, WRITE_REFRESH_INTERVAL))
    entry.async_create_background_task(hass, _keepalive(), f"{DOMAIN}_write_keepalive")


def _raise_reauth_issue(hass: HomeAssistant, active: bool, detail: str) -> None:
    from homeassistant.helpers import issue_registry as ir

    if active:
        ir.async_create_issue(
            hass,
            DOMAIN,
            "write_reauth",
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="write_reauth",
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, "write_reauth")


async def async_remove_entry(hass: HomeAssistant, entry: Ms365ConfigEntry) -> None:
    """Delete the stored refresh token with the entry."""
    await token_store(hass, entry.entry_id).async_remove()
