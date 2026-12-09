"""Areas to ignore, the motion-areas preview, and Repairs entries."""

import asyncio
from unittest.mock import patch

import numpy as np
import pytest
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kasa_ec70 import device as device_mod
from custom_components.kasa_ec70.const import (
    CONF_AUTH_MODE, CONF_EMAIL, CONF_FOLDER, CONF_IGNORE_AREAS, CONF_POST_ROLL, DOMAIN,
    EVENT_CLIP_SAVED, EVENT_MOTION,
)
from custom_components.kasa_ec70.media import area_mask, format_areas, parse_areas

from .fake_camera import EMAIL, PASSWORD
from .test_integration import _setup, _wait
from .test_settings import _sections


def _issue(hass, key, entry):
    return ir.async_get(hass).async_get_issue(DOMAIN, f"{key}_{entry.entry_id}")


def test_parse_areas():
    assert parse_areas("") == ()
    assert parse_areas("0,0,100,30; 50, 50, 75%, 100") == ((0, 0, 100, 30), (50, 50, 75, 100))
    assert parse_areas("0,0,10,10\n20,20,30,30") == ((0, 0, 10, 10), (20, 20, 30, 30))
    assert format_areas(parse_areas(" 0,0,100,30 ")) == "0,0,100,30"
    for bad in ("0,0,100", "a,0,10,10", "0,0,120,10", "50,0,40,10"):
        with pytest.raises(ValueError):
            parse_areas(bad)
    mask = area_mask((10, 20), ((0, 0, 50, 50),))
    assert not mask[:5, :10].any() and mask[5:, :].all() and mask[:, 10:].all()


async def test_ignored_area_suppresses_motion(hass: HomeAssistant, camera, folder):
    # The moving box in the test video crosses the middle band of the picture.
    motion, saved = [], []
    hass.bus.async_listen(EVENT_MOTION, motion.append)
    hass.bus.async_listen(EVENT_CLIP_SAVED, saved.append)
    entry = await _setup(hass, camera, folder,
                         options={CONF_POST_ROLL: 3, CONF_IGNORE_AREAS: "0,20,100,70"})
    await asyncio.wait_for(camera.finished.wait(), 15)
    await asyncio.sleep(1)
    assert motion == [] and saved == []
    assert not list(folder.rglob("*.mp4"))
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_areas_option_and_preview(hass: HomeAssistant, hass_client, camera, folder):
    entry = await _setup(hass, camera, folder)
    device = entry.runtime_data
    assert await _wait(lambda: device.worker.width > 0)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    sections = _sections(folder)
    sections["motion"][CONF_IGNORE_AREAS] = "0,0,100"
    result = await hass.config_entries.options.async_configure(result["flow_id"], sections)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_areas"}
    assert "four numbers" in result["description_placeholders"]["area_error"]

    before = device.areas_preview_updated
    sections["motion"][CONF_IGNORE_AREAS] = " 0, 0, 100, 30 ;60,60,100,100 "
    result = await hass.config_entries.options.async_configure(result["flow_id"], sections)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_IGNORE_AREAS] == "0,0,100,30; 60,60,100,100"
    assert entry.runtime_data is device  # applied without reconnecting
    assert device.settings.ignore_areas == ((0, 0, 100, 30), (60, 60, 100, 100))
    assert device.areas_preview_updated > before

    state = hass.states.get("image.kasa_ec70_porch_motion_areas")
    assert state.attributes["count"] == 2
    client = await hass_client()
    resp = await client.get(state.attributes["entity_picture"])
    assert resp.status == 200
    body = await resp.read()
    assert body[:2] == b"\xff\xd8"
    from io import BytesIO

    from PIL import Image
    img = np.asarray(Image.open(BytesIO(body)).convert("RGB")).astype(int)
    h, w, _ = img.shape
    top = img[int(h * 0.15), int(w * 0.35)]  # inside the first ignored area: shaded red
    assert top[0] > top[1] + 40
    clear = img[int(h * 0.45), int(w * 0.35)]  # not ignored: plain grey
    assert abs(int(clear[0]) - int(clear[1])) < 25
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_folder_repair_at_setup(hass: HomeAssistant, camera, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="127.0.0.1", title="Kasa EC70 Porch",
        data={CONF_HOST: "127.0.0.1", CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD,
              CONF_AUTH_MODE: "base64", CONF_FOLDER: str(blocker / "clips"),
              "port": camera.port})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    issue = _issue(hass, "folder_not_writable", entry)
    assert issue is not None and issue.translation_placeholders["folder"].endswith("clips")


async def test_folder_repair_clears_after_clip(hass: HomeAssistant, camera, folder):
    entry = await _setup(hass, camera, folder)
    device = entry.runtime_data
    device._on_folder_error("No space left on device")
    assert _issue(hass, "folder_not_writable", entry) is not None
    device._on_folder_error(None)
    assert _issue(hass, "folder_not_writable", entry) is None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_stream_down_repair(hass: HomeAssistant, camera, folder):
    await camera.stop()  # nothing answers on that port any more
    camera.server.close()
    await camera.server.wait_closed()
    with patch.object(device_mod, "STREAM_DOWN_AFTER", 0), \
         patch.object(device_mod, "BACKOFF_START", 0.1):
        entry = await _setup(hass, camera, folder)
        assert await _wait(lambda: _issue(hass, "stream_down", entry) is not None, 10)
        issue = _issue(hass, "stream_down", entry)
        assert issue.translation_placeholders["host"] == "127.0.0.1"
        assert await hass.config_entries.async_unload(entry.entry_id)
