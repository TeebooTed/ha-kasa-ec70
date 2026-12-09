"""Home / Away / Night modes.

A mode works like a scene: switching to it sets, once, whether notifications
are sent and whether motion is recorded. You can still change either by hand
afterwards; the next mode change sets them again. "Off" leaves everything as
it is.

If people (or device trackers, zones, occupancy sensors) are chosen in the
settings, the mode follows them: Away when nobody is home, otherwise Home,
or Night between the night start and end times.
"""

from __future__ import annotations

from datetime import datetime, time as dt_time
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_MODE,
    CONF_MODE_PRESENCE,
    CONF_NIGHT_END,
    CONF_NIGHT_START,
    CONF_NOTIFY_ENABLED,
    DEFAULTS,
    MODE_AWAY,
    MODE_HOME,
    MODE_NIGHT,
    MODE_OFF,
    MODES,
    mode_key,
)

if TYPE_CHECKING:
    from .device import EC70Device

_LOGGER = logging.getLogger(__name__)


def is_home(state: State | None) -> bool:
    """Whether a person/tracker/zone/sensor says someone is home."""
    if state is None:
        return False
    if state.domain == "zone":
        try:
            return int(state.state) > 0
        except ValueError:
            return False
    return state.state in ("home", "on")


def parse_time(value: Any) -> dt_time:
    if isinstance(value, dt_time):
        return value
    parts = [int(p) for p in str(value).split(":")[:3]]
    while len(parts) < 3:
        parts.append(0)
    return dt_time(*parts)


def in_night(now: dt_time, start: dt_time, end: dt_time) -> bool:
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end  # crosses midnight


class ModeManager:
    """Applies modes and follows presence."""

    def __init__(self, hass: HomeAssistant, device: EC70Device) -> None:
        self.hass = hass
        self.device = device
        self._unsubs: list = []

    @property
    def options(self) -> dict[str, Any]:
        return {**DEFAULTS, **self.device.options}

    @property
    def current(self) -> str:
        mode = self.options.get(CONF_MODE, MODE_OFF)
        return mode if mode in MODES else MODE_OFF

    @property
    def presence_entities(self) -> list[str]:
        return list(self.options.get(CONF_MODE_PRESENCE) or [])

    # ---- following presence ---------------------------------------------

    def start(self) -> None:
        self.stop()
        entities = self.presence_entities
        if not entities:
            return
        self._unsubs.append(async_track_state_change_event(
            self.hass, entities, self._presence_changed))
        for key in (CONF_NIGHT_START, CONF_NIGHT_END):
            t = parse_time(self.options[key])
            self._unsubs.append(async_track_time_change(
                self.hass, self._time_reached, hour=t.hour, minute=t.minute, second=t.second))

    def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    def desired_mode(self, now: datetime | None = None) -> str | None:
        """The mode presence and the clock call for, or None if not following presence."""
        entities = self.presence_entities
        if not entities:
            return None
        if not any(is_home(self.hass.states.get(e)) for e in entities):
            return MODE_AWAY
        o = self.options
        local = dt_util.as_local(now or dt_util.now()).time()
        if in_night(local, parse_time(o[CONF_NIGHT_START]), parse_time(o[CONF_NIGHT_END])):
            return MODE_NIGHT
        return MODE_HOME

    @callback
    def _presence_changed(self, _event: Event) -> None:
        self.hass.async_create_task(self.async_follow())

    @callback
    def _time_reached(self, now: datetime) -> None:
        self.hass.async_create_task(self.async_follow(now))

    async def async_follow(self, now: datetime | None = None) -> None:
        desired = self.desired_mode(now)
        if desired is not None and desired != self.current:
            _LOGGER.debug("Presence calls for %s mode", desired)
            await self.async_set_mode(desired)

    # ---- applying a mode ------------------------------------------------

    async def async_set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode}")
        o = self.options
        entry = self.device.entry
        new_options = {**entry.options, CONF_MODE: mode}
        if mode != MODE_OFF:
            new_options[CONF_NOTIFY_ENABLED] = bool(o[mode_key(mode, "notify")])
        self.hass.config_entries.async_update_entry(entry, options=new_options)
        if mode != MODE_OFF:
            self.device.set_recording_enabled(bool(o[mode_key(mode, "record")]))
