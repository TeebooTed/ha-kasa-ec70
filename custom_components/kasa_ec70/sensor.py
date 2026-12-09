"""Last clip and stored-footage sensors."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfDataRate,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EC70ConfigEntry
from .device import EC70Device
from .entity import EC70Entity


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    d = entry.runtime_data
    entities: list[SensorEntity] = [LastClipSensor(d), StoredFootageSensor(d),
                                    FrameRateSensor(d), BitrateSensor(d), ReconnectsSensor(d)]
    if d.wifi_rssi is not None:
        entities.append(WifiSignalSensor(d))
    async_add_entities(entities)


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


class _HealthSensor(EC70Entity, SensorEntity):
    """Stream health; polled every 30 s because it changes with every frame."""

    _attr_should_poll = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT


class FrameRateSensor(_HealthSensor):
    _attr_name = "Frame rate"
    _attr_icon = "mdi:filmstrip-box"
    _attr_native_unit_of_measurement = "fps"

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "frame_rate")

    @property
    def native_value(self) -> float | None:
        return self.device.worker.fps if self.device.status == "streaming" else 0


class BitrateSensor(_HealthSensor):
    _attr_name = "Video bitrate"
    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.KILOBITS_PER_SECOND
    _attr_suggested_display_precision = 0

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "video_bitrate")

    @property
    def native_value(self) -> float | None:
        return self.device.worker.bitrate_kbps if self.device.status == "streaming" else 0


class ReconnectsSensor(EC70Entity, SensorEntity):
    _attr_name = "Stream reconnects"
    _attr_icon = "mdi:connection"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "reconnects")

    @property
    def native_value(self) -> int:
        return self.device.reconnects

    @property
    def extra_state_attributes(self) -> dict:
        return {"connected_since": self.device.connected_since.isoformat()
                if self.device.connected_since else None}


class WifiSignalSensor(EC70Entity, SensorEntity):
    _attr_name = "Wi-Fi signal"
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "wifi_signal")

    @property
    def native_value(self) -> int | None:
        return self.device.wifi_rssi
