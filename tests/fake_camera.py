"""A fake Kasa camera: serves the multipart HTTPS stream from test files."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
import ssl

HERE = Path(__file__).parent
EMAIL = "me@example.com"
PASSWORD = "s3cret!"
BOUNDARY = b"data-boundary--"


def access_units(data: bytes) -> list[bytes]:
    """Split an Annex B stream into access units (one picture each)."""
    starts = []
    i = 0
    while (i := data.find(b"\x00\x00\x01", i)) >= 0:
        start = i - 1 if i > 0 and data[i - 1] == 0 else i
        starts.append((start, data[i + 3] & 0x1F))
        i += 3
    units, current, seen_slice = [], [], False
    for idx, (start, ntype) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else len(data)
        nal = data[start:end]
        if ntype in (1, 5):
            if seen_slice:
                units.append(b"".join(current))
                current = []
            seen_slice = True
            current.append(nal)
        else:
            if seen_slice:
                units.append(b"".join(current))
                current, seen_slice = [], False
            current.append(nal)
    if current:
        units.append(b"".join(current))
    return units


class FakeCamera:
    def __init__(self, speed: float = 1.0, chunked: bool = False, auth_mode: str = "base64",
                 fps: float = 15.0, loop_forever: bool = False) -> None:
        self.speed = speed
        self.chunked = chunked
        self.auth_mode = auth_mode
        self.fps = fps
        self.loop_forever = loop_forever
        self.units = access_units((HERE / "video.h264").read_bytes())
        self.audio = (HERE / "audio.ulaw").read_bytes()
        self.server: asyncio.base_events.Server | None = None
        self.port = 0
        self.connections = 0
        self.finished = asyncio.Event()

    def expected_auth(self) -> str:
        secret = base64.b64encode(PASSWORD.encode()).decode() if self.auth_mode == "base64" else PASSWORD
        return "Basic " + base64.b64encode(f"{EMAIL}:{secret}".encode()).decode()

    async def start(self) -> None:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(HERE / "fake_cert.pem", HERE / "fake_key.pem")
        self.server = await asyncio.start_server(self._client, "127.0.0.1", 0, ssl=ctx)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self.server:
            self.server.close()

    async def _client(self, reader, writer) -> None:
        self.connections += 1
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            if self.expected_auth().encode() not in head:
                writer.write(b"HTTP/1.0 401 Unauthorized\r\n\r\n")
                await writer.drain()
                return
            writer.write(b"HTTP/1.0 200 OK\r\nContent-Type: multipart/x-mixed-replace;boundary="
                         + BOUNDARY + b"\r\n\r\n")
            await self._serve(writer)
        except (ConnectionError, asyncio.IncompleteReadError, ssl.SSLError):
            pass
        finally:
            writer.close()

    def _part(self, ctype: bytes, ts: float, data: bytes) -> bytes:
        return (b"--" + BOUNDARY + b"\r\nContent-Type: " + ctype + b"\r\nContent-Length: "
                + str(len(data)).encode() + b"\r\nX-Timestamp: " + f"{ts:.3f}".encode()
                + b"\r\n\r\n" + data + b"\r\n")

    async def _serve(self, writer) -> None:
        base_ts = 1700000000.0
        loop_offset = 0.0
        while True:
            audio_pos = 0
            for idx, unit in enumerate(self.units):
                ts = base_ts + loop_offset + idx / self.fps
                out = self._part(b"video/x-h264", ts, unit)
                # audio up to this time, 40 ms blocks
                a_ts = base_ts + loop_offset + audio_pos / 8000
                while a_ts <= ts and audio_pos < len(self.audio):
                    out += self._part(b"audio/g711u", a_ts, self.audio[audio_pos:audio_pos + 320])
                    audio_pos += 320
                    a_ts = base_ts + loop_offset + audio_pos / 8000
                if self.chunked:
                    out = f"{len(out):x}\r\n".encode() + out + b"\r\n"
                writer.write(out)
                await writer.drain()
                await asyncio.sleep(1 / self.fps / self.speed)
            loop_offset += len(self.units) / self.fps
            if not self.loop_forever:
                break
        self.finished.set()
        await asyncio.sleep(0.2)
