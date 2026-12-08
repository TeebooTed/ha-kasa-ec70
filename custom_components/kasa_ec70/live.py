"""Local MPEG-TS feed of the camera, used as the camera entity's stream source.

Home Assistant's own streaming (go2rtc/WebRTC or HLS) reads this feed, so
the camera is opened only once, by this integration. The view requires
Home Assistant authentication. The URL also carries a random token that
changes on every restart; Home Assistant's stream reader is given a URL
signed by Home Assistant (see ``EC70Device.stream_url``).
"""

from __future__ import annotations

import asyncio
import logging

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
QUEUE_LIMIT = 2000


class LiveFeedView(HomeAssistantView):
    """Serves /api/kasa_ec70/live/<token>."""

    url = f"/api/{DOMAIN}/live/{{token}}"
    name = f"api:{DOMAIN}:live"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request, token: str) -> web.StreamResponse:
        devices = self.hass.data.get(DOMAIN, {}).get("devices", {})
        device = next((d for d in devices.values() if d.token == token), None)
        if device is None:
            raise web.HTTPNotFound

        loop = asyncio.get_running_loop()
        q: asyncio.Queue[bytes | None] = asyncio.Queue()

        def put(data: bytes | None) -> None:
            if data is None or q.qsize() < QUEUE_LIMIT:
                q.put_nowait(data)

        def send(data: bytes | None) -> None:  # called from the worker thread
            loop.call_soon_threadsafe(put, data)

        response = web.StreamResponse(headers={"Content-Type": "video/mp2t",
                                               "Cache-Control": "no-cache"})
        await response.prepare(request)
        cid = device.worker.add_live_client(send)
        _LOGGER.debug("Live client %s connected to %s", cid, device.host)
        try:
            while True:
                try:
                    data = await asyncio.wait_for(q.get(), 30)
                except asyncio.TimeoutError:
                    break  # camera stopped sending
                if data is None:
                    break
                await response.write(data)
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            device.worker.remove_live_client(cid)
            _LOGGER.debug("Live client %s disconnected", cid)
        return response
