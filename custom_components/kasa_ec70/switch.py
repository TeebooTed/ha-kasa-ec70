"""Switch to pause motion recording (e.g. while you're home)."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import EC70ConfigEntry
from .device import EC70Device
from .entity import EC70Entity


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([RecordingSwitch(entry.runtime_data)])


class RecordingSwitch(EC70Entity, SwitchEntity, RestoreEntity):
    _attr_name = "Motion recording"
    _attr_icon = "mdi:motion-play"

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "motion_recording")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == "off":
            self.device.set_recording_enabled(False)

    @property
    def is_on(self) -> bool:
        return self.device.recording_enabled

    async def async_turn_on(self, **kwargs) -> None:
        self.device.set_recording_enabled(True)

    async def async_turn_off(self, **kwargs) -> None:
        self.device.set_recording_enabled(False)
