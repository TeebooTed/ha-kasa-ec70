"""TP-Link Kasa EC70: live view and motion-activated recording to network storage."""

from __future__ import annotations

from pathlib import Path
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr

from .const import (
    ACTION_PREFIX,
    CONF_FOLDER,
    CONF_NOTIFY_PAUSED_UNTIL,
    DEFAULTS,
    DOMAIN,
    LIVE_OPTIONS,
    MANUFACTURER,
    PAUSE_SECONDS,
    PLATFORMS,
    RECORD_NOW_SECONDS,
)
from .modes import ModeManager
from .device import EC70Device
from .kasa_stream import make_ssl_context
from .issues import ISSUE_FOLDER, clear_all, set_issue
from .live import LiveFeedView

type EC70ConfigEntry = ConfigEntry[EC70Device]


def _prepare_folder(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    probe = folder / ".kasa_ec70_write_test"
    probe.write_text("ok")
    probe.unlink()


async def async_setup_entry(hass: HomeAssistant, entry: EC70ConfigEntry) -> bool:
    domain_data = hass.data.setdefault(DOMAIN, {"devices": {}})
    if not domain_data.get("view"):
        hass.http.register_view(LiveFeedView(hass))
        domain_data["view"] = True

    folder = Path(entry.options.get(CONF_FOLDER, entry.data[CONF_FOLDER]))
    try:
        await hass.async_add_executor_job(_prepare_folder, folder)
    except OSError as err:
        # Network storage may not be mounted yet right after boot.
        set_issue(hass, entry, ISSUE_FOLDER, True, {"folder": str(folder), "error": str(err)})
        raise ConfigEntryNotReady(f"Recording folder {folder} is not writable: {err}") from err

    ssl_context = await hass.async_add_executor_job(make_ssl_context)
    device = EC70Device(hass, entry, ssl_context, port=entry.data.get("port", 19443))

    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.unique_id or entry.entry_id)},
        manufacturer=MANUFACTURER,
        model="Kasa EC70",
        name=entry.title,
    )

    await device.async_probe_sysinfo()
    device.modes = ModeManager(hass, device)
    device.modes.start()
    _ensure_action_listener(hass)

    entry.runtime_data = device
    domain_data["devices"][entry.entry_id] = device
    device.start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


def _ensure_action_listener(hass: HomeAssistant) -> None:
    """Handle the buttons on our phone notifications (one listener for all cameras)."""
    data = hass.data[DOMAIN]
    if data.get("action_listener"):
        return

    async def handle(event: Event) -> None:
        action = str(event.data.get("action") or "")
        if not action.startswith(ACTION_PREFIX + "_"):
            return
        verb, _, entry_id = action[len(ACTION_PREFIX) + 1:].partition("_")
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or not hasattr(entry, "runtime_data"):
            return
        if verb == "PAUSE":
            hass.config_entries.async_update_entry(entry, options={
                **entry.options, CONF_NOTIFY_PAUSED_UNTIL: time.time() + PAUSE_SECONDS})
        elif verb == "RECORD":
            entry.runtime_data.record_now(RECORD_NOW_SECONDS)

    data["action_listener"] = hass.bus.async_listen("mobile_app_notification_action", handle)


def changed_options(old: dict, new: dict, base: dict) -> set[str]:
    old, new = {**base, **old}, {**base, **new}
    return {k for k in set(old) | set(new) if old.get(k) != new.get(k)}


async def _async_options_updated(hass: HomeAssistant, entry: EC70ConfigEntry) -> None:
    device = entry.runtime_data
    base = {**DEFAULTS, CONF_FOLDER: entry.data[CONF_FOLDER]}
    changed = changed_options(device.options, dict(entry.options), base)
    if changed and changed <= LIVE_OPTIONS:
        device.apply_options(dict(entry.options))
        return
    if changed:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: EC70ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok and entry.runtime_data.modes is not None:
        entry.runtime_data.modes.stop()
    if ok:
        await entry.runtime_data.async_stop()
        hass.data[DOMAIN]["devices"].pop(entry.entry_id, None)
    return ok


async def async_remove_entry(hass: HomeAssistant, entry: EC70ConfigEntry) -> None:
    """Clear this camera's Repairs entries when it is removed."""
    clear_all(hass, entry)
