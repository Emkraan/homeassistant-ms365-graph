"""UI config flow for the Microsoft 365 (Graph, app-only) integration."""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig

from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_EXCLUDED_LISTS,
    CONF_MAILBOXES,
    CONF_TENANT_ID,
    CONF_TODO_USERS,
    CONF_WRITE_CLIENT_ID,
    CONF_WRITE_USER,
    DEVICE_CODE_URL,
    DOMAIN,
    LOGIN_URL,
    WRITE_SCOPE,
)
from .filters import clean_exclusions
from .graph import (
    GraphAuthError,
    GraphClient,
    GraphError,
    GraphForbiddenError,
    GraphNotFoundError,
    read_secret,
)

_LIST = TextSelector(TextSelectorConfig(multiple=True))


def _token_user(access_token: str) -> str:
    """User principal name from the access token claims (no User.Read scope is requested)."""
    try:
        payload = access_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return ""
    for key in ("upn", "preferred_username", "unique_name", "email"):
        if value := claims.get(key):
            return str(value).lower()
    return ""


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
    """Edit the mailbox and To Do user lists, or sign in for To Do writes."""

    def __init__(self) -> None:
        self._device: dict[str, Any] | None = None
        self._write_client_id: str = ""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="init", menu_options=["lists", "write_app", "write_remove"]
        )

    async def async_step_lists(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        errors: dict[str, str] = {}
        if user_input is not None:
            opts = {
                **entry.options,
                CONF_MAILBOXES: _clean(user_input.get(CONF_MAILBOXES)),
                CONF_TODO_USERS: _clean(user_input.get(CONF_TODO_USERS)),
                CONF_EXCLUDED_LISTS: clean_exclusions(user_input.get(CONF_EXCLUDED_LISTS)),
            }
            errors = await _validate(self.hass, {**entry.data, **opts})
            if not errors:
                return self.async_create_entry(data=opts)
        cur_m = entry.options.get(CONF_MAILBOXES, entry.data.get(CONF_MAILBOXES, []))
        cur_t = entry.options.get(CONF_TODO_USERS, entry.data.get(CONF_TODO_USERS, []))
        cur_x = entry.options.get(CONF_EXCLUDED_LISTS, [])
        return self.async_show_form(
            step_id="lists",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_MAILBOXES, default=cur_m): _LIST,
                    vol.Optional(CONF_TODO_USERS, default=cur_t): _LIST,
                    vol.Optional(CONF_EXCLUDED_LISTS, default=cur_x): _LIST,
                }
            ),
            errors=errors,
        )

    async def async_step_write_app(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which public client app to sign in with, then start the device code flow."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._write_client_id = user_input[CONF_WRITE_CLIENT_ID].strip()
            try:
                async with async_get_clientsession(self.hass).post(
                    DEVICE_CODE_URL.format(tenant=self.config_entry.data[CONF_TENANT_ID]),
                    data={"client_id": self._write_client_id, "scope": WRITE_SCOPE},
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    body = await resp.json(content_type=None)
                    if resp.status >= 400 or "device_code" not in body:
                        errors["base"] = "invalid_client"
                    else:
                        self._device = body
                        return await self.async_step_write_signin()
            except (aiohttp.ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="write_app",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_WRITE_CLIENT_ID,
                        default=self.config_entry.options.get(CONF_WRITE_CLIENT_ID, ""),
                    ): str
                }
            ),
            errors=errors,
        )

    async def async_step_write_signin(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the code, then on submit poll once for the token."""
        assert self._device is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            session = async_get_clientsession(self.hass)
            try:
                async with session.post(
                    LOGIN_URL.format(tenant=self.config_entry.data[CONF_TENANT_ID]),
                    data={
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                        "client_id": self._write_client_id,
                        "device_code": self._device["device_code"],
                    },
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    body = await resp.json(content_type=None)
                    status = resp.status
            except (aiohttp.ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                if status < 400 and "refresh_token" in body:
                    return await self._finish_signin(body)
                err = body.get("error")
                if err == "authorization_pending":
                    errors["base"] = "not_signed_in"
                elif err in ("expired_token", "authorization_declined", "bad_verification_code"):
                    return self.async_abort(reason="signin_expired")
                else:
                    errors["base"] = "signin_failed"
        return self.async_show_form(
            step_id="write_signin",
            description_placeholders={
                "url": self._device["verification_uri"],
                "code": self._device["user_code"],
            },
            errors=errors,
        )

    async def _finish_signin(self, token: dict[str, Any]) -> ConfigFlowResult:
        from . import token_store

        upn = _token_user(token["access_token"])
        if not upn:
            return self.async_abort(reason="signin_failed")
        await token_store(self.hass, self.config_entry.entry_id).async_save(
            {"refresh_token": token["refresh_token"]}
        )
        return self.async_create_entry(
            data={
                **self.config_entry.options,
                CONF_WRITE_CLIENT_ID: self._write_client_id,
                CONF_WRITE_USER: upn,
            }
        )

    async def async_step_write_remove(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Forget the delegated sign-in; reads keep working."""
        from . import token_store

        if user_input is not None:
            await token_store(self.hass, self.config_entry.entry_id).async_remove()
            opts = {
                k: v
                for k, v in self.config_entry.options.items()
                if k not in (CONF_WRITE_CLIENT_ID, CONF_WRITE_USER)
            }
            return self.async_create_entry(data=opts)
        return self.async_show_form(step_id="write_remove")
