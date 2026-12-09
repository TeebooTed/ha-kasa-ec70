"""Media pipeline: motion detection, pre-roll buffer, clip recording, live feed.

Runs in its own thread so decoding and file writes never block Home
Assistant. Video is never re-encoded: clips and the live feed are remuxes of
the camera's own H.264. Audio (G.711) is converted to AAC, because MP4 and
browsers don't play G.711.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
import io
import logging
import os
import re
from pathlib import Path
import queue
import threading
import time
from typing import Any

import av
import numpy as np

from .kasa_stream import AUDIO, VIDEO, Part

_LOGGER = logging.getLogger(__name__)

VIDEO_TB = Fraction(1, 90000)
AUDIO_TB = Fraction(1, 8000)
PIXEL_THRESHOLD = 25  # grey-level change that counts a pixel as "changed"
LIGHTING_CHANGE_PCT = 60.0  # more than this changing at once = lights/IR, not motion
MOTION_HITS_NEEDED = 2  # consecutive samples over the threshold to trigger
MAX_QUEUE = 1500  # parts; beyond this the worker is falling behind
SAMPLE_WIDTH = 160


def nal_types(data: bytes) -> set[int]:
    """NAL unit types in an Annex B access unit."""
    types: set[int] = set()
    i = 0
    n = len(data)
    while True:
        i = data.find(b"\x00\x00\x01", i)
        if i < 0 or i + 3 >= n:
            return types
        types.add(data[i + 3] & 0x1F)
        i += 3


def is_keyframe(data: bytes) -> bool:
    types = nal_types(data)
    return 5 in types or 7 in types


@dataclass
class Settings:
    """Recording settings (seconds unless noted)."""

    folder: Path
    sensitivity: float = 2.0  # % of the picture that must change
    motion_fps: float = 3.0
    pre_roll: float = 5.0
    post_roll: float = 10.0
    max_clip: float = 300.0
    max_total: float = 3600.0  # loop limit: total footage kept
    max_age: float = 0.0  # 0 = off
    audio: bool = True
    keyframes_only: bool = False  # lower CPU, coarser motion detection
    recording_enabled: bool = True
    # Rectangles (left, top, right, bottom) in % of the picture where motion is ignored.
    ignore_areas: tuple[tuple[float, float, float, float], ...] = ()


@dataclass
class ClipInfo:
    path: Path
    thumbnail: Path | None
    start: datetime
    duration: float
    motion_score: float


@dataclass
class Callbacks:
    """Called from the worker thread."""

    motion: Callable[[bool, float], None] = lambda on, score: None
    recording: Callable[[bool], None] = lambda on: None
    clip_saved: Callable[[ClipInfo], None] = lambda info: None
    storage: Callable[[float, int], None] = lambda seconds, count: None
    # Writing to the recording folder failed (message), or works again (None).
    folder_error: Callable[[str | None], None] = lambda message: None


@dataclass
class _Gop:
    start: float
    packets: list[tuple[str, float, bytes]] = field(default_factory=list)


class _Muxer:
    """Writes the camera's H.264 (copied) and audio (as AAC) to a container."""

    def __init__(self, target: Any, fmt: str, template: av.video.stream.VideoStream,
                 audio: bool, options: dict[str, str] | None = None) -> None:
        self.out = av.open(target, mode="w", format=fmt, options=options or {})
        self.video = self.out.add_stream_from_template(template)
        self.video.time_base = VIDEO_TB
        self.audio = None
        self._adec = None
        if audio:
            self.audio = self.out.add_stream("aac", rate=8000, layout="mono")
            self.audio.bit_rate = 32000
            self._adec = av.CodecContext.create("pcm_mulaw", "r")
            self._adec.sample_rate = 8000
            self._adec.layout = "mono"
        self.t0: float | None = None
        self._last_vpts = -1
        self._last_apts = -1
        self.end_ts = 0.0

    def video_packet(self, ts: float, data: bytes, key: bool) -> None:
        if self.t0 is None:
            if not key:
                return
            self.t0 = ts
        pts = round((ts - self.t0) * 90000)
        if pts <= self._last_vpts:
            pts = self._last_vpts + 1
        self._last_vpts = pts
        pkt = av.Packet(data)
        pkt.stream = self.video
        pkt.time_base = VIDEO_TB
        pkt.pts = pkt.dts = pts
        pkt.is_keyframe = key
        self.out.mux(pkt)
        self.end_ts = ts

    def audio_packet(self, ts: float, data: bytes) -> None:
        if self.audio is None or self.t0 is None or ts < self.t0:
            return
        for frame in self._adec.decode(av.Packet(data)):
            pts = round((ts - self.t0) * 8000)
            if pts <= self._last_apts:
                pts = self._last_apts + 1
            self._last_apts = pts + frame.samples - 1
            frame.pts = pts
            frame.time_base = AUDIO_TB
            for pkt in self.audio.encode(frame):
                self.out.mux(pkt)

    @property
    def duration(self) -> float:
        return 0.0 if self.t0 is None else max(0.0, self.end_ts - self.t0)

    def close(self) -> None:
        try:
            if self.audio is not None:
                for pkt in self.audio.encode(None):
                    self.out.mux(pkt)
        finally:
            self.out.close()


class _Clip:
    def __init__(self, folder: Path, template, audio: bool, score: float,
                 thumbnail: bytes | None) -> None:
        self.start = datetime.now()
        day = folder / self.start.strftime("%Y-%m-%d")
        day.mkdir(parents=True, exist_ok=True)
        name = self.start.strftime("%H-%M-%S")
        self.final = day / f"{name}.mp4"
        n = 1
        while self.final.exists():
            self.final = day / f"{name}_{n}.mp4"
            n += 1
        self.part = self.final.with_name(f".{self.final.name}.part")
        self.thumb = self.final.with_suffix(".jpg") if thumbnail else None
        if thumbnail:
            self.thumb.write_bytes(thumbnail)
        self.muxer = _Muxer(str(self.part), "mp4", template, audio,
                            {"movflags": "+faststart"})
        self.score = score

    def finish(self) -> ClipInfo | None:
        try:
            self.muxer.close()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not finish clip %s: %s", self.final, err)
        duration = self.muxer.duration
        if duration < 0.5 or not self.part.exists():
            self.part.unlink(missing_ok=True)
            if self.thumb:
                self.thumb.unlink(missing_ok=True)
            return None
        os.replace(self.part, self.final)
        return ClipInfo(self.final, self.thumb, self.start, duration, self.score)


class _FanoutFile:
    """File-like target for a live muxer that hands bytes to a client."""

    def __init__(self, send: Callable[[bytes | None], None]) -> None:
        self._send = send

    def write(self, data) -> int:
        self._send(bytes(data))
        return len(data)

    def flush(self) -> None:
        pass


class MediaWorker(threading.Thread):
    """Consumes parts from the camera; everything heavy happens here."""

    def __init__(self, settings: Settings, callbacks: Callbacks) -> None:
        super().__init__(name="kasa_ec70_media", daemon=True)
        self.settings = settings
        self.cb = callbacks
        self._q: queue.Queue[Part | None] = queue.Queue()
        self._dropping = False
        self._lock = threading.Lock()

        self._decoder = av.CodecContext.create("h264", "r")
        if settings.keyframes_only:
            self._decoder.skip_frame = "NONKEY"
        self._template = None
        self._template_src = None

        self._gops: deque[_Gop] = deque()
        self._gop: _Gop | None = None

        self._prev: np.ndarray | None = None
        self._last_sample = 0.0
        self._hits = 0
        self.motion = False
        self.score = 0.0
        self._last_motion = 0.0
        self._forced_until = 0.0

        self._clip: _Clip | None = None
        self.recording = False

        self._last_frame = None
        self.width = 0
        self.height = 0
        self._frames = deque(maxlen=60)  # arrival times, for fps
        self._sizes: deque[tuple[float, int]] = deque(maxlen=120)  # (ts, bytes), for bitrate
        self.parts_seen = 0

        self._live: dict[int, tuple[Callable, _Muxer | None]] = {}
        self._to_close: list[_Muxer] = []
        self._mask: np.ndarray | None = None
        self._mask_key: tuple | None = None
        self._force_pending = False
        self._live_next_id = 0
        self._last_cleanup = 0.0
        self._clean_now = True

    # ---- called from other threads -----------------------------------

    def submit(self, part: Part) -> None:
        self._q.put_nowait(part)

    def stop(self) -> None:
        self._q.put_nowait(None)

    def force_record(self, seconds: float) -> None:
        with self._lock:
            self._forced_until = time.monotonic() + seconds
            self._force_pending = True

    def request_cleanup(self) -> None:
        """Re-check the storage limits soon (after a settings change)."""
        self._clean_now = True
        self._q.put_nowait(Part("noop", 0.0, b""))  # type: ignore[arg-type]

    def add_live_client(self, send: Callable[[bytes | None], None]) -> int:
        with self._lock:
            self._live_next_id += 1
            cid = self._live_next_id
            self._live[cid] = (send, None)
        return cid

    def remove_live_client(self, cid: int) -> None:
        with self._lock:
            entry = self._live.pop(cid, None)
            if entry and entry[1] is not None:
                self._to_close.append(entry[1])  # closed by the worker

    def latest_jpeg(self) -> bytes | None:
        frame = self._last_frame
        if frame is None:
            return None
        buf = io.BytesIO()
        frame.to_image().save(buf, format="JPEG", quality=80)
        return buf.getvalue()

    def areas_preview_jpeg(self) -> bytes | None:
        """Latest picture with ignored areas shaded and a 10 % grid. Blocking."""
        frame = self._last_frame
        if frame is None:
            return None
        return render_areas_preview(frame.to_image(), self.settings.ignore_areas)

    @property
    def bitrate_kbps(self) -> float:
        """Video bitrate over the last few seconds."""
        sizes = list(self._sizes)
        if len(sizes) < 2:
            return 0.0
        span = sizes[-1][0] - sizes[0][0]
        if span <= 0:
            return 0.0
        return round(sum(n for _, n in sizes[1:]) * 8 / span / 1000, 1)

    @property
    def fps(self) -> float:
        times = list(self._frames)
        if len(times) < 2 or times[-1] == times[0]:
            return 0.0
        return round((len(times) - 1) / (times[-1] - times[0]), 1)

    @property
    def queue_size(self) -> int:
        return self._q.qsize()

    # ---- worker --------------------------------------------------------

    def run(self) -> None:
        _LOGGER.debug("Media worker started")
        while True:
            try:
                part = self._q.get(timeout=5)
            except queue.Empty:
                self._idle()
                continue
            if part is None:
                break
            try:
                self._process(part)
            except Exception:  # noqa: BLE001 - keep the worker alive
                _LOGGER.exception("Error handling camera data")
        self._shutdown()

    def _idle(self) -> None:
        # No data: the stream dropped. End any clip so it is saved.
        if self._clip is not None:
            self._finish_clip()
        self._maybe_cleanup()

    def _shutdown(self) -> None:
        if self._clip is not None:
            self._finish_clip()
        with self._lock:
            live = list(self._live.values())
            self._live.clear()
        for send, muxer in live:
            if muxer is not None:
                try:
                    muxer.close()
                except Exception:  # noqa: BLE001
                    pass
            send(None)
        with self._lock:
            closing, self._to_close = self._to_close, []
        for muxer in closing:
            try:
                muxer.close()
            except Exception:  # noqa: BLE001
                pass
        # Release every PyAV object here, in the thread that used them.
        # Leaving them to Python's garbage collector (which may run on any
        # thread, at any time) can crash the process.
        self._template = None
        if self._template_src is not None:
            try:
                self._template_src.close()
            except Exception:  # noqa: BLE001
                pass
            self._template_src = None
        self._decoder = None
        self._last_frame = None
        _LOGGER.debug("Media worker stopped")

    def stream_lost(self) -> None:
        """Called (via the queue) when the connection drops."""
        self._q.put_nowait(Part("lost", 0.0, b""))  # type: ignore[arg-type]

    def _process(self, part: Part) -> None:
        if self._to_close:
            with self._lock:
                closing, self._to_close = self._to_close, []
            for muxer in closing:
                try:
                    muxer.close()
                except Exception:  # noqa: BLE001
                    pass
        if part.kind == "noop":
            self._maybe_cleanup()
            return
        if part.kind == "lost":
            self._gop = None
            self._gops.clear()
            self._prev = None
            if self._clip is not None:
                self._finish_clip()
            self._restart_live()
            return

        self.parts_seen += 1
        if self._q.qsize() > MAX_QUEUE and not self._dropping:
            _LOGGER.warning("Falling behind the camera; skipping to the next keyframe")
            self._dropping = True

        if part.kind == VIDEO:
            self._video(part)
        elif part.kind == AUDIO:
            self._audio(part)
        self._maybe_cleanup()

    def _video(self, part: Part) -> None:
        key = is_keyframe(part.data)
        if self._dropping:
            if not key or self._q.qsize() > MAX_QUEUE // 2:
                return
            self._dropping = False
        self._frames.append(part.ts)
        self._sizes.append((part.ts, len(part.data)))

        if key:
            if self._template is None:
                self._make_template(part.data)
            self._gop = _Gop(part.ts)
            self._gops.append(self._gop)
            self._trim_gops(part.ts)
        if self._gop is None or self._template is None:
            return  # wait for the first keyframe
        self._gop.packets.append((VIDEO, part.ts, part.data))

        # Clip in progress
        if self._clip is not None:
            if self._should_end(part.ts):
                self._finish_clip()
            elif key and part.ts - (self._clip.muxer.t0 or part.ts) >= self.settings.max_clip:
                self._finish_clip()
                self._start_clip(part.ts, from_buffer=False)
            if self._clip is not None:
                self._clip.muxer.video_packet(part.ts, part.data, key)

        self._live_video(part.ts, part.data, key)

        # Decode for motion + snapshots
        if self.settings.keyframes_only and not key:
            pass
        else:
            try:
                frames = self._decoder.decode(av.Packet(part.data))
            except av.FFmpegError as err:
                _LOGGER.debug("Decode error: %s", err)
                frames = []
            for frame in frames:
                self._last_frame = frame
                self.width, self.height = frame.width, frame.height
                self._motion_sample(part.ts, frame)

        if self._force_pending:
            self._force_pending = False
            if self._clip is None:
                self._start_clip(part.ts, from_buffer=True)

        if self.motion and part.ts - self._last_motion > self.settings.post_roll:
            self.motion = False
            self.cb.motion(False, self.score)

    def _audio(self, part: Part) -> None:
        if self._gop is None:
            return
        self._gop.packets.append((AUDIO, part.ts, part.data))
        if self._clip is not None:
            self._clip.muxer.audio_packet(part.ts, part.data)
        self._live_audio(part.ts, part.data)

    def _make_template(self, data: bytes) -> None:
        try:
            src = av.open(io.BytesIO(data), format="h264")
            stream = src.streams.video[0]
            if not stream.codec_context.width:
                raise ValueError("no picture size in keyframe")
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Keyframe not usable as template yet: %s", err)
            return
        self._template_src = src  # keep alive
        self._template = stream
        _LOGGER.info("Camera video: H.264 %sx%s", stream.codec_context.width,
                     stream.codec_context.height)

    def _trim_gops(self, now: float) -> None:
        # Keep the newest GOP that starts at or before now - pre_roll, and
        # everything after it.
        limit = now - self.settings.pre_roll
        while len(self._gops) > 1 and self._gops[1].start <= limit:
            self._gops.popleft()

    # ---- motion --------------------------------------------------------

    def _motion_sample(self, ts: float, frame) -> None:
        interval = 1.0 / max(self.settings.motion_fps, 0.2)
        if ts - self._last_sample < interval and not self.settings.keyframes_only:
            return
        self._last_sample = ts
        height = max(2, round(SAMPLE_WIDTH * frame.height / max(frame.width, 1)))
        small = frame.reformat(width=SAMPLE_WIDTH, height=height, format="gray",
                               interpolation="AREA").to_ndarray()
        small = small[:, :SAMPLE_WIDTH].astype(np.int16)
        prev, self._prev = self._prev, small
        if prev is None or prev.shape != small.shape:
            return
        watched = self._watched_mask(small.shape)
        if watched is None:
            changed = float((np.abs(small - prev) > PIXEL_THRESHOLD).mean() * 100)
        elif not watched.any():
            changed = 0.0  # the whole picture is ignored
        else:
            moved = (np.abs(small - prev) > PIXEL_THRESHOLD) & watched
            changed = float(moved.sum() / watched.sum() * 100)
        self.score = round(changed, 2)
        hit = self.settings.sensitivity <= changed <= LIGHTING_CHANGE_PCT
        self._hits = self._hits + 1 if hit else 0
        if self._hits >= MOTION_HITS_NEEDED:
            self._last_motion = ts
            if not self.motion:
                self.motion = True
                self.cb.motion(True, self.score)
            if self._clip is None and self.settings.recording_enabled:
                self._start_clip(ts, from_buffer=True)

    def _watched_mask(self, shape: tuple[int, int]) -> np.ndarray | None:
        """True where motion counts; None when nothing is ignored."""
        areas = self.settings.ignore_areas
        if not areas:
            return None
        key = (shape, areas)
        if self._mask_key != key:
            self._mask = area_mask(shape, areas)
            self._mask_key = key
        return self._mask

    # ---- clips ---------------------------------------------------------

    def _should_end(self, ts: float) -> bool:
        if time.monotonic() < self._forced_until:
            return False
        return ts - self._last_motion > self.settings.post_roll

    def _start_clip(self, ts: float, from_buffer: bool) -> None:
        if self._template is None:
            return
        if time.monotonic() < self._forced_until and self._last_motion < ts:
            # Manual recording: count it as activity so post-roll applies.
            self._last_motion = ts
        try:
            thumb = self.latest_jpeg()
        except Exception:  # noqa: BLE001
            thumb = None
        try:
            self._clip = _Clip(self.settings.folder, self._template, self.settings.audio,
                               self.score, thumb)
        except Exception as err:  # noqa: BLE001
            _LOGGER.error("Cannot write to %s: %s", self.settings.folder, err)
            self._clip = None
            self.cb.folder_error(str(err))
            return
        if from_buffer:
            for gop in list(self._gops):
                for kind, pts, data in gop.packets:
                    if kind == VIDEO:
                        self._clip.muxer.video_packet(pts, data, is_keyframe(data))
                    else:
                        self._clip.muxer.audio_packet(pts, data)
        self.recording = True
        self.cb.recording(True)

    def _finish_clip(self) -> None:
        clip, self._clip = self._clip, None
        self.recording = False
        self.cb.recording(False)
        if clip is None:
            return
        info = clip.finish()
        if info is not None:
            _LOGGER.debug("Saved %s (%.1f s)", info.path, info.duration)
            self.cb.clip_saved(info)
            self.cb.folder_error(None)
        self._clean_now = True
        self._maybe_cleanup()

    # ---- live feed -----------------------------------------------------

    def _restart_live(self) -> None:
        with self._lock:
            items = list(self._live.items())
        for cid, (send, muxer) in items:
            if muxer is not None:
                try:
                    muxer.close()
                except Exception:  # noqa: BLE001
                    pass
                with self._lock:
                    if cid in self._live:
                        self._live[cid] = (send, None)

    def _live_video(self, ts: float, data: bytes, key: bool) -> None:
        if not self._live:
            return
        with self._lock:
            items = list(self._live.items())
        for cid, (send, muxer) in items:
            if muxer is None:
                if not key:
                    continue
                try:
                    muxer = _Muxer(_FanoutFile(send), "mpegts", self._template,
                                   self.settings.audio)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Live feed failed: %s", err)
                    continue
                with self._lock:
                    if cid not in self._live:
                        muxer.close()
                        continue
                    self._live[cid] = (send, muxer)
            try:
                muxer.video_packet(ts, data, key)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Live client %s dropped: %s", cid, err)

    def _live_audio(self, ts: float, data: bytes) -> None:
        if not self._live:
            return
        with self._lock:
            muxers = [m for _, m in self._live.values() if m is not None]
        for muxer in muxers:
            try:
                muxer.audio_packet(ts, data)
            except Exception:  # noqa: BLE001
                pass

    # ---- storage limits ------------------------------------------------

    def _maybe_cleanup(self) -> None:
        now = time.monotonic()
        if not self._clean_now and now - self._last_cleanup < 300:
            return
        self._clean_now = False
        self._last_cleanup = now
        try:
            total, count = enforce_limits(
                self.settings.folder, self.settings.max_total, self.settings.max_age,
                active=self._clip.part if self._clip else None,
            )
            self.cb.storage(total, count)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Storage clean-up failed: %s", err)
            self.cb.folder_error(str(err))


def area_mask(shape: tuple[int, int], areas) -> np.ndarray:
    """Boolean array: True where motion is watched, False inside ignored areas."""
    height, width = shape
    mask = np.ones(shape, dtype=bool)
    for left, top, right, bottom in areas:
        x1 = int(round(left / 100 * width))
        x2 = int(round(right / 100 * width))
        y1 = int(round(top / 100 * height))
        y2 = int(round(bottom / 100 * height))
        mask[y1:y2, x1:x2] = False
    return mask


def render_areas_preview(image, areas) -> bytes:
    """Draw ignored areas (shaded red) and a labelled 10 % grid on a PIL image."""
    from PIL import Image, ImageDraw  # noqa: PLC0415 - Pillow ships with Home Assistant

    base = image.convert("RGB")
    width, height = base.size
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for left, top, right, bottom in areas:
        box = (left / 100 * width, top / 100 * height, right / 100 * width, bottom / 100 * height)
        draw.rectangle(box, fill=(220, 30, 30, 110), outline=(255, 60, 60, 255), width=3)
    for pct in range(10, 100, 10):
        x = pct / 100 * width
        y = pct / 100 * height
        line = (255, 255, 255, 150) if pct == 50 else (255, 255, 255, 80)
        draw.line([(x, 0), (x, height)], fill=line, width=1)
        draw.line([(0, y), (width, y)], fill=line, width=1)
        draw.text((x + 3, 3), str(pct), fill=(255, 255, 0, 255))
        draw.text((3, y + 3), str(pct), fill=(255, 255, 0, 255))
    out = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, format="JPEG", quality=80)
    return buf.getvalue()


def parse_areas(text: str) -> tuple[tuple[float, float, float, float], ...]:
    """Parse "left,top,right,bottom; ..." (percent of the picture).

    Raises ValueError with a readable message.
    """
    areas = []
    for chunk in (text or "").replace("\n", ";").split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = [p.strip().rstrip("%") for p in chunk.split(",")]
        if len(parts) != 4:
            raise ValueError(f"'{chunk}' needs four numbers: left, top, right, bottom")
        try:
            left, top, right, bottom = (float(p) for p in parts)
        except ValueError as err:
            raise ValueError(f"'{chunk}' contains something that isn't a number") from err
        if not all(0 <= v <= 100 for v in (left, top, right, bottom)):
            raise ValueError(f"'{chunk}': values must be between 0 and 100")
        if right <= left or bottom <= top:
            raise ValueError(f"'{chunk}': right must be more than left, bottom more than top")
        areas.append((left, top, right, bottom))
    return tuple(areas)


def format_areas(areas) -> str:
    return "; ".join(",".join(f"{v:g}" for v in area) for area in areas)


_duration_cache: dict[str, tuple[float, float]] = {}


def clip_duration(path: Path) -> float:
    """Seconds of video in a clip (cached by modification time)."""
    key = str(path)
    mtime = path.stat().st_mtime
    cached = _duration_cache.get(key)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        with av.open(key) as container:
            duration = (container.duration or 0) / 1_000_000
    except Exception:  # noqa: BLE001
        duration = 0.0
    _duration_cache[key] = (mtime, duration)
    return duration


# Files this integration writes: <folder>/YYYY-MM-DD/HH-MM-SS.mp4 (or
# HH-MM-SS_<n>.mp4 if the same second is used twice), a .jpg thumbnail with the
# same name, and a hidden .<name>.mp4.part while a clip is being written.
# Clean-up only ever touches files that match these patterns in a day folder.
_DAY_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CLIP_RE = re.compile(r"^\d{2}-\d{2}-\d{2}(?:_\d+)?\.mp4$")
_PART_RE = re.compile(r"^\.\d{2}-\d{2}-\d{2}(?:_\d+)?\.mp4\.part$")


def list_clips(folder: Path) -> list[dict]:
    """Saved clips, newest first. Blocking."""
    if not folder.exists():
        return []
    clips = []
    for path in _own_files(folder, _CLIP_RE):
        thumb = path.with_suffix(".jpg")
        clips.append({
            "path": path,
            "day": path.parent.name,
            "time": path.stem[:8].replace("-", ":"),
            "duration": clip_duration(path),
            "thumbnail": thumb if thumb.exists() else None,
        })
    clips.sort(key=lambda c: (c["day"], c["path"].name), reverse=True)
    return clips


def _own_files(folder: Path, pattern: re.Pattern[str]) -> list[Path]:
    """Files matching ``pattern`` in the day folders directly under ``folder``."""
    found: list[Path] = []
    for day in folder.iterdir():
        if not _DAY_DIR_RE.match(day.name) or not day.is_dir() or day.is_symlink():
            continue
        for path in day.iterdir():
            if pattern.match(path.name) and path.is_file() and not path.is_symlink():
                found.append(path)
    return found


def enforce_limits(folder: Path, max_total: float, max_age: float,
                   active: Path | None = None) -> tuple[float, int]:
    """Delete the oldest clips beyond the footage limit. Blocking.

    Returns (seconds of footage kept, number of clips kept).
    """
    if not folder.exists():
        return 0.0, 0
    now = time.time()
    # Leftovers from a crash or restart.
    for part in _own_files(folder, _PART_RE):
        if part != active and now - part.stat().st_mtime > 600:
            part.unlink(missing_ok=True)

    clips = sorted(_own_files(folder, _CLIP_RE), key=lambda p: (p.stat().st_mtime, str(p)))
    keep: list[tuple[Path, float]] = []
    for path in clips:
        if max_age and now - path.stat().st_mtime > max_age:
            _delete_clip(path)
        else:
            keep.append((path, clip_duration(path)))

    total = sum(d for _, d in keep)
    while keep and total > max_total:
        path, duration = keep.pop(0)  # oldest first
        _delete_clip(path)
        total -= duration

    for day in sorted(folder.iterdir(), reverse=True):
        if _DAY_DIR_RE.match(day.name) and day.is_dir() and not day.is_symlink():
            try:
                day.rmdir()  # only succeeds when empty
            except OSError:
                pass
    return round(max(total, 0.0), 1), len(keep)


def _delete_clip(path: Path) -> None:
    path.unlink(missing_ok=True)
    path.with_suffix(".jpg").unlink(missing_ok=True)
    _duration_cache.pop(str(path), None)
    _LOGGER.debug("Deleted %s", path)
