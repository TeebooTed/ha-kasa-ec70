"""Motion, recording and connection sensors."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EC70ConfigEntry
from .const import STATUS_STREAMING
from .device import EC70Device
from .entity import EC70Entity


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    d = entry.runtime_data
    async_add_entities([MotionSensor(d), RecordingSensor(d), ConnectedSensor(d)])


class MotionSensor(EC70Entity, BinarySensorEntity):
    _attr_name = "Motion"
    _attr_device_class = BinarySensorDeviceClass.MOTION

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "motion")

    @property
    def is_on(self) -> bool:
        return self.device.motion

    @property
    def extra_state_attributes(self) -> dict:
        return {"score": self.device.motion_score}


class RecordingSensor(EC70Entity, BinarySensorEntity):
    _attr_name = "Recording"
    _attr_icon = "mdi:record-rec"

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "recording")

    @property
    def is_on(self) -> bool:
        return self.device.recording


class ConnectedSensor(EC70Entity, BinarySensorEntity):
    _attr_name = "Stream connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, device: EC70Device) -> None:
        super().__init__(device, "connected")

    @property
    def is_on(self) -> bool:
        return self.device.status == STATUS_STREAMING

    @property
    def extra_state_attributes(self) -> dict:
        w = self.device.worker
        return {
            "status": self.device.status,
            "last_error": self.device.last_error,
            "fps": w.fps,
            "resolution": f"{w.width}x{w.height}" if w.width else None,
        }
