"""Diagnostics download (Settings > Devices & services > ... > Download diagnostics)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD
from homeassistant.core import HomeAssistant

from . import EC70ConfigEntry
from .const import CONF_EMAIL

TO_REDACT = {CONF_PASSWORD, CONF_EMAIL}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: EC70ConfigEntry
) -> dict[str, Any]:
    d = entry.runtime_data
    w = d.worker
    s = d.settings
    return {
        "entry": {"data": async_redact_data(dict(entry.data), TO_REDACT),
                  "options": dict(entry.options)},
        "status": d.status,
        "last_error": d.last_error,
        "connected_since": d.connected_since.isoformat() if d.connected_since else None,
        "stream": {"fps": w.fps, "width": w.width, "height": w.height,
                   "parts_seen": w.parts_seen, "queue": w.queue_size},
        "motion": {"active": d.motion, "score": d.motion_score},
        "recording": {"enabled": d.recording_enabled, "active": d.recording},
        "settings": {
            "folder": str(s.folder), "sensitivity": s.sensitivity, "motion_fps": s.motion_fps,
            "pre_roll": s.pre_roll, "post_roll": s.post_roll, "max_clip": s.max_clip,
            "max_total_s": s.max_total, "max_age_s": s.max_age, "audio": s.audio,
            "keyframes_only": s.keyframes_only, "ignore_areas": s.ignore_areas,
        },
        "folder_error": d.folder_error,
        "storage": {"seconds": d.stored_seconds, "clips": d.stored_clips},
        "last_clip": d.clip_attributes(),
    }
