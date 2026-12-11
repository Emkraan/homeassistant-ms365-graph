"""UI config flow for the Microsoft 365 (Graph, app-only) integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig

from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_MAILBOXES,
    CONF_TENANT_ID,
    CONF_TODO_USERS,
    DOMAIN,
)
from .graph import (
    GraphAuthError,
    GraphClient,
    GraphError,
    GraphForbiddenError,
    GraphNotFoundError,
    read_secret,
)

_LIST = TextSelector(TextSelectorConfig(multiple=True))


def _clean(values: list[str] | None) -> list[str]:
    return sorted({v.strip().lower() for v in (values or []) if v and v.strip()})


async def _validate(hass, data: Mapping[str, Any]) -> dict[str, str]:
    """Return an errors dict (empty when the credential and scopes work)."""
    try:
        secret = await hass.async_add_executor_job(read_secret, data[CONF_CLIENT_SECRET])
    except OSError:
        return {"base": "secret_file"}
    client = GraphClient(
        async_get_clientsession(hass),
        data[CONF_TENANT_ID],
        data[CONF_CLIENT_ID],
        secret,
    )
    try:
        for mailbox in data.get(CONF_MAILBOXES, []):
            await client.get(f"/users/{mailbox}/calendars", {"$top": "1"})
        for user in data.get(CONF_TODO_USERS, []):
            await client.get(f"/users/{user}/todo/lists", {"$top": "1"})
        if not data.get(CONF_MAILBOXES) and not data.get(CONF_TODO_USERS):
            await client._ensure_token()  # noqa: SLF001
    except GraphAuthError:
        return {"base": "invalid_auth"}
    except GraphForbiddenError:
        return {"base": "forbidden"}
    except GraphNotFoundError:
        return {"base": "not_found"}
    except GraphError:
        return {"base": "cannot_connect"}
    return {}


class Ms365ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {
                CONF_TENANT_ID: user_input[CONF_TENANT_ID].strip(),
                CONF_CLIENT_ID: user_input[CONF_CLIENT_ID].strip(),
                CONF_CLIENT_SECRET: user_input[CONF_CLIENT_SECRET].strip(),
                CONF_MAILBOXES: _clean(user_input.get(CONF_MAILBOXES)),
                CONF_TODO_USERS: _clean(user_input.get(CONF_TODO_USERS)),
            }
            await self.async_set_unique_id(f"{data[CONF_TENANT_ID]}_{data[CONF_CLIENT_ID]}")
            self._abort_if_unique_id_configured()
            errors = await _validate(self.hass, data)
            if not errors:
                return self.async_create_entry(title="Microsoft 365", data=data)
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TENANT_ID): str,
                    vol.Required(CONF_CLIENT_ID): str,
                    vol.Required(CONF_CLIENT_SECRET): TextSelector(
                        TextSelectorConfig(type="password")
                    ),
                    vol.Optional(CONF_MAILBOXES, default=[]): _LIST,
                    vol.Optional(CONF_TODO_USERS, default=[]): _LIST,
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, CONF_CLIENT_SECRET: user_input[CONF_CLIENT_SECRET].strip()}
            errors = await _validate(self.hass, data)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CLIENT_SECRET): TextSelector(
                        TextSelectorConfig(type="password")
                    )
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return Ms365OptionsFlow()


class Ms365OptionsFlow(OptionsFlow):
    """Edit the mailbox and To Do user lists."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        errors: dict[str, str] = {}
        if user_input is not None:
            opts = {
                CONF_MAILBOXES: _clean(user_input.get(CONF_MAILBOXES)),
                CONF_TODO_USERS: _clean(user_input.get(CONF_TODO_USERS)),
            }
            errors = await _validate(self.hass, {**entry.data, **opts})
            if not errors:
                return self.async_create_entry(data=opts)
        cur_m = entry.options.get(CONF_MAILBOXES, entry.data.get(CONF_MAILBOXES, []))
        cur_t = entry.options.get(CONF_TODO_USERS, entry.data.get(CONF_TODO_USERS, []))
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_MAILBOXES, default=cur_m): _LIST,
                    vol.Optional(CONF_TODO_USERS, default=cur_t): _LIST,
                }
            ),
            errors=errors,
        )
