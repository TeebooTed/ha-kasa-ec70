"""Reader for the Kasa camera's local HTTPS stream.

Kasa cameras (EC70, KC100, KC200, ...) have no RTSP. They serve
``https://<ip>:19443/https/stream/mixed`` instead: a multipart response in
which each part is either one H.264 access unit (``video/x-h264``, Annex B)
or a block of G.711 mu-law audio (``audio/g711u``, 8 kHz), each with an
``X-Timestamp`` header in seconds. Some models send the body chunk-encoded
without saying so in the headers, so the body format is sniffed.

The protocol is not documented by TP-Link. This follows go2rtc's
``pkg/kasa`` and community reverse engineering.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
import logging
import ssl
import time
import warnings

_LOGGER = logging.getLogger(__name__)

PORT = 19443
PATH = "/https/stream/mixed?video=h264&audio=g711&resolution=hd"

AUTH_BASE64 = "base64"  # password sent base64-encoded (go2rtc's method)
AUTH_PLAIN = "plain"
AUTH_MODES = (AUTH_BASE64, AUTH_PLAIN)

VIDEO = "video"
AUDIO = "audio"

MAX_PART = 4 * 1024 * 1024
READ_TIMEOUT = 20


class KasaAuthError(Exception):
    """The camera rejected the credentials."""


class KasaStreamError(Exception):
    """The stream could not be opened or broke."""


@dataclass(slots=True)
class Part:
    """One media part from the camera."""

    kind: str  # VIDEO or AUDIO
    ts: float  # seconds, camera clock
    data: bytes


def make_ssl_context() -> ssl.SSLContext:
    """TLS settings that accept the camera's old self-signed certificate.

    Blocking (loads system defaults): call from an executor.
    """
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    except ssl.SSLError:
        pass
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        try:
            ctx.minimum_version = ssl.TLSVersion.TLSv1
        except (ValueError, ssl.SSLError):
            pass
    return ctx


def basic_auth(username: str, password: str, mode: str) -> str:
    secret = base64.b64encode(password.encode()).decode() if mode == AUTH_BASE64 else password
    token = base64.b64encode(f"{username}:{secret}".encode()).decode()
    return f"Basic {token}"


class _Body:
    """Buffered body reader, undoing chunked encoding when present."""

    def __init__(self, reader: asyncio.StreamReader, buffered: bytes = b"") -> None:
        self._reader = reader
        self._raw = bytearray(buffered)  # undecoded bytes from the socket
        self._buf = bytearray()  # decoded body bytes
        self.chunked = False

    async def _socket_read(self) -> None:
        data = await asyncio.wait_for(self._reader.read(65536), READ_TIMEOUT)
        if not data:
            raise KasaStreamError("camera closed the stream")
        self._raw += data

    async def _raw_line(self) -> bytes:
        while (idx := self._raw.find(b"\n")) < 0:
            if len(self._raw) > 1024:
                raise KasaStreamError("bad chunk header")
            await self._socket_read()
        line = bytes(self._raw[: idx + 1])
        del self._raw[: idx + 1]
        return line

    async def _raw_exact(self, n: int) -> bytes:
        while len(self._raw) < n:
            await self._socket_read()
        data = bytes(self._raw[:n])
        del self._raw[:n]
        return data

    async def sniff(self) -> None:
        """Decide whether the body is chunk-encoded (it starts with a hex size)."""
        while len(self._raw) < 2:
            await self._socket_read()
        self.chunked = not self._raw.startswith(b"--") and not self._raw.startswith(b"\r\n")

    async def _fill(self) -> None:
        if not self.chunked:
            if not self._raw:
                await self._socket_read()
            self._buf += self._raw
            self._raw.clear()
            return
        line = (await self._raw_line()).strip()
        if not line:
            return
        try:
            size = int(line.split(b";")[0], 16)
        except ValueError as err:
            raise KasaStreamError(f"bad chunk size {line[:20]!r}") from err
        if size == 0:
            raise KasaStreamError("camera ended the stream")
        self._buf += await self._raw_exact(size)
        await self._raw_exact(2)  # CRLF after chunk

    async def readline(self) -> bytes:
        while (idx := self._buf.find(b"\n")) < 0:
            if len(self._buf) > 8192:
                raise KasaStreamError("multipart header too long")
            await self._fill()
        line = bytes(self._buf[: idx + 1])
        del self._buf[: idx + 1]
        return line

    async def readexactly(self, n: int) -> bytes:
        while len(self._buf) < n:
            await self._fill()
        data = bytes(self._buf[:n])
        del self._buf[:n]
        return data


class KasaStream:
    """One open stream connection."""

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        auth_mode: str,
        ssl_context: ssl.SSLContext,
        port: int = PORT,
        path: str = PATH,
    ) -> None:
        self.host = host
        self.port = port
        self.path = path
        self._auth = basic_auth(username, password, auth_mode)
        self._ssl = ssl_context
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._body: _Body | None = None

    async def open(self, timeout: float = 15) -> None:
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port, ssl=self._ssl), timeout
            )
        except (OSError, asyncio.TimeoutError, ssl.SSLError) as err:
            raise KasaStreamError(f"cannot connect to {self.host}:{self.port}: {err}") from err

        request = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            f"Authorization: {self._auth}\r\n"
            "User-Agent: HomeAssistant-kasa_ec70\r\n"
            "Connection: close\r\n\r\n"
        )
        self._writer.write(request.encode())
        await self._writer.drain()

        try:
            head = await asyncio.wait_for(self._reader.readuntil(b"\r\n\r\n"), timeout)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError) as err:
            await self.close()
            raise KasaStreamError(f"no HTTP response from {self.host}") from err

        lines = head.decode(errors="replace").split("\r\n")
        status = lines[0].split()
        code = int(status[1]) if len(status) > 1 and status[1].isdigit() else 0
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                key, value = line.split(":", 1)
                headers[key.strip().lower()] = value.strip()
        if code in (401, 403):
            await self.close()
            raise KasaAuthError(f"camera answered {code}")
        if code != 200:
            await self.close()
            raise KasaStreamError(f"camera answered {lines[0]!r}")

        self._body = _Body(self._reader)
        if "chunked" in headers.get("transfer-encoding", "").lower():
            self._body.chunked = True
        else:
            await self._body.sniff()
        _LOGGER.debug(
            "Stream from %s open (%s, chunked=%s)",
            self.host, headers.get("content-type"), self._body.chunked,
        )

    async def read_part(self) -> Part:
        """Return the next media part, skipping unknown part types."""
        assert self._body is not None
        while True:
            # Find the boundary line.
            while True:
                line = (await self._body.readline()).strip()
                if line.startswith(b"--"):
                    break
                if line:
                    _LOGGER.debug("Skipping stray line %r", line[:60])
            headers = {}
            while True:
                line = (await self._body.readline()).strip()
                if not line:
                    break
                if b":" in line:
                    key, value = line.split(b":", 1)
                    headers[key.strip().lower().decode()] = value.strip().decode(errors="replace")
            try:
                length = int(headers.get("content-length", "-1"))
            except ValueError:
                length = -1
            if length < 0 or length > MAX_PART:
                raise KasaStreamError(f"bad part length {headers.get('content-length')!r}")
            data = await self._body.readexactly(length)

            try:
                ts = float(headers.get("x-timestamp", "0"))
            except ValueError:
                ts = 0.0
            if ts <= 0:
                ts = time.monotonic()

            ctype = headers.get("content-type", "").lower()
            if "h264" in ctype:
                return Part(VIDEO, ts, data)
            if "g711" in ctype or "audio" in ctype:
                return Part(AUDIO, ts, data)
            _LOGGER.debug("Ignoring part of type %s", ctype)

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            try:
                await asyncio.wait_for(self._writer.wait_closed(), 2)
            except Exception:  # noqa: BLE001
                pass
            self._writer = None


async def probe(
    host: str,
    username: str,
    password: str,
    ssl_context: ssl.SSLContext,
    port: int = PORT,
    timeout: float = 15,
) -> str:
    """Find the working auth mode by opening the stream and reading video.

    Returns the auth mode. Raises KasaAuthError or KasaStreamError.
    """
    last: Exception | None = None
    for mode in AUTH_MODES:
        stream = KasaStream(host, username, password, mode, ssl_context, port=port)
        try:
            await stream.open(timeout)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                part = await asyncio.wait_for(stream.read_part(), timeout)
                if part.kind == VIDEO:
                    return mode
            raise KasaStreamError("stream opened but no video arrived")
        except KasaAuthError as err:
            last = err
            continue
        finally:
            await stream.close()
    raise last or KasaAuthError("rejected")
