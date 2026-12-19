#!/usr/bin/env python3
"""Hasen über den offiziellen PNG-Bulk-Upload (Referenzformat der iDotMatrix-App).

Payload pro Chunk:  [total_len(int16), 0, 0, opt(0/2), png_len(int32), chunk]
Ohne Command-Header, ohne CRC.

Start: .venv/bin/python tools/rabbit_png.py
"""

from __future__ import annotations

import asyncio
import datetime
import io
import struct

from bleak import BleakClient, BleakScanner
from PIL import Image

SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

WIDTH, HEIGHT = 16, 16
ACKS = 0

RABBIT = [
    "................",
    "....PP....PP....",
    "....PP....PP....",
    "....PP....PP....",
    "....PP....PP....",
    "....PP....PP....",
    "....PP....PP....",
    "...WWWWWWWWWW...",
    "...WWWWWWWWWW...",
    "...W.EWWWW.EW...",
    "...WWWWWWWWWW...",
    "...WWWWPPWWWW...",
    "...WWWWWWWWWW...",
    "....WW....WW....",
    "................",
    "................",
]

COLORS = {
    ".": (0, 0, 0),
    "W": (255, 255, 255),
    "P": (255, 80, 160),
    "E": (40, 40, 40),
}


def now() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


def packet(opcode: int, data: bytes = b"") -> bytes:
    total = 4 + len(data)
    return bytes([total & 0xFF, (total >> 8) & 0xFF, opcode & 0xFF, (opcode >> 8) & 0xFF]) + bytes(data)


def rabbit_png() -> bytes:
    img = Image.new("RGB", (WIDTH, HEIGHT))
    for y, row in enumerate(RABBIT):
        for x, ch in enumerate(row):
            img.putpixel((x, y), COLORS[ch])
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def png_payload(png: bytes) -> list[bytes]:
    chunks = [png[i : i + 4096] for i in range(0, len(png), 4096)]
    total = len(png) + len(chunks)
    out = []
    for i, chunk in enumerate(chunks):
        head = struct.pack("<h", total) + bytes([0, 0, 2 if i else 0]) + struct.pack("<I", len(png))
        out.append(head + chunk)
    return out


def _connected(client) -> bool:
    value = client.is_connected
    return bool(value()) if callable(value) else bool(value)


async def connect():
    for _ in range(40):
        ads = await BleakScanner.discover(timeout=8.0, return_adv=True)
        for addr, val in ads.items():
            device, adv = val if isinstance(val, tuple) else (val, val)
            name = (getattr(device, "name", "") or "").lower()
            uuids = [u.lower() for u in adv.service_uuids]
            if name.startswith("idm") or SERVICE_UUID in uuids:
                print(f"{now()}  gefunden: {addr} ({name}) rssi={adv.rssi}")
                client = BleakClient(addr, timeout=20.0)
                await client.connect()
                wc = nc = None
                for service in client.services:
                    for char in service.characteristics:
                        if char.uuid.lower() == WRITE_UUID:
                            wc = char
                        elif char.uuid.lower() == NOTIFY_UUID:
                            nc = char
                if wc is None:
                    raise RuntimeError("fa02 fehlt")

                def on_notify(_h, data):
                    global ACKS
                    ACKS += 1
                    print(f"{now()}    ACK {bytes(data).hex()}")

                if nc:
                    try:
                        await client.start_notify(nc, on_notify)
                    except Exception:
                        pass
                return client, wc
        print(f"{now()}  Gerät nicht sichtbar – Power-Knopf drücken …")
        await asyncio.sleep(5.0)
    raise RuntimeError("Gerät nicht erreichbar")


async def main() -> None:
    client, wc = await connect()

    async def send(data: bytes) -> bool:
        try:
            await client.write_gatt_char(wc, data, response=False)
            return True
        except Exception as err:
            print(f"{now()}  Schreibfehler: {err}")
            return False

    t = datetime.datetime.now()
    await send(packet(0x8001, bytes([t.year % 100, t.month, t.day, t.weekday() + 1, t.hour, t.minute, t.second])))
    await send(packet(0x0107, bytes([1])))
    await send(packet(0x8004, bytes([100])))
    await asyncio.sleep(0.5)

    # Bild-Modus (DIY) aktivieren
    await send(packet(0x0104, bytes([1])))
    await asyncio.sleep(0.5)

    png = rabbit_png()
    payload = png_payload(png)
    maxw = wc.max_write_without_response_size
    print(f"{now()}  PNG {len(png)} Bytes, {len(payload)} Payload-Chunks, max_write={maxw}")

    for i, part in enumerate(payload):
        for j in range(0, len(part), maxw):
            ok = await send(part[j : j + maxw])
            if not ok:
                print(f"{now()}  ⚠ Chunk {i} Block {j // maxw} fehlgeschlagen")
            await asyncio.sleep(0.02)
    print(f"{now()}  Hasen-PNG gesendet – jetzt Display beobachten (60 s)")
    await asyncio.sleep(60.0)

    # Wiederholung, falls der erste Push nicht ankam
    print(f"{now()}  Wiederhole Upload …")
    for part in payload:
        for j in range(0, len(part), maxw):
            await send(part[j : j + maxw])
            await asyncio.sleep(0.02)
    await asyncio.sleep(60.0)

    try:
        await client.disconnect()
    except Exception:
        pass
    print(f"{now()}  Fertig ✔ ({ACKS} ACKs)")


if __name__ == "__main__":
    asyncio.run(main())
