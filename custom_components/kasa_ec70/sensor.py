"""Last clip and stored-footage sensors."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EC70ConfigEntry
from .device import EC70Device
from .entity import EC70Entity


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    d = entry.runtime_data
    async_add_entities([LastClipSensor(d), StoredFootageSensor(d)])


class LastClipSensor(EC70Entity, SensorEntity):
    _attr_name = "Last clip"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:filmstrip"

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "last_clip")

    @property
    def native_value(self) -> datetime | None:
        return self.device.last_clip_time

    @property
    def extra_state_attributes(self) -> dict:
        return self.device.clip_attributes()


class StoredFootageSensor(EC70Entity, SensorEntity):
    _attr_name = "Stored footage"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:harddisk"

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "stored_footage")

    @property
    def native_value(self) -> float:
        return round(self.device.stored_seconds / 60, 2)

    @property
    def extra_state_attributes(self) -> dict:
        s = self.device.settings
        return {
            "clips": self.device.stored_clips,
            "limit_minutes": round(s.max_total / 60, 1),
            "folder": str(s.folder),
        }
