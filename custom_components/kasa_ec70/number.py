"""Dashboard controls for motion sensitivity and the footage limit."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EC70ConfigEntry
from .const import CONF_MAX_TOTAL_MIN, CONF_SENSITIVITY, DEFAULTS
from .device import EC70Device
from .entity import EC70Entity


@dataclass(frozen=True)
class _Spec:
    key: str
    option: str
    name: str
    icon: str
    minimum: float
    maximum: float
    step: float
    unit: str
    mode: NumberMode
    as_int: bool


SPECS = (
    _Spec("motion_sensitivity", CONF_SENSITIVITY, "Motion threshold", "mdi:motion-sensor",
          0.2, 30, 0.1, PERCENTAGE, NumberMode.SLIDER, False),
    _Spec("footage_limit", CONF_MAX_TOTAL_MIN, "Footage limit", "mdi:harddisk",
          1, 10080, 1, UnitOfTime.MINUTES, NumberMode.BOX, True),
)


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities(OptionNumber(entry.runtime_data, spec) for spec in SPECS)


class OptionNumber(EC70Entity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, device: EC70Device, spec: _Spec) -> None:
        super().__init__(device, spec.key)
        self._spec = spec
        self._attr_name = spec.name
        self._attr_icon = spec.icon
        self._attr_native_min_value = spec.minimum
        self._attr_native_max_value = spec.maximum
        self._attr_native_step = spec.step
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_mode = spec.mode

    @property
    def native_value(self) -> float:
        return self.device.options.get(self._spec.option, DEFAULTS[self._spec.option])

    async def async_set_native_value(self, value: float) -> None:
        self.set_option(self._spec.option, int(value) if self._spec.as_int else round(value, 1))
