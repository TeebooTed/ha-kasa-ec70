"""Saved clips in the Media panel, by camera and day.

Appears as "Kasa EC70 clips" under Media. Only clips in a folder inside one
of Home Assistant's media folders (such as /media) can be played.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from homeassistant.components.http.auth import async_sign_path
from homeassistant.components.media_player import MediaClass
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .media import list_clips


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    return EC70ClipsSource(hass)


def _media_url(hass: HomeAssistant, path: Path) -> str | None:
    for key, base in hass.config.media_dirs.items():
        try:
            rel = path.relative_to(base)
        except ValueError:
            continue
        return f"/media/{key}/{rel.as_posix()}"
    return None


class EC70ClipsSource(MediaSource):
    name = "Kasa EC70 clips"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    def _cameras(self) -> dict[str, Any]:
        return {
            entry.entry_id: (entry, entry.runtime_data.settings.folder)
            for entry in self.hass.config_entries.async_loaded_entries(DOMAIN)
        }

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        parts = item.identifier.split("/")
        cams = self._cameras()
        if len(parts) != 4 or parts[1] != "clip" or parts[0] not in cams:
            raise Unresolvable(f"Unknown clip {item.identifier}")
        folder = cams[parts[0]][1]
        path = (folder / parts[2] / parts[3]).resolve()
        if folder.resolve() not in path.parents or not path.name.endswith(".mp4"):
            raise Unresolvable("Not a saved clip")
        url = _media_url(self.hass, path)
        if url is None:
            raise Unresolvable("The recording folder isn't inside a Home Assistant media folder")
        return PlayMedia(url, "video/mp4")

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        cams = self._cameras()
        ident = item.identifier or ""
        if not ident:
            return self._folder("", self.name, [
                self._folder(entry_id, entry.title, None)
                for entry_id, (entry, _f) in cams.items()
            ])
        parts = ident.split("/")
        if parts[0] not in cams:
            raise Unresolvable("Unknown camera")
        entry, folder = cams[parts[0]]
        clips = await self.hass.async_add_executor_job(list_clips, folder)
        if len(parts) == 1:
            days = sorted({c["day"] for c in clips}, reverse=True)
            return self._folder(ident, entry.title, [
                self._folder(f"{ident}/{d}", d, None) for d in days])
        if len(parts) == 2:
            return self._folder(ident, parts[1], [
                self._clip(parts[0], c) for c in clips if c["day"] == parts[1]])
        raise Unresolvable(f"Unknown item {ident}")

    def _folder(self, ident: str, title: str, children) -> BrowseMediaSource:
        return BrowseMediaSource(
            domain=DOMAIN, identifier=ident, media_class=MediaClass.DIRECTORY,
            media_content_type="", title=title, can_play=False, can_expand=True,
            children=children, children_media_class=MediaClass.VIDEO,
        )

    def _clip(self, entry_id: str, clip: dict) -> BrowseMediaSource:
        title = clip["time"]
        if clip["duration"]:
            title += f" · {round(clip['duration'])} s"
        thumb = None
        if clip["thumbnail"] is not None:
            url = _media_url(self.hass, clip["thumbnail"])
            if url:
                thumb = async_sign_path(self.hass, url, timedelta(days=1))
        return BrowseMediaSource(
            domain=DOMAIN, identifier=f"{entry_id}/clip/{clip['day']}/{clip['path'].name}",
            media_class=MediaClass.VIDEO, media_content_type="video/mp4", title=title,
            can_play=True, can_expand=False, thumbnail=thumb,
        )
