"""Settings screens, live-applied options, dashboard controls, notifications."""

from pathlib import Path
from unittest.mock import patch

from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.kasa_ec70.const import (
    CONF_AUTH_MODE, CONF_EMAIL, CONF_FOLDER, CONF_MAX_TOTAL_MIN, CONF_NOTIFY_ON,
    CONF_NOTIFY_SERVICE, CONF_POST_ROLL, CONF_SENSITIVITY, EVENT_CLIP_SAVED,
)

from .fake_camera import EMAIL, PASSWORD
from .test_integration import _setup, _wait


def _sections(folder, **over):
    values = {
        "storage": {CONF_FOLDER: str(folder), CONF_MAX_TOTAL_MIN: 60, "max_age_hours": 0},
        "motion": {CONF_SENSITIVITY: 2.0, "motion_fps": 3.0, "keyframes_only": False},
        "clips": {"pre_roll": 5, CONF_POST_ROLL: 3, "max_clip": 300, "audio": True},
        "notifications": {"notify_enabled": True, "notify_on": ["clip_saved"]},
        "modes": {},
        "logging": {"eventlog_enabled": False, "eventlog_folder": "/media/kasa_ec70_logs",
                    "eventlog_keep_days": 14},
    }
    for key, value in over.items():
        for section in values.values():
            if key in section or key in (CONF_NOTIFY_SERVICE,):
                section[key] = value
                break
    return values


async def test_options_sections_apply_live(hass: HomeAssistant, camera, folder):
    entry = await _setup(hass, camera, folder)
    device = entry.runtime_data
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert [str(k) for k in result["data_schema"].schema] == [
        "storage", "motion", "clips", "notifications", "modes", "logging"]
    sections = _sections(folder, sensitivity=4.5, max_total_minutes=30)
    sections["notifications"][CONF_NOTIFY_SERVICE] = "notify.phone"
    result = await hass.config_entries.options.async_configure(result["flow_id"], sections)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    # Same device and worker: applied without restarting the stream.
    assert entry.runtime_data is device
    assert device.settings.sensitivity == 4.5
    assert device.settings.max_total == 30 * 60
    assert device.worker.settings is device.settings
    assert entry.options[CONF_NOTIFY_SERVICE] == "notify.phone"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_options_folder_change_reloads(hass: HomeAssistant, camera, folder, tmp_path):
    entry = await _setup(hass, camera, folder)
    device = entry.runtime_data
    new_folder = tmp_path / "media" / "elsewhere"
    result = await hass.config_entries.options.async_init(entry.entry_id)
    sections = _sections(folder)
    sections["storage"][CONF_FOLDER] = str(new_folder)
    result = await hass.config_entries.options.async_configure(result["flow_id"], sections)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data is not device
    assert entry.runtime_data.settings.folder == new_folder and new_folder.is_dir()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_options_bad_folder(hass: HomeAssistant, camera, folder):
    entry = await _setup(hass, camera, folder)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    sections = _sections(folder)
    sections["storage"][CONF_FOLDER] = "relative/path"
    result = await hass.config_entries.options.async_configure(result["flow_id"], sections)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "folder_not_writable"}
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_notification_on_clip(hass: HomeAssistant, camera, folder):
    calls = async_mock_service(hass, "notify", "phone")
    saved = []
    hass.bus.async_listen(EVENT_CLIP_SAVED, saved.append)
    entry = await _setup(hass, camera, folder, options={
        CONF_POST_ROLL: 3, CONF_NOTIFY_SERVICE: "notify.phone",
        CONF_NOTIFY_ON: ["clip_saved"], "notify_enabled": True})
    assert await _wait(lambda: bool(saved), timeout=25)
    assert await _wait(lambda: bool(calls), 5)
    data = calls[0].data
    assert data["message"].startswith("Motion clip saved")
    assert data["data"]["image"].startswith("/media/local/kasa_ec70/")
    assert data["data"]["image"].endswith(".jpg")
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_dashboard_controls(hass: HomeAssistant, camera, folder):
    entry = await _setup(hass, camera, folder)
    device = entry.runtime_data
    await hass.services.async_call("number", "set_value", {
        "entity_id": "number.kasa_ec70_porch_motion_threshold", "value": 7.3}, blocking=True)
    await hass.services.async_call("number", "set_value", {
        "entity_id": "number.kasa_ec70_porch_footage_limit", "value": 90}, blocking=True)
    await hass.services.async_call("switch", "turn_off", {
        "entity_id": "switch.kasa_ec70_porch_notifications"}, blocking=True)
    await hass.async_block_till_done()
    assert entry.runtime_data is device
    assert device.settings.sensitivity == 7.3
    assert device.settings.max_total == 90 * 60
    assert entry.options["notify_enabled"] is False
    assert hass.states.get("number.kasa_ec70_porch_motion_threshold").state == "7.3"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_reconfigure(hass: HomeAssistant, camera, folder):
    entry = await _setup(hass, camera, folder)
    with patch("custom_components.kasa_ec70.config_flow.PORT", camera.port):
        result = await entry.start_reconfigure_flow(hass)
        assert result["step_id"] == "reconfigure"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {
            CONF_HOST: "127.0.0.1", CONF_EMAIL: EMAIL, CONF_PASSWORD: "wrong"})
        assert result["errors"] == {"base": "invalid_auth"}
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {
            CONF_HOST: "127.0.0.1", CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD})
        assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data[CONF_AUTH_MODE] == "base64"
    assert entry.unique_id == "127.0.0.1"  # the entry's ID never changes
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_diagnostics(hass: HomeAssistant, camera, folder):
    from custom_components.kasa_ec70.diagnostics import async_get_config_entry_diagnostics
    entry = await _setup(hass, camera, folder)
    assert await _wait(lambda: entry.runtime_data.status == "streaming")
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["entry"]["data"][CONF_PASSWORD] == "**REDACTED**"
    assert diag["entry"]["data"][CONF_EMAIL] == "**REDACTED**"
    assert diag["settings"]["folder"] == str(folder)
    assert Path(diag["settings"]["folder"]).is_dir()
    assert await hass.config_entries.async_unload(entry.entry_id)
