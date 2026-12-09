"""Optional CSV event log: off by default, writes motion and clip rows when on."""

import csv

from homeassistant.core import HomeAssistant

from custom_components.kasa_ec70.const import (
    CONF_EVENTLOG_ENABLED, CONF_EVENTLOG_FOLDER, CONF_EVENTLOG_KEEP_DAYS, CONF_POST_ROLL,
    EVENT_CLIP_SAVED,
)

from .test_integration import _setup, _wait


async def test_event_log_off_by_default(hass: HomeAssistant, camera, folder, tmp_path):
    entry = await _setup(hass, camera, folder)
    assert entry.runtime_data.event_log.enabled is False
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_event_log_writes_motion_and_clip_rows(hass: HomeAssistant, camera, folder,
                                                     tmp_path):
    log_dir = tmp_path / "logs"
    saved = []
    hass.bus.async_listen(EVENT_CLIP_SAVED, saved.append)
    entry = await _setup(hass, camera, folder, options={
        CONF_POST_ROLL: 3, CONF_EVENTLOG_ENABLED: True,
        CONF_EVENTLOG_FOLDER: str(log_dir), CONF_EVENTLOG_KEEP_DAYS: 14,
    })
    assert await _wait(lambda: bool(saved), timeout=25)
    await hass.async_block_till_done()

    files = list(log_dir.glob("kasa_ec70_events_*.csv"))
    assert len(files) == 1
    rows = list(csv.DictReader(files[0].open()))
    kinds = {r["event_kind"] for r in rows}
    assert {"motion_started", "clip_saved"} <= kinds
    clip = next(r for r in rows if r["event_kind"] == "clip_saved")
    assert clip["model"] == "EC70" and clip["clip_file"].endswith(".mp4")
    assert float(clip["clip_duration_s"]) > 0
    # Nothing secret or network-related in the file.
    text = files[0].read_text()
    assert "127.0.0.1" not in text
    assert await hass.config_entries.async_unload(entry.entry_id)
