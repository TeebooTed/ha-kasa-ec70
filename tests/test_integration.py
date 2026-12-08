"""End-to-end tests against a fake EC70 serving real H.264 + G.711."""

import asyncio
import os
from pathlib import Path
import shutil
import subprocess
import time
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kasa_ec70.const import (
    CONF_AUTH_MODE, CONF_EMAIL, CONF_FOLDER, CONF_POST_ROLL, DOMAIN, EVENT_CLIP_SAVED,
)
from custom_components.kasa_ec70.media import enforce_limits

from .fake_camera import EMAIL, PASSWORD, FakeCamera


@pytest.fixture
async def camera(socket_enabled):
    cam = FakeCamera(speed=10)
    await cam.start()
    yield cam
    await cam.stop()


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "media" / "kasa_ec70"


async def _setup(hass, cam, folder, options=None, auth_mode="base64"):
    hass.config.media_dirs = {"local": str(folder.parent)}
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="127.0.0.1", title="Kasa EC70 Porch",
        data={CONF_HOST: "127.0.0.1", CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD,
              CONF_AUTH_MODE: auth_mode, CONF_FOLDER: str(folder), "port": cam.port},
        options=options or {CONF_POST_ROLL: 3},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _wait(predicate, timeout=20):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        await asyncio.sleep(0.1)
    return False


async def test_config_flow(hass: HomeAssistant, camera, folder):
    with patch("custom_components.kasa_ec70.config_flow.PORT", camera.port), \
         patch("custom_components.kasa_ec70.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {
            CONF_HOST: "127.0.0.1", CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD,
            CONF_FOLDER: str(folder)})
        assert result["type"] is FlowResultType.CREATE_ENTRY, result.get("errors")
        assert result["data"][CONF_AUTH_MODE] == "base64"
        assert folder.is_dir()


async def test_config_flow_bad_password(hass: HomeAssistant, camera, folder):
    with patch("custom_components.kasa_ec70.config_flow.PORT", camera.port):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {
            CONF_HOST: "127.0.0.1", CONF_EMAIL: EMAIL, CONF_PASSWORD: "wrong",
            CONF_FOLDER: str(folder)})
        assert result["errors"] == {"base": "invalid_auth"}


async def test_motion_clip_recorded(hass: HomeAssistant, camera, folder):
    saved = []
    hass.bus.async_listen(EVENT_CLIP_SAVED, saved.append)
    entry = await _setup(hass, camera, folder)

    assert await _wait(lambda: hass.states.get("binary_sensor.kasa_ec70_porch_stream_connected").state == "on")
    # Motion in the test video runs 20-26 s; at 10x speed that is ~2-3 s in.
    assert await _wait(lambda: hass.states.get("binary_sensor.kasa_ec70_porch_motion").state == "on")
    assert await _wait(lambda: bool(saved), timeout=25)
    await hass.async_block_till_done()

    data = saved[0].data
    clip = Path(data["path"])
    assert clip.exists() and clip.suffix == ".mp4" and clip.parent.parent == folder
    assert 12 <= data["duration"] <= 19  # 5 s pre-roll (to keyframe) + 6 s motion + 3 s post
    assert data["media_content_id"].startswith("media-source://media_source/local/kasa_ec70/")
    assert Path(data["thumbnail"]).exists()
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name",
                            "-of", "csv=p=0", str(clip)], capture_output=True, text=True).stdout
    assert probe.split() == ["h264", "aac"]

    assert hass.states.get("sensor.kasa_ec70_porch_last_clip").state not in ("unknown", None)
    assert hass.states.get("event.kasa_ec70_porch_activity").attributes["event_type"] == "clip_saved"
    assert float(hass.states.get("sensor.kasa_ec70_porch_stored_footage").state) > 0.2
    cam_state = hass.states.get("camera.kasa_ec70_porch")
    assert cam_state is not None and cam_state.state in ("idle", "streaming", "recording")

    from homeassistant.components.camera import async_get_image
    image = await async_get_image(hass, "camera.kasa_ec70_porch")
    assert image.content[:2] == b"\xff\xd8"

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_recording_switch_off(hass: HomeAssistant, camera, folder):
    saved = []
    hass.bus.async_listen(EVENT_CLIP_SAVED, saved.append)
    entry = await _setup(hass, camera, folder)
    await hass.services.async_call("switch", "turn_off",
                                   {"entity_id": "switch.kasa_ec70_porch_motion_recording"},
                                   blocking=True)
    assert await _wait(lambda: hass.states.get("binary_sensor.kasa_ec70_porch_motion").state == "on")
    await asyncio.wait_for(camera.finished.wait(), 15)
    await asyncio.sleep(1)
    assert saved == []
    assert not list(folder.rglob("*.mp4"))
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_record_now_button(hass: HomeAssistant, camera, folder):
    saved = []
    hass.bus.async_listen(EVENT_CLIP_SAVED, saved.append)
    entry = await _setup(hass, camera, folder)
    assert await _wait(lambda: hass.states.get("binary_sensor.kasa_ec70_porch_stream_connected").state == "on")
    await asyncio.sleep(0.5)
    await hass.services.async_call("button", "press",
                                   {"entity_id": "button.kasa_ec70_porch_record_30_seconds"},
                                   blocking=True)
    assert await _wait(lambda: hass.states.get("binary_sensor.kasa_ec70_porch_recording").state == "on", 5)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert saved or list(folder.rglob("*.mp4"))  # clip finished on unload


async def _read_ts(resp, minimum=20000):
    data = b""
    while len(data) < minimum:
        data += await asyncio.wait_for(resp.content.read(4096), 10)
    return data


async def test_live_feed(hass: HomeAssistant, hass_client, camera, folder):
    entry = await _setup(hass, camera, folder)
    assert await _wait(lambda: hass.states.get("binary_sensor.kasa_ec70_porch_stream_connected").state == "on")
    device = entry.runtime_data
    url = device.stream_url()
    path = url[url.index("/api/"):]
    assert path.startswith(f"/api/kasa_ec70/live/{device.token}?")
    assert "authSig=" in path  # signed for HA's own stream reader
    client = await hass_client()
    resp = await client.get(path)
    assert resp.status == 200
    data = await _read_ts(resp)
    assert data[0] == 0x47  # MPEG-TS sync byte
    resp.close()
    ts_file = folder.parent / "live.ts"
    ts_file.write_bytes(data)
    probe = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries",
                            "stream=codec_name,width,nb_read_frames", "-of", "csv=p=0",
                            str(ts_file)], capture_output=True, text=True).stdout.split()
    assert probe[0].startswith("h264,640,") and int(probe[0].split(",")[2]) > 5
    assert probe[1].startswith("aac")
    bad = await client.get("/api/kasa_ec70/live/nope")
    assert bad.status == 404
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_live_feed_requires_auth(hass: HomeAssistant, hass_client,
                                       hass_client_no_auth, camera, folder):
    """The live feed is not open to anyone who has the URL."""
    entry = await _setup(hass, camera, folder)
    assert await _wait(lambda: hass.states.get("binary_sensor.kasa_ec70_porch_stream_connected").state == "on")
    device = entry.runtime_data
    plain = f"/api/kasa_ec70/live/{device.token}"
    anon = await hass_client_no_auth()

    # No credentials at all, even with the right token: refused.
    resp = await anon.get(plain)
    assert resp.status == 401
    resp.close()

    # A made-up signature: refused.
    resp = await anon.get(f"{plain}?authSig=not-a-real-signature")
    assert resp.status == 401
    resp.close()

    # The signed URL HA's stream reader gets: accepted, without a bearer token.
    signed = device.stream_url()
    signed = signed[signed.index("/api/"):]
    resp = await anon.get(signed)
    assert resp.status == 200
    data = await _read_ts(resp, 4096)
    assert data[0] == 0x47
    resp.close()

    # A signed-in Home Assistant user: accepted.
    client = await hass_client()
    resp = await client.get(plain)
    assert resp.status == 200
    resp.close()

    # The signature only covers this exact path: reusing it for another token fails.
    sig = signed.split("authSig=", 1)[1]
    resp = await anon.get(f"/api/kasa_ec70/live/other?authSig={sig}")
    assert resp.status == 401
    resp.close()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_auth_failure_starts_reauth(hass: HomeAssistant, camera, folder):
    camera.auth_mode = "plain"  # camera now expects the plain password
    entry = await _setup(hass, camera, folder, auth_mode="base64")
    assert await _wait(lambda: any(
        f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress()))
    attrs = hass.states.get("binary_sensor.kasa_ec70_porch_stream_connected").attributes
    assert attrs["status"] == "auth_failed"
    assert await hass.config_entries.async_unload(entry.entry_id)


def _make_clip(src: Path, dest: Path, mtime: float) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, dest)
    dest.with_suffix(".jpg").write_bytes(b"x")
    os.utime(dest, (mtime, mtime))


def test_loop_retention(tmp_path):
    # Build a 10 s clip, then fill a folder with 9 of them.
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=160x90:rate=10", "-t", "10", "-c:v", "libx264",
                    "-preset", "ultrafast", str(src)], check=True)
    folder = tmp_path / "rec"
    now = time.time()
    clips = []
    for i in range(9):
        clip = folder / ("2026-12-06" if i < 3 else "2026-12-07") / f"10-00-{i:02d}.mp4"
        _make_clip(src, clip, now - (9 - i) * 60)
        clips.append(clip)
    stale = folder / "2026-12-07" / ".10-30-00.mp4.part"
    stale.write_bytes(b"junk")
    os.utime(stale, (now - 3600, now - 3600))

    total, count = enforce_limits(folder, max_total=60, max_age=0)
    assert count == 6 and total <= 60
    assert [c.exists() for c in clips] == [False] * 3 + [True] * 6
    assert not clips[0].with_suffix(".jpg").exists()
    assert not (folder / "2026-12-06").exists()  # emptied day folder removed
    assert not stale.exists()

    total, count = enforce_limits(folder, max_total=3600, max_age=4 * 60 + 30)
    assert count == 4  # clips older than 4.5 minutes removed


def test_cleanup_only_deletes_own_clips(tmp_path):
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=160x90:rate=10", "-t", "10", "-c:v", "libx264",
                    "-preset", "ultrafast", str(src)], check=True)
    folder = tmp_path / "rec"
    now = time.time()
    own = []
    for i in range(4):
        clip = folder / "2026-12-07" / f"10-00-{i:02d}.mp4"
        _make_clip(src, clip, now - (10 - i) * 60)
        own.append(clip)

    # Other people's files, all older than our clips so they would be first in line.
    foreign = [
        folder / "family-video.mp4",                      # mp4 in the recording folder itself
        folder / "holiday.mp4",
        folder / "2026-12-01" / "birthday party.mp4",     # mp4 in a day folder, other name
        folder / "2026-12-01" / "IMG_0001.MP4",
        folder / "2026-12-01" / "10-00-00.mkv",
        folder / "Backups" / "10-00-00.mp4",              # our name, but not a day folder
        folder / "2026-12-01" / "nested" / "10-00-01.mp4",  # deeper than a day folder
        folder / "2026-12-01" / "photo.jpg",
    ]
    for f in foreign:
        f.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, f)
        os.utime(f, (now - 86400, now - 86400))
    stale_foreign_part = folder / "2026-12-01" / ".upload.mp4.part"
    stale_foreign_part.write_bytes(b"junk")
    os.utime(stale_foreign_part, (now - 86400, now - 86400))
    empty_foreign_dir = folder / "Empty album"
    empty_foreign_dir.mkdir()

    # Tight limits: everything of ours would be deleted.
    total, count = enforce_limits(folder, max_total=1, max_age=60)
    assert count == 0
    assert not any(c.exists() for c in own)
    for f in foreign + [stale_foreign_part]:
        assert f.exists(), f
    assert empty_foreign_dir.is_dir()
    assert (folder / "Backups").is_dir()
