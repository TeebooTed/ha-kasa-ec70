"""Home / Away / Night mode."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EC70ConfigEntry
from .const import MODES
from .device import EC70Device
from .entity import EC70Entity


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([ModeSelect(entry.runtime_data)])


class ModeSelect(EC70Entity, SelectEntity):
    """Applies that mode's notification and recording settings."""

    _attr_name = "Mode"
    _attr_icon = "mdi:home-switch"
    _attr_options = MODES
    _attr_translation_key = "mode"

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "mode")

    @property
    def current_option(self) -> str:
        return self.device.modes.current

    @property
    def extra_state_attributes(self) -> dict:
        return {"follows": self.device.modes.presence_entities or None}

    async def async_select_option(self, option: str) -> None:
        await self.device.modes.async_set_mode(option)
