"""Camera entity: live view through HA's streaming, stills from the stream."""

from __future__ import annotations

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EC70ConfigEntry
from .const import STATUS_STREAMING
from .device import EC70Device
from .entity import EC70Entity


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([EC70Camera(entry.runtime_data)])


class EC70Camera(EC70Entity, Camera):
    _attr_name = None
    _attr_supported_features = CameraEntityFeature.STREAM
    _attr_brand = "TP-Link Kasa"
    _attr_model = "EC70"

    def __init__(self, device: EC70Device) -> None:
        EC70Entity.__init__(self, device, "camera")
        Camera.__init__(self)
        self._last_image: bytes | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.device.camera_entity_id = self.entity_id

    @property
    def available(self) -> bool:
        return self.device.status == STATUS_STREAMING

    @property
    def is_recording(self) -> bool:
        return self.device.recording

    @property
    def is_streaming(self) -> bool:
        return self.device.status == STATUS_STREAMING

    @property
    def motion_detection_enabled(self) -> bool:
        return self.device.recording_enabled

    async def async_enable_motion_detection(self) -> None:
        self.device.set_recording_enabled(True)

    async def async_disable_motion_detection(self) -> None:
        self.device.set_recording_enabled(False)

    async def stream_source(self) -> str | None:
        return self.device.stream_url()

    async def async_camera_image(self, width: int | None = None,
                                 height: int | None = None) -> bytes | None:
        image = await self.device.async_snapshot()
        if image:
            self._last_image = image
        return self._last_image
