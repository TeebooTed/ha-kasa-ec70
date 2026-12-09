"""Switches: pause motion recording, pause notifications."""

from __future__ import annotations

import time

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from . import EC70ConfigEntry
from .const import CONF_NOTIFY_ENABLED, CONF_NOTIFY_PAUSED_UNTIL, CONF_NOTIFY_SERVICE
from .device import EC70Device
from .entity import EC70Entity


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    d = entry.runtime_data
    async_add_entities([RecordingSwitch(d), NotificationsSwitch(d)])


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


class NotificationsSwitch(EC70Entity, SwitchEntity):
    """Pause or resume the integration's own phone notifications."""

    _attr_name = "Notifications"
    _attr_icon = "mdi:bell-ring"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "notifications")

    @property
    def is_on(self) -> bool:
        return bool(self.device.options.get(CONF_NOTIFY_ENABLED))

    @property
    def extra_state_attributes(self) -> dict:
        service = self.device.options.get(CONF_NOTIFY_SERVICE) or None
        paused = self.device.notify_paused_until
        return {"notify_service": service,
                "paused_until": dt_util.utc_from_timestamp(paused).isoformat()
                if paused > time.time() else None,
                "note": None if service else "Choose a notify service in the integration's settings"}

    async def async_turn_on(self, **kwargs) -> None:
        entry = self.device.entry
        self.hass.config_entries.async_update_entry(entry, options={
            **entry.options, CONF_NOTIFY_ENABLED: True, CONF_NOTIFY_PAUSED_UNTIL: 0})

    async def async_turn_off(self, **kwargs) -> None:
        self.set_option(CONF_NOTIFY_ENABLED, False)
