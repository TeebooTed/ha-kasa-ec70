"""Base entity."""

from __future__ import annotations

from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .device import EC70Device


class EC70Entity(Entity):
    """Pushes state whenever the device reports a change."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, device: EC70Device, key: str) -> None:
        self.device = device
        base = device.entry.unique_id or device.entry.entry_id
        self._attr_unique_id = f"{base}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, base)})

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, self.device.signal(), self._update)
        )

    @callback
    def _update(self) -> None:
        self.async_write_ha_state()

    def set_option(self, key: str, value: Any) -> None:
        """Save one setting; it is applied at once, without a reload."""
        entry = self.device.entry
        self.hass.config_entries.async_update_entry(
            entry, options={**entry.options, key: value}
        )
