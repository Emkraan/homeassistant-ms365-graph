"""Calendar platform: one entity per calendar of each configured mailbox."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import Ms365ConfigEntry
from .coordinator import Ms365Coordinator, parse_graph_time
from .organizer import build_description


def to_event(raw: dict) -> CalendarEvent:
    """Convert a Graph event into a Home Assistant CalendarEvent."""
    all_day = bool(raw.get("isAllDay"))
    return CalendarEvent(
        start=parse_graph_time(raw["start"], all_day),
        end=parse_graph_time(raw["end"], all_day),
        summary=raw.get("subject") or "(no title)",
        description=build_description(raw),
        location=(raw.get("location") or {}).get("displayName") or None,
        uid=raw.get("id"),
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: Ms365ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create calendar entities for every calendar found."""
    coordinator = entry.runtime_data
    async_add_entities(Ms365Calendar(coordinator, key) for key in coordinator.data["calendars"])


class Ms365Calendar(CoordinatorEntity[Ms365Coordinator], CalendarEntity):
    """A Microsoft 365 calendar read through app-only Graph access."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: Ms365Coordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        info = coordinator.data["calendars"][key]
        self._attr_unique_id = f"{DOMAIN_PREFIX}_{key}"
        mailbox_label = info["mailbox"].split("@")[0]
        self._attr_name = f"{mailbox_label} {info['name']}"

    @property
    def event(self) -> CalendarEvent | None:
        """The current or next event inside the polled window."""
        info = self.coordinator.data["calendars"].get(self._key)
        if not info:
            return None
        events = [to_event(e) for e in info["events"]]
        now = datetime.now().astimezone()
        upcoming = [
            e for e in events if (e.end if isinstance(e.end, datetime) else _midnight(e.end)) > now
        ]
        upcoming.sort(
            key=lambda e: e.start if isinstance(e.start, datetime) else _midnight(e.start)
        )
        return upcoming[0] if upcoming else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return events in a range straight from Graph."""
        info = self.coordinator.data["calendars"][self._key]
        raw = await self.coordinator.fetch_events(info["mailbox"], info["id"], start_date, end_date)
        return [to_event(e) for e in raw if not e.get("isCancelled")]


def _midnight(day) -> datetime:
    return datetime.combine(day, datetime.min.time()).astimezone()


DOMAIN_PREFIX = "ms365_graph_cal"
