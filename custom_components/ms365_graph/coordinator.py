"""Data coordinator: polls calendars and To Do lists through Graph."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, FOLLOWUP_DELAYS, LOOKAHEAD_DAYS, SCAN_INTERVAL
from .delegated import DelegatedGraph
from .filters import is_excluded
from .graph import (
    GraphAuthError,
    GraphClient,
    GraphError,
    GraphForbiddenError,
    GraphNotFoundError,
)

_LOGGER = logging.getLogger(__name__)

_EVENT_SELECT = (
    "id,subject,start,end,isAllDay,location,bodyPreview,isCancelled,organizer,isOrganizer"
)


def parse_graph_time(value: dict[str, str], all_day: bool):
    """Return a date (all-day) or tz-aware datetime from a Graph dateTimeTimeZone (UTC)."""
    dt = datetime.fromisoformat(value["dateTime"].split(".")[0]).replace(tzinfo=UTC)
    return dt.date() if all_day else dt


class Ms365Coordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches everything the platforms need in one refresh."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: GraphClient,
        mailboxes: list[str],
        todo_users: list[str],
        excluded_lists: list[str] | None = None,
    ) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=SCAN_INTERVAL
        )
        self.client = client
        self.mailboxes = mailboxes
        self.todo_users = todo_users
        self.excluded_lists = excluded_lists or []
        self.write: DelegatedGraph | None = None
        self.write_user: str | None = None

    def schedule_followup_refreshes(self) -> None:
        """Refresh again shortly after a write: Graph app-only reads lag delegated writes."""

        async def _refresh(_now) -> None:
            await self.async_request_refresh()

        for delay in FOLLOWUP_DELAYS:
            cancel = async_call_later(self.hass, delay, _refresh)
            if self.config_entry:
                self.config_entry.async_on_unload(cancel)

    def _issue(self, key: str, target: str, active: bool) -> None:
        issue_id = f"{key}_{target}"
        if active:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=key,
                translation_placeholders={"target": target},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    async def fetch_events(self, mailbox: str, cal_id: str, start: datetime, end: datetime):
        """Events of one calendar in a window, as raw Graph dicts (recurrences expanded)."""
        return await self.client.get_all(
            f"/users/{mailbox}/calendars/{cal_id}/calendarView",
            {
                "startDateTime": start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "endDateTime": end.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "$select": _EVENT_SELECT,
                "$orderby": "start/dateTime",
                "$top": "100",
            },
        )

    async def _async_update_data(self) -> dict[str, Any]:
        calendars: dict[str, dict] = {}
        todo: dict[str, dict] = {}
        excluded: set[str] = set()
        now = datetime.now(UTC)
        failures = 0
        targets = len(self.mailboxes) + len(self.todo_users)
        try:
            for mailbox in self.mailboxes:
                try:
                    cals = await self.client.get_all(f"/users/{mailbox}/calendars")
                    for cal in cals:
                        events = await self.fetch_events(
                            mailbox, cal["id"], now, now + timedelta(days=LOOKAHEAD_DAYS)
                        )
                        calendars[f"{mailbox}|{cal['id']}"] = {
                            "mailbox": mailbox,
                            "id": cal["id"],
                            "name": cal.get("name", "Calendar"),
                            "events": [e for e in events if not e.get("isCancelled")],
                        }
                    self._issue("mailbox_forbidden", mailbox, False)
                except GraphForbiddenError:
                    failures += 1
                    self._issue("mailbox_forbidden", mailbox, True)
                except (GraphNotFoundError, GraphError) as err:
                    failures += 1
                    _LOGGER.warning("Calendar refresh failed for %s: %s", mailbox, err)
            for user in self.todo_users:
                try:
                    lists = await self.client.get_all(f"/users/{user}/todo/lists")
                    for lst in lists:
                        if is_excluded(user, lst.get("displayName", "Tasks"), self.excluded_lists):
                            excluded.add(f"{user}|{lst['id']}")
                            continue
                        tasks = await self.client.get_all(
                            f"/users/{user}/todo/lists/{lst['id']}/tasks",
                            {"$filter": "status ne 'completed'", "$top": "100"},
                        )
                        todo[f"{user}|{lst['id']}"] = {
                            "user": user,
                            "id": lst["id"],
                            "name": lst.get("displayName", "Tasks"),
                            "tasks": tasks,
                        }
                    self._issue("todo_forbidden", user, False)
                except GraphForbiddenError:
                    failures += 1
                    self._issue("todo_forbidden", user, True)
                except GraphError as err:
                    failures += 1
                    _LOGGER.warning("To Do refresh failed for %s: %s", user, err)
        except GraphAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        if targets and failures == targets:
            raise UpdateFailed("Every Graph request failed")
        return {"calendars": calendars, "todo": todo, "excluded": excluded}
