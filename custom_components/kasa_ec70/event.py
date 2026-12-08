"""Event entity so motion and saved clips appear in the logbook."""

from __future__ import annotations

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EC70ConfigEntry
from .device import EC70Device
from .entity import EC70Entity


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([ActivityEvent(entry.runtime_data)])


class ActivityEvent(EC70Entity, EventEntity):
    _attr_name = "Activity"
    _attr_device_class = EventDeviceClass.MOTION
    _attr_event_types = ["motion_started", "clip_saved"]

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "activity")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(
            self.hass, f"{self.device.signal()}_event", self._on_event))

    @callback
    def _update(self) -> None:
        pass  # only changes when an event fires

    @callback
    def _on_event(self, event_type: str, data: dict) -> None:
        self._trigger_event(event_type, data)
        self.async_write_ha_state()
