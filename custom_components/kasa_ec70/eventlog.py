"""Optional append-only CSV log of detection events, for tuning and analysis.

Off by default. When enabled, one row is written per event the integration
produces (detections, motion, saved clips, person results) to a dated CSV in
a folder you choose. Both camera integrations share the same column schema, so
their logs concatenate cleanly.

This logs only what the integration itself originates. It is not a substitute
for a full cross-source reconciliation (phone-push labels, human review); those
come from outside the integration.
"""

from __future__ import annotations

import asyncio
import csv
import json
import logging
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

COLUMNS = [
    "timestamp_local", "timestamp_utc", "camera", "model", "event_kind",
    "alarm_type", "labels", "events_1", "motion_score_pct",
    "clip_file", "clip_duration_s", "person", "person_confidence",
    "record_lag_s", "raw",
]


class EventLog:
    """Writes one CSV row per event; rotates daily, prunes to keep_days."""

    def __init__(self, hass: HomeAssistant, prefix: str, model: str) -> None:
        self.hass = hass
        self.prefix = prefix  # file stem, e.g. "tapo_c460"
        self.model = model
        self.enabled = False
        self.folder: Path | None = None
        self.keep_days = 14
        self.last_write = None
        self.last_error: str | None = None
        self._lock = asyncio.Lock()

    def configure(self, enabled: bool, folder: str, keep_days: int) -> None:
        self.enabled = bool(enabled)
        self.keep_days = int(keep_days) if keep_days else 14
        folder = (folder or "").strip()
        self.folder = Path(folder) if folder else None

    async def log(self, event_kind: str, *, start=None, **fields: Any) -> None:
        if not self.enabled or self.folder is None:
            return
        if start is None:
            start = dt_util.utcnow()
        if start.tzinfo is None:
            start = start.astimezone()  # treat naive as local
        utc = dt_util.as_utc(start)
        local = dt_util.as_local(start)
        labels = fields.get("labels")
        if isinstance(labels, (list, tuple)):
            labels = "+".join(str(x) for x in labels)
        raw = fields.get("raw")
        if raw is not None and not isinstance(raw, str):
            try:
                raw = json.dumps(raw, default=str, separators=(",", ":"))
            except (TypeError, ValueError):
                raw = str(raw)
        row = {
            "timestamp_local": local.strftime("%Y-%m-%d %H:%M:%S"),
            "timestamp_utc": utc.strftime("%Y-%m-%d %H:%M:%S"),
            "camera": fields.get("camera", ""),
            "model": self.model,
            "event_kind": event_kind,
            "alarm_type": fields.get("alarm_type"),
            "labels": labels,
            "events_1": fields.get("events_1"),
            "motion_score_pct": fields.get("motion_score_pct"),
            "clip_file": fields.get("clip_file"),
            "clip_duration_s": fields.get("clip_duration_s"),
            "person": fields.get("person"),
            "person_confidence": fields.get("person_confidence"),
            "record_lag_s": round((dt_util.utcnow() - utc).total_seconds(), 1),
            "raw": raw,
        }
        day = local.strftime("%Y-%m-%d")
        async with self._lock:
            try:
                await self.hass.async_add_executor_job(self._append, row, day)
                self.last_write = dt_util.utcnow()
                self.last_error = None
            except OSError as err:
                self.last_error = str(err)
                _LOGGER.warning("Could not write event log to %s: %s", self.folder, err)

    def _append(self, row: dict, day: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{self.prefix}_events_{day}.csv"
        new = not path.exists()
        with open(path, "a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS)
            if new:
                writer.writeheader()
            writer.writerow(row)
        self._prune()

    def _prune(self) -> None:
        files = sorted(self.folder.glob(f"{self.prefix}_events_*.csv"))
        # keep the newest keep_days files (one per active day)
        for old in files[:-self.keep_days] if self.keep_days > 0 else []:
            try:
                old.unlink()
            except OSError:
                pass
