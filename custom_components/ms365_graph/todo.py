"""To Do platform: read-only task lists per configured user."""

from __future__ import annotations

from datetime import UTC, datetime

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import Ms365ConfigEntry
from .coordinator import Ms365Coordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: Ms365ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create a todo entity per list."""
    coordinator = entry.runtime_data
    async_add_entities(Ms365Todo(coordinator, key) for key in coordinator.data["todo"])


class Ms365Todo(CoordinatorEntity[Ms365Coordinator], TodoListEntity):
    """A Microsoft To Do list (read-only: Graph app-only grants Tasks.Read.All)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: Ms365Coordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        info = coordinator.data["todo"][key]
        self._attr_unique_id = f"ms365_graph_todo_{key}"
        self._attr_name = f"{info['user'].split('@')[0]} {info['name']}"

    @property
    def todo_items(self) -> list[TodoItem] | None:
        """Open tasks of the list."""
        info = self.coordinator.data["todo"].get(self._key)
        if not info:
            return None
        items = []
        for t in info["tasks"]:
            due = None
            if due_raw := t.get("dueDateTime"):
                due = datetime.fromisoformat(due_raw["dateTime"].split(".")[0]).replace(tzinfo=UTC)
            items.append(
                TodoItem(
                    uid=t["id"],
                    summary=t.get("title") or "(no title)",
                    status=TodoItemStatus.NEEDS_ACTION,
                    due=due.date() if due else None,
                    description=(t.get("body") or {}).get("content") or None,
                )
            )
        return items
