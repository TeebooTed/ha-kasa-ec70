"""Alerts (cooldown, buttons), modes, discovery, media browser, health sensors."""

import asyncio
from functools import partial
import json
import struct
from unittest.mock import AsyncMock, patch

from homeassistant.components.media_source import async_browse_media, async_resolve_media
from homeassistant.config_entries import SOURCE_DHCP
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.kasa_ec70 import kasa_info
from custom_components.kasa_ec70.const import (
    CONF_EMAIL, CONF_FOLDER, CONF_MAC, CONF_NOTIFY_ON, CONF_NOTIFY_SERVICE, CONF_POST_ROLL,
    DOMAIN, EVENT_CLIP_SAVED,
)

from .fake_camera import EMAIL, PASSWORD
from .test_integration import _setup, _wait


async def _fake_kasa_server(info: dict):
    async def handle(reader, writer):
        header = await reader.readexactly(4)
        body = await reader.readexactly(struct.unpack(">I", header)[0])
        request = json.loads(kasa_info.decrypt(body))
        assert "get_sysinfo" in request["system"]
        writer.write(kasa_info.encrypt(json.dumps({"system": {"get_sysinfo": info}})))
        await writer.drain()
        writer.close()
    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


def test_kasa_protocol_roundtrip():
    text = '{"system":{"get_sysinfo":{}}}'
    packet = kasa_info.encrypt(text)
    assert struct.unpack(">I", packet[:4])[0] == len(text)
    assert kasa_info.decrypt(packet[4:]) == text
    assert kasa_info.mac_of({"mac": "AA-BB-CC-DD-EE-01"}) == "aa:bb:cc:dd:ee:01"
    assert kasa_info.rssi_of({"rssi": -58}) == -58
    assert kasa_info.rssi_of({"rssi": 3}) is None


async def test_wifi_sensor_and_mac(hass: HomeAssistant, camera, folder):
    server, port = await _fake_kasa_server({"rssi": -58, "mac": "AA:BB:CC:DD:EE:01"})
    with patch("custom_components.kasa_ec70.device.get_sysinfo",
               partial(kasa_info.get_sysinfo, port=port)):
        entry = await _setup(hass, camera, folder)
    assert hass.states.get("sensor.kasa_ec70_porch_wi_fi_signal").state == "-58"
    assert entry.data[CONF_MAC] == "aa:bb:cc:dd:ee:01"
    server.close()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_health_sensors(hass: HomeAssistant, camera, folder):
    entry = await _setup(hass, camera, folder)
    assert hass.states.get("sensor.kasa_ec70_porch_wi_fi_signal") is None  # no answer on 9999
    assert await _wait(lambda: entry.runtime_data.worker.fps > 0)
    await asyncio.sleep(0.5)
    from homeassistant.helpers.entity_component import async_update_entity
    await async_update_entity(hass, "sensor.kasa_ec70_porch_frame_rate")
    await async_update_entity(hass, "sensor.kasa_ec70_porch_video_bitrate")
    assert 14 <= float(hass.states.get("sensor.kasa_ec70_porch_frame_rate").state) <= 16
    assert float(hass.states.get("sensor.kasa_ec70_porch_video_bitrate").state) > 0
    assert hass.states.get("sensor.kasa_ec70_porch_stream_reconnects").state == "0"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_cooldown_buttons_pause_record(hass: HomeAssistant, camera, folder):
    calls = async_mock_service(hass, "notify", "phone")
    entry = await _setup(hass, camera, folder, options={
        CONF_POST_ROLL: 3, CONF_NOTIFY_SERVICE: "notify.phone",
        CONF_NOTIFY_ON: ["motion_started", "clip_saved"], "notify_enabled": True})
    device = entry.runtime_data
    device._notify("motion_started", "Motion detected", None)
    device._notify("motion_started", "Motion detected", None)  # within cooldown
    device._notify("clip_saved", "Clip", None)  # other kind: own cooldown
    await hass.async_block_till_done()
    assert [c.data["message"] for c in calls] == ["Motion detected", "Clip"]
    titles = [a["title"] for a in calls[0].data["data"]["actions"]]
    assert titles == ["View live", "Record 30 s", "Pause alerts 1 h"]

    hass.bus.async_fire("mobile_app_notification_action",
                        {"action": f"KASA_EC70_PAUSE_{entry.entry_id}"})
    await hass.async_block_till_done()
    assert entry.options["notify_paused_until"] > 0
    device._last_notified.clear()
    device._notify("motion_started", "Motion detected", None)
    await hass.async_block_till_done()
    assert len(calls) == 2  # paused

    assert await _wait(lambda: device.status == "streaming")
    hass.bus.async_fire("mobile_app_notification_action",
                        {"action": f"KASA_EC70_RECORD_{entry.entry_id}"})
    assert await _wait(
        lambda: hass.states.get("binary_sensor.kasa_ec70_porch_recording").state == "on", 5)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_modes(hass: HomeAssistant, camera, folder):
    hass.states.async_set("person.matt", "home")
    entry = await _setup(hass, camera, folder, options={
        CONF_POST_ROLL: 3, "mode_presence": ["person.matt"],
        "night_start": "00:00:00", "night_end": "00:00:00"})
    device = entry.runtime_data
    hass.states.async_set("person.matt", "not_home")
    await hass.async_block_till_done()
    assert entry.options["mode"] == "away"
    assert device.recording_enabled and entry.options["notify_enabled"] is True
    hass.states.async_set("person.matt", "home")
    await hass.async_block_till_done()
    assert entry.options["mode"] == "home"
    assert not device.recording_enabled
    assert hass.states.get("switch.kasa_ec70_porch_motion_recording").state == "off"
    await hass.services.async_call("select", "select_option",
                                   {"entity_id": "select.kasa_ec70_porch_mode", "option": "night"},
                                   blocking=True)
    await hass.async_block_till_done()
    assert device.recording_enabled
    assert entry.runtime_data is device  # no reload
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_dhcp_follow_and_learn(hass: HomeAssistant, camera, folder):
    entry = await _setup(hass, camera, folder)
    unique_id = entry.unique_id
    entity_id = "camera.kasa_ec70_porch"
    assert er.async_get(hass).async_get(entity_id) is not None
    # Same address: learn the MAC.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP},
        data=DhcpServiceInfo(ip="127.0.0.1", hostname="ec70", macaddress="aabbccddee01"))
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_MAC] == "aa:bb:cc:dd:ee:01"
    # New address: follow it, keep the same entry ID and entities.
    with patch("custom_components.kasa_ec70.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_DHCP},
            data=DhcpServiceInfo(ip="192.168.1.77", hostname="ec70", macaddress="aabbccddee01"))
        await hass.async_block_till_done()
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "192.168.1.77"
    assert entry.unique_id == unique_id
    assert er.async_get(hass).async_get(entity_id) is not None


async def test_dhcp_new_camera(hass: HomeAssistant, camera, folder):
    with patch("custom_components.kasa_ec70.config_flow._port_open", AsyncMock(return_value=False)):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_DHCP},
            data=DhcpServiceInfo(ip="192.168.1.60", hostname="hs100", macaddress="112233445566"))
    assert result["reason"] == "not_kasa_camera"

    with patch("custom_components.kasa_ec70.config_flow._port_open", AsyncMock(return_value=True)), \
         patch("custom_components.kasa_ec70.config_flow.PORT", camera.port), \
         patch("custom_components.kasa_ec70.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_DHCP},
            data=DhcpServiceInfo(ip="127.0.0.1", hostname="ec70", macaddress="aabbccddee02"))
        assert result["step_id"] == "discovery_confirm"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {
            CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD, CONF_FOLDER: str(folder)})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_MAC] == "aa:bb:cc:dd:ee:02"


async def test_media_browser(hass: HomeAssistant, camera, folder):
    assert await async_setup_component(hass, "media_source", {})
    saved = []
    hass.bus.async_listen(EVENT_CLIP_SAVED, saved.append)
    entry = await _setup(hass, camera, folder)
    hass.config.media_dirs = {"local": str(folder.parent)}
    assert await _wait(lambda: bool(saved), timeout=25)
    root = await async_browse_media(hass, f"media-source://{DOMAIN}")
    assert [c.title for c in root.children] == ["Kasa EC70 Porch"]
    cam = await async_browse_media(hass, f"media-source://{DOMAIN}/{entry.entry_id}")
    assert len(cam.children) == 1
    day = await async_browse_media(hass, cam.children[0].media_content_id)
    clip = day.children[0]
    assert clip.can_play and " s" in clip.title and clip.thumbnail
    played = await async_resolve_media(hass, clip.media_content_id, None)
    assert played.url.split("?")[0].startswith("/media/local/kasa_ec70/")
    assert await hass.config_entries.async_unload(entry.entry_id)
