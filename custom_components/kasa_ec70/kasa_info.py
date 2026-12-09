"""Optional: Wi-Fi signal and MAC address over the Kasa smart-home protocol.

Many Kasa devices answer ``get_sysinfo`` on TCP port 9999 (the old Kasa
protocol, no login). Not every Kasa camera does; when the EC70 doesn't
answer, the Wi-Fi sensor simply isn't created.
"""

from __future__ import annotations

import asyncio
import json
import logging
import struct
from typing import Any

_LOGGER = logging.getLogger(__name__)
PORT = 9999


def encrypt(text: str) -> bytes:
    key = 171
    out = bytearray()
    for byte in text.encode():
        key ^= byte
        out.append(key)
    return struct.pack(">I", len(out)) + bytes(out)


def decrypt(data: bytes) -> str:
    key = 171
    out = bytearray()
    for byte in data:
        out.append(key ^ byte)
        key = byte
    return out.decode(errors="replace")


async def get_sysinfo(host: str, port: int = PORT, timeout: float = 3) -> dict[str, Any] | None:
    """The device's sysinfo, or None if it doesn't answer."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return None
    try:
        writer.write(encrypt(json.dumps({"system": {"get_sysinfo": {}}})))
        await writer.drain()
        header = await asyncio.wait_for(reader.readexactly(4), timeout)
        length = struct.unpack(">I", header)[0]
        if length > 65536:
            return None
        body = await asyncio.wait_for(reader.readexactly(length), timeout)
        data = json.loads(decrypt(body))
        info = data.get("system", {}).get("get_sysinfo")
        return info if isinstance(info, dict) else None
    except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, ValueError) as err:
        _LOGGER.debug("No Kasa sysinfo from %s: %s", host, err)
        return None
    finally:
        writer.close()


def rssi_of(info: dict[str, Any] | None) -> int | None:
    if not info:
        return None
    for key in ("rssi", "signal_level"):
        value = info.get(key)
        if isinstance(value, (int, float)) and value < 0:
            return int(value)
    return None


def mac_of(info: dict[str, Any] | None) -> str | None:
    if not info:
        return None
    for key in ("mac", "mic_mac", "ethernet_mac"):
        value = info.get(key)
        if isinstance(value, str) and len(value.replace(":", "").replace("-", "")) == 12:
            raw = value.replace(":", "").replace("-", "").lower()
            return ":".join(raw[i:i + 2] for i in range(0, 12, 2))
    return None
