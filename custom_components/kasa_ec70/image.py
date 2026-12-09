"""Motion-areas preview: the latest picture with ignored areas shaded."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.image import ImageEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EC70ConfigEntry
from .device import EC70Device
from .entity import EC70Entity
from .media import format_areas


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([MotionAreasImage(hass, entry.runtime_data)])


class MotionAreasImage(EC70Entity, ImageEntity):
    """Shows where motion is ignored, with a 10 % grid to read coordinates from."""

    _attr_name = "Motion areas"
    _attr_icon = "mdi:select-drag"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_content_type = "image/jpeg"

    def __init__(self, hass: HomeAssistant, device: EC70Device) -> None:
        EC70Entity.__init__(self, device, "motion_areas")
        ImageEntity.__init__(self, hass)

    @property
    def image_last_updated(self) -> datetime | None:
        return self.device.areas_preview_updated

    @property
    def extra_state_attributes(self) -> dict:
        areas = self.device.settings.ignore_areas
        return {"ignored_areas": format_areas(areas) or None, "count": len(areas)}

    async def async_image(self) -> bytes | None:
        # Drawn fresh on every request from the latest frame.
        return await self.hass.async_add_executor_job(self.device.worker.areas_preview_jpeg)
