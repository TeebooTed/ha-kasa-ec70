"""Manual recording button."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EC70ConfigEntry
from .const import RECORD_NOW_SECONDS
from .device import EC70Device
from .entity import EC70Entity


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([RecordNowButton(entry.runtime_data)])


class RecordNowButton(EC70Entity, ButtonEntity):
    _attr_name = f"Record {RECORD_NOW_SECONDS} seconds"
    _attr_icon = "mdi:record"

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "record_now")

    async def async_press(self) -> None:
        self.device.record_now(RECORD_NOW_SECONDS)
