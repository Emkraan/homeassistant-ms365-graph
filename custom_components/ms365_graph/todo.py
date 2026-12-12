"""To Do platform: task lists per configured user; writable for the signed-in write user."""

from __future__ import annotations

from datetime import UTC, date, datetime

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import Ms365ConfigEntry
from .const import DOMAIN
from .coordinator import Ms365Coordinator
from .delegated import GraphReauthError
from .graph import GraphError

_WRITE_FEATURES = (
    TodoListEntityFeature.CREATE_TODO_ITEM
    | TodoListEntityFeature.UPDATE_TODO_ITEM
    | TodoListEntityFeature.DELETE_TODO_ITEM
    | TodoListEntityFeature.SET_DUE_DATE_ON_ITEM
    | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
)


async def async_setup_entry(
    hass: HomeAssistant, entry: Ms365ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create a todo entity per list."""
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    for key in coordinator.data.get("excluded", ()):
        entity_id = registry.async_get_entity_id("todo", DOMAIN, f"ms365_graph_todo_{key}")
        if entity_id:
            registry.async_remove(entity_id)
    async_add_entities(Ms365Todo(coordinator, key) for key in coordinator.data["todo"])


def _graph_due(value: date) -> dict[str, str]:
    return {"dateTime": f"{value.isoformat()}T00:00:00.0000000", "timeZone": "UTC"}


class Ms365Todo(CoordinatorEntity[Ms365Coordinator], TodoListEntity):
    """A Microsoft To Do list. Reads are app-only; writes need the delegated sign-in of its owner."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: Ms365Coordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        info = coordinator.data["todo"][key]
        self._user: str = info["user"].lower()
        self._list_id: str = info["id"]
        self._attr_unique_id = f"ms365_graph_todo_{key}"
        self._attr_name = f"{info['user'].split('@')[0]} {info['name']}"

    @property
    def supported_features(self) -> TodoListEntityFeature:
        """Writable only for the user who signed in for writes, and only while a sign-in exists."""
        write = self.coordinator.write
        if write is not None and self._user == self.coordinator.write_user:
            return _WRITE_FEATURES
        return TodoListEntityFeature(0)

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

    def _tasks_path(self) -> str:
        return f"/me/todo/lists/{self._list_id}/tasks"

    async def _write(self, method: str, path: str, body: dict | None = None) -> None:
        write = self.coordinator.write
        if write is None:
            raise HomeAssistantError("No To Do write sign-in is configured for this entry")
        try:
            await write.request(method, path, body)
        except GraphReauthError as err:
            self.coordinator.async_update_listeners()
            raise HomeAssistantError(
                "The To Do write sign-in expired; sign in again from the integration options"
            ) from err
        except GraphError as err:
            self.coordinator.async_update_listeners()
            raise HomeAssistantError(f"Microsoft To Do write failed: {err}") from err
        self.coordinator.async_update_listeners()
        self.coordinator.schedule_followup_refreshes()

    @staticmethod
    def _body(item: TodoItem) -> dict:
        body: dict = {"title": item.summary}
        if item.status is not None:
            body["status"] = (
                "completed" if item.status == TodoItemStatus.COMPLETED else "notStarted"
            )
        if item.due is not None:
            body["dueDateTime"] = _graph_due(item.due)
        if item.description is not None:
            body["body"] = {"content": item.description, "contentType": "text"}
        return body

    async def async_create_todo_item(self, item: TodoItem) -> None:
        await self._write("POST", self._tasks_path(), self._body(item))
        await self.coordinator.async_request_refresh()

    async def async_update_todo_item(self, item: TodoItem) -> None:
        body = self._body(item)
        if item.due is None:
            body["dueDateTime"] = None
        if item.description is None:
            body["body"] = {"content": "", "contentType": "text"}
        await self._write("PATCH", f"{self._tasks_path()}/{item.uid}", body)
        await self.coordinator.async_request_refresh()

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        for uid in uids:
            await self._write("DELETE", f"{self._tasks_path()}/{uid}")
        await self.coordinator.async_request_refresh()
