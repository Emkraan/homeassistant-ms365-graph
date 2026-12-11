"""Microsoft 365 (Graph, app-only) integration for Home Assistant."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_MAILBOXES,
    CONF_TENANT_ID,
    CONF_TODO_USERS,
)
from .coordinator import Ms365Coordinator
from .graph import GraphClient, read_secret

PLATFORMS = [Platform.CALENDAR, Platform.TODO]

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
    )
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
