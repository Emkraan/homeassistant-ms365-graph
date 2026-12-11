"""Health of the optional delegated To Do write credential."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import Ms365ConfigEntry
from .coordinator import Ms365Coordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: Ms365ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Only offered when a write sign-in exists."""
    coordinator = entry.runtime_data
    if coordinator.write is not None:
        async_add_entities([WriteCredentialSensor(coordinator, entry.entry_id)])


class WriteCredentialSensor(CoordinatorEntity[Ms365Coordinator], SensorEntity):
    """ok, transient (retrying) or reauth (sign in again) for To Do writes."""

    _attr_has_entity_name = True
    _attr_translation_key = "write_credential"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["unknown", "ok", "transient", "reauth"]

    def __init__(self, coordinator: Ms365Coordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_write_credential"

    @property
    def native_value(self) -> str:
        return self.coordinator.write.health.state

    @property
    def extra_state_attributes(self) -> dict:
        h = self.coordinator.write.health
        return {
            "user": self.coordinator.write_user,
            "last_success": h.last_success.isoformat() if h.last_success else None,
            "failing_since": h.failing_since.isoformat() if h.failing_since else None,
            "hours_failing": h.hours_failing,
            "last_error": h.last_error,
        }
