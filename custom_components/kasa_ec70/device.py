"""Keeps the camera stream connected and bridges the media worker to HA."""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
from pathlib import Path
import secrets
import ssl
import time
from typing import Any

from homeassistant.components.http.auth import async_sign_path
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AUDIO,
    CONF_EVENTLOG_ENABLED,
    CONF_EVENTLOG_FOLDER,
    CONF_EVENTLOG_KEEP_DAYS,
    CONF_AUTH_MODE,
    CONF_EMAIL,
    CONF_FOLDER,
    CONF_IGNORE_AREAS,
    CONF_MAC,
    CONF_KEYFRAMES_ONLY,
    CONF_MAX_AGE_H,
    CONF_MAX_CLIP,
    CONF_MAX_TOTAL_MIN,
    CONF_MOTION_FPS,
    ACTION_PREFIX,
    CONF_NOTIFY_ACTIONS,
    CONF_NOTIFY_COOLDOWN,
    CONF_NOTIFY_ENABLED,
    CONF_NOTIFY_PAUSED_UNTIL,
    CONF_NOTIFY_ON,
    CONF_NOTIFY_SERVICE,
    CONF_POST_ROLL,
    CONF_PRE_ROLL,
    CONF_SENSITIVITY,
    DEFAULTS,
    DOMAIN,
    LIVE_URL_EXPIRY,
    NOTIFY_CLIP,
    NOTIFY_MOTION,
    EVENT_CLIP_SAVED,
    EVENT_MOTION,
    STATUS_AUTH_FAILED,
    STATUS_CONNECTING,
    STATUS_RECONNECTING,
    STATUS_STREAMING,
)
from .eventlog import EventLog
from .kasa_stream import PORT, KasaAuthError, KasaStream, KasaStreamError
from .kasa_info import get_sysinfo, mac_of, rssi_of
from .issues import ISSUE_FOLDER, ISSUE_STREAM_DOWN, set_issue
from .media import Callbacks, ClipInfo, MediaWorker, Settings, parse_areas

_LOGGER = logging.getLogger(__name__)

BACKOFF_START = 5
BACKOFF_MAX = 60
AUTH_RETRY = 300
WIFI_INTERVAL = 300
# How long the stream must stay down before Repairs mentions it.
STREAM_DOWN_AFTER = 600


def settings_from_options(options: dict[str, Any], folder: str) -> Settings:
    o = {**DEFAULTS, **options}
    return Settings(
        folder=Path(o.get(CONF_FOLDER) or folder),
        sensitivity=float(o[CONF_SENSITIVITY]),
        motion_fps=float(o[CONF_MOTION_FPS]),
        pre_roll=float(o[CONF_PRE_ROLL]),
        post_roll=float(o[CONF_POST_ROLL]),
        max_clip=float(o[CONF_MAX_CLIP]),
        max_total=float(o[CONF_MAX_TOTAL_MIN]) * 60,
        max_age=float(o[CONF_MAX_AGE_H]) * 3600,
        audio=bool(o[CONF_AUDIO]),
        keyframes_only=bool(o[CONF_KEYFRAMES_ONLY]),
        ignore_areas=_areas_or_none(o.get(CONF_IGNORE_AREAS, "")),
    )


def _areas_or_none(text: str):
    try:
        return parse_areas(text)
    except ValueError as err:
        _LOGGER.warning("Ignoring invalid motion areas %r: %s", text, err)
        return ()


def settings_from_entry(entry: ConfigEntry) -> Settings:
    return settings_from_options(dict(entry.options), entry.data[CONF_FOLDER])


# Settings fields that can change while the worker runs.
_LIVE_FIELDS = ("sensitivity", "motion_fps", "pre_roll", "post_roll", "max_clip",
                "max_total", "max_age", "audio", "ignore_areas")


def media_content_id(hass: HomeAssistant, path: Path) -> str | None:
    """media-source:// id for a file inside one of HA's media folders."""
    for key, base in hass.config.media_dirs.items():
        try:
            rel = path.relative_to(base)
        except ValueError:
            continue
        return f"media-source://media_source/{key}/{rel.as_posix()}"
    return None


def notification_actions(entry_id: str, camera_entity_id: str | None) -> list[dict[str, str]]:
    """Buttons for the companion app notification."""
    actions = []
    if camera_entity_id:
        actions.append({"action": "URI", "title": "View live",
                        "uri": f"entityId:{camera_entity_id}"})
    actions.append({"action": f"{ACTION_PREFIX}_RECORD_{entry_id}", "title": "Record 30 s"})
    actions.append({"action": f"{ACTION_PREFIX}_PAUSE_{entry_id}", "title": "Pause alerts 1 h"})
    return actions


def media_url(hass: HomeAssistant, path: Path) -> str | None:
    """/media/local/... URL the companion app can show, if the file is in a media folder."""
    content_id = media_content_id(hass, path)
    prefix = "media-source://media_source/"
    if content_id and content_id.startswith(prefix):
        return "/media/" + content_id[len(prefix):]
    return None


class EC70Device:
    """One camera: connection loop, worker, and state for entities."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, ssl_context: ssl.SSLContext,
                 port: int = PORT) -> None:
        self.hass = hass
        self.entry = entry
        self.host: str = entry.data[CONF_HOST]
        self.port = port
        self._ssl = ssl_context
        self.options: dict[str, Any] = {**DEFAULTS, **entry.options}
        self.settings = settings_from_entry(entry)
        self.camera_entity_id: str | None = None  # set by the camera entity
        self.worker = MediaWorker(self.settings, Callbacks(
            motion=self._threadsafe(self._on_motion),
            recording=self._threadsafe(self._on_recording),
            clip_saved=self._threadsafe(self._on_clip),
            storage=self._threadsafe(self._on_storage),
            folder_error=self._threadsafe(self._on_folder_error),
        ))
        self.token = secrets.token_urlsafe(24)
        self.status = STATUS_CONNECTING
        self.last_error: str | None = None
        self.motion = False
        self.motion_score = 0.0
        self.recording = False
        self.last_clip: ClipInfo | None = None
        self.last_clip_time: datetime | None = None
        self.stored_seconds = 0.0
        self.stored_clips = 0
        self._task: asyncio.Task | None = None
        self._stream: KasaStream | None = None
        self.connected_since: datetime | None = None
        self._down_since: float | None = None
        self._last_notified: dict[str, float] = {}
        self.reconnects = 0
        self.wifi_rssi: int | None = None
        self.modes = None  # ModeManager, set by __init__
        self.folder_error: str | None = None
        # Changes whenever the motion-areas preview should be re-fetched.
        self.areas_preview_updated: datetime = dt_util.utcnow()
        self.event_log = EventLog(hass, "kasa_ec70", "EC70")
        self._configure_event_log()

    def _configure_event_log(self) -> None:
        o = {**DEFAULTS, **self.options}
        self.event_log.configure(o[CONF_EVENTLOG_ENABLED], o[CONF_EVENTLOG_FOLDER],
                                 o[CONF_EVENTLOG_KEEP_DAYS])

    # ---- lifecycle -----------------------------------------------------

    def start(self) -> None:
        self.worker.start()
        if self.wifi_rssi is not None:
            self._wifi_task = self.entry.async_create_background_task(
                self.hass, self._poll_wifi(), f"{DOMAIN} wifi {self.host}")
        self._task = self.entry.async_create_background_task(
            self.hass, self._run(), f"{DOMAIN} stream {self.host}"
        )

    async def async_probe_sysinfo(self) -> None:
        """Read Wi-Fi signal and MAC over the Kasa protocol, if the camera answers."""
        info = await get_sysinfo(self.host)
        self.wifi_rssi = rssi_of(info)
        mac = mac_of(info)
        if mac and self.entry.data.get(CONF_MAC) != mac:
            self.hass.config_entries.async_update_entry(
                self.entry, data={**self.entry.data, CONF_MAC: mac})

    async def _poll_wifi(self) -> None:
        while True:
            await asyncio.sleep(WIFI_INTERVAL)
            rssi = rssi_of(await get_sysinfo(self.host))
            if rssi is not None and rssi != self.wifi_rssi:
                self.wifi_rssi = rssi
                self._changed()

    async def async_stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self._stream:
            await self._stream.close()
        self.worker.stop()
        await self.hass.async_add_executor_job(self.worker.join, 15)

    async def _run(self) -> None:
        backoff = BACKOFF_START
        while True:
            stream = KasaStream(
                self.host, self.entry.data[CONF_EMAIL], self.entry.data[CONF_PASSWORD],
                self.entry.data[CONF_AUTH_MODE], self._ssl, port=self.port,
            )
            self._stream = stream
            try:
                await stream.open()
                self._set_status(STATUS_STREAMING)
                self.connected_since = dt_util.utcnow()
                self._down_since = None
                set_issue(self.hass, self.entry, ISSUE_STREAM_DOWN, False)
                self.areas_preview_updated = dt_util.utcnow()
                backoff = BACKOFF_START
                while True:
                    self.worker.submit(await stream.read_part())
            except asyncio.CancelledError:
                raise
            except KasaAuthError as err:
                self.last_error = str(err)
                self._set_status(STATUS_AUTH_FAILED)
                self.entry.async_start_reauth(self.hass)
                wait = AUTH_RETRY
            except (KasaStreamError, OSError, asyncio.TimeoutError) as err:
                self.last_error = str(err)
                _LOGGER.debug("Stream from %s lost: %s", self.host, err)
                self._set_status(STATUS_RECONNECTING)
                wait = backoff
                backoff = min(backoff * 2, BACKOFF_MAX)
            finally:
                await stream.close()
                self._stream = None
            self.worker.stream_lost()
            if self.connected_since is not None:
                self.reconnects += 1
            self.connected_since = None
            self._check_down()
            await asyncio.sleep(wait)

    def _check_down(self) -> None:
        now = time.monotonic()
        if self._down_since is None:
            self._down_since = now
        down = now - self._down_since
        if down >= STREAM_DOWN_AFTER:
            set_issue(self.hass, self.entry, ISSUE_STREAM_DOWN, True, {
                "host": self.host,
                "minutes": str(int(down // 60)),
                "error": self.last_error or "unknown",
            })

    # ---- worker callbacks (arrive from its thread) ---------------------

    def _threadsafe(self, func):
        def wrapper(*args):
            self.hass.loop.call_soon_threadsafe(func, *args)
        return wrapper

    def signal(self) -> str:
        return f"{DOMAIN}_{self.entry.entry_id}_update"

    @callback
    def _changed(self) -> None:
        async_dispatcher_send(self.hass, self.signal())

    @callback
    def _set_status(self, status: str) -> None:
        if status != self.status:
            self.status = status
            self._changed()

    @callback
    def _on_motion(self, on: bool, score: float) -> None:
        self.motion = on
        self.motion_score = score
        if on:
            self.hass.bus.async_fire(EVENT_MOTION, {"entry_id": self.entry.entry_id,
                                                    "host": self.host, "score": score})
            async_dispatcher_send(self.hass, f"{self.signal()}_event", "motion_started", {
                "score": score})
            if self.event_log.enabled:
                self.hass.async_create_task(self.event_log.log(
                    "motion_started", camera=self.entry.title,
                    motion_score_pct=round(score, 2)))
            self._notify(NOTIFY_MOTION, "Motion detected", None)
        self._changed()

    @callback
    def _on_recording(self, on: bool) -> None:
        self.recording = on
        self._changed()

    @callback
    def _on_clip(self, info: ClipInfo) -> None:
        self.last_clip = info
        self.last_clip_time = dt_util.as_utc(info.start.astimezone())
        data = self.clip_attributes()
        self.hass.bus.async_fire(EVENT_CLIP_SAVED, {"entry_id": self.entry.entry_id,
                                                    "host": self.host, **data})
        async_dispatcher_send(self.hass, f"{self.signal()}_event", "clip_saved", data)
        if self.event_log.enabled:
            self.hass.async_create_task(self.event_log.log(
                "clip_saved", start=info.start, camera=self.entry.title,
                motion_score_pct=info.motion_score, clip_file=info.path.name,
                clip_duration_s=round(info.duration, 1)))
        self._notify(NOTIFY_CLIP, f"Motion clip saved ({info.duration:.0f} s)",
                     media_url(self.hass, info.thumbnail) if info.thumbnail else None)
        self._changed()

    @callback
    def _on_folder_error(self, message: str | None) -> None:
        self.folder_error = message
        set_issue(self.hass, self.entry, ISSUE_FOLDER, message is not None, {
            "folder": str(self.settings.folder), "error": message or ""})
        self._changed()

    @callback
    def _on_storage(self, seconds: float, count: int) -> None:
        self.stored_seconds = seconds
        self.stored_clips = count
        self._changed()

    # ---- settings & notifications ---------------------------------------

    @callback
    def apply_options(self, options: dict[str, Any]) -> None:
        """Take changed settings into use without restarting the stream."""
        self.options = {**DEFAULTS, **options}
        self._configure_event_log()
        new = settings_from_options(self.options, str(self.settings.folder))
        if self.modes is not None:
            self.modes.start()  # presence entities or night times may have changed
        if new.ignore_areas != self.settings.ignore_areas:
            self.areas_preview_updated = dt_util.utcnow()
        for name in _LIVE_FIELDS:
            setattr(self.settings, name, getattr(new, name))
        self.worker.request_cleanup()
        self._changed()

    @callback
    def _notify(self, kind: str, message: str, image: str | None) -> None:
        o = self.options
        service = (o.get(CONF_NOTIFY_SERVICE) or "").strip()
        if not o.get(CONF_NOTIFY_ENABLED) or not service or kind not in (o.get(CONF_NOTIFY_ON) or []):
            return
        now = time.time()
        if now < self.notify_paused_until:
            _LOGGER.debug("Alerts paused; not notifying (%s)", kind)
            return
        cooldown = float(o.get(CONF_NOTIFY_COOLDOWN) or 0)
        if cooldown and now - self._last_notified.get(kind, 0) < cooldown:
            _LOGGER.debug("Within the %s s notification cooldown (%s)", cooldown, kind)
            return
        self._last_notified[kind] = now
        domain, _, name = service.partition(".")
        if not name:
            domain, name = "notify", domain
        if image is None and self.camera_entity_id:
            image = f"/api/camera_proxy/{self.camera_entity_id}"
        data: dict[str, Any] = {"title": self.entry.title, "message": message}
        extra: dict[str, Any] = {"tag": f"{DOMAIN}_{self.entry.entry_id}_{kind}"}
        if image:
            extra["image"] = image
        if self.camera_entity_id:
            extra["entity_id"] = self.camera_entity_id
        if o.get(CONF_NOTIFY_ACTIONS):
            extra["actions"] = notification_actions(self.entry.entry_id, self.camera_entity_id)
        data["data"] = extra
        self.hass.async_create_task(self._send(domain, name, data))

    async def _send(self, domain: str, name: str, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(domain, name, data, blocking=False)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not send notification via %s.%s: %s", domain, name, err)

    @property
    def notify_paused_until(self) -> float:
        return float(self.options.get(CONF_NOTIFY_PAUSED_UNTIL) or 0)

    def clip_attributes(self) -> dict[str, Any]:
        info = self.last_clip
        if info is None:
            return {}
        return {
            "path": str(info.path),
            "media_content_id": media_content_id(self.hass, info.path),
            "thumbnail": str(info.thumbnail) if info.thumbnail else None,
            "thumbnail_media_content_id": (
                media_content_id(self.hass, info.thumbnail) if info.thumbnail else None
            ),
            "duration": round(info.duration, 1),
            "motion_score": info.motion_score,
        }

    # ---- actions -------------------------------------------------------

    @property
    def recording_enabled(self) -> bool:
        return self.worker.settings.recording_enabled

    @callback
    def set_recording_enabled(self, enabled: bool) -> None:
        self.worker.settings.recording_enabled = enabled
        self._changed()

    def record_now(self, seconds: float) -> None:
        self.worker.force_record(seconds)

    async def async_snapshot(self) -> bytes | None:
        return await self.hass.async_add_executor_job(self.worker.latest_jpeg)

    def stream_url(self) -> str:
        # The live view requires authentication. HA's own stream reader
        # (go2rtc / the stream component) opens this URL without an auth
        # header, so give it a URL signed by Home Assistant. Signed URLs stop
        # working when HA restarts, but the reader asks for the source again
        # each time a stream starts.
        path = async_sign_path(
            self.hass, f"/api/{DOMAIN}/live/{self.token}", LIVE_URL_EXPIRY
        )
        api = self.hass.config.api
        if api is not None and not api.use_ssl:
            return f"http://127.0.0.1:{api.port}{path}"
        from homeassistant.helpers.network import get_url  # noqa: PLC0415

        return f"{get_url(self.hass, allow_external=False)}{path}"
