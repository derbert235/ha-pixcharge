#!/usr/bin/env python3
"""Hasen auf dem PixCharge PC-15-1C (16x16).

Nutzt denselben PNG-Bulk-Upload wie die Hersteller-App:
  - Modus-Befehl 0x0104 [1]  (DIY/Bild-Modus)
  - Pro 4096-Byte-Chunk:  [total_len(2), 0, 0, opt(0/2), png_len(4), chunk]
  - KEIN CRC, keine Command-Kopfzeile (raw Payload, wie in python3-idotmatrix-library)

Start: .venv/bin/python tools/show_rabbit.py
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

# Hasen-Pixelart (16x16):  . = aus, W = weiss, P = rosa, E = dunkle Augen
RABBIT = [
    "................",
    "....WP....PW....",
    "....WP....PW....",
    "....WP....PW....",
    "....WP....PW....",
    "....WP....PW....",
    "....WP....PW....",
    "...WWWWWWWWWW...",
    "...WWWWWWWWWW...",
    "...WW.WWWW.WW...",
    "...WWWWWWWWWW...",
    "...WWWWPPWWWW...",
    "...WWWWWWWWWW...",
    "....WW....WW....",
    "................",
    "................",
]

COLORS = {".": (0, 0, 0), "W": (255, 255, 255), "P": (255, 120, 180), "E": (30, 30, 30)}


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
    """Payload wie in der Referenz: pro Chunk [total,0,0,opt,len4] + chunk."""
    chunks = [png[i : i + 4096] for i in range(0, len(png), 4096)]
    total = len(png) + len(chunks)
    out = []
    for i, chunk in enumerate(chunks):
        head = struct.pack("<h", total) + bytes([0, 0, 2 if i > 0 else 0]) + struct.pack("<i", len(png))
        out.append(head + chunk)
    return out


def _connected(client) -> bool:
    value = client.is_connected
    return bool(value()) if callable(value) else bool(value)


async def find_device():
    for _ in range(40):
        ads = await BleakScanner.discover(timeout=8.0, return_adv=True)
        for addr, val in ads.items():
            device, adv = val if isinstance(val, tuple) else (val, val)
            name = (getattr(device, "name", "") or "").lower()
            uuids = [u.lower() for u in adv.service_uuids]
            if name.startswith("idm") or SERVICE_UUID in uuids:
                return addr, name, adv.rssi
        print(f"{now()}  Gerät nicht sichtbar – Power-Knopf drücken …")
        await asyncio.sleep(5.0)
    return None, None, None


async def main() -> None:
    addr, name, rssi = await find_device()
    if addr is None:
        print(f"{now()}  ⚠ Kein Gerät gefunden. Power-Knopf am PixCharge drücken und erneut starten.")
        return
    print(f"{now()}  gefunden: {addr} ({name}) rssi={rssi}")

    client = BleakClient(addr, timeout=20.0)
    await client.connect()
    write_char = notify_char = None
    for service in client.services:
        for char in service.characteristics:
            if char.uuid.lower() == WRITE_UUID:
                write_char = char
            elif char.uuid.lower() == NOTIFY_UUID:
                notify_char = char
    if write_char is None:
        raise SystemExit("fa02 fehlt")
    max_write = write_char.max_write_without_response_size

    def on_notify(_h, data):
        global ACKS
        ACKS += 1
        print(f"{now()}    ACK {bytes(data).hex()}")

    if notify_char:
        try:
            await client.start_notify(notify_char, on_notify)
        except Exception as err:
            print(f"{now()}  (notify: {err})")

    async def send(data: bytes) -> bool:
        try:
            await client.write_gatt_char(write_char, data, response=False)
            return True
        except Exception as err:
            print(f"{now()}  Schreibfehler: {err}")
            return False

    async def send_chunk(data: bytes) -> bool:
        ok = True
        for i in range(0, len(data), max_write):
            if not await send(data[i : i + max_write]):
                ok = False
            await asyncio.sleep(0.01)
        return ok

    t = datetime.datetime.now()
    await send(packet(0x8001, bytes([t.year % 100, t.month, t.day, t.weekday() + 1, t.hour, t.minute, t.second])))
    await send(packet(0x0107, bytes([1])))
    await send(packet(0x8004, bytes([100])))

    png = rabbit_png()
    payload = png_payload(png)
    print(f"{now()}  PNG: {len(png)} Bytes, {len(payload)} Chunks, max_write={max_write}")

    # 1) Bild-Modus aktivieren
    await send(packet(0x0104, bytes([1])))
    await asyncio.sleep(0.3)

    # 2) PNG-Chunks senden
    for i, chunk in enumerate(payload):
        ok = await send_chunk(chunk)
        print(f"{now()}    Chunk {i + 1}/{len(payload)} {'ok' if ok else 'FEHLER'}")

    print(f"{now()}  Hasen hochgeladen – 45 s beobachten, dann pixelweise Fallback …")
    await asyncio.sleep(45.0)

    # 3) Fallback: pixelweise Graffiti (korrektes Format [0,R,G,B,X,Y])
    print(f"{now()}  Fallback: pixelweise Zeichnen (256 Befehle)")
    n = 0
    for y, row in enumerate(RABBIT):
        for x, ch in enumerate(row):
            r, g, b = COLORS[ch]
            if await send(packet(0x0105, bytes([0, r, g, b, x, y]))):
                n += 1
            await asyncio.sleep(0.01)
        if y % 4 == 3:
            await asyncio.sleep(0.15)
    print(f"{now()}    {n}/256 Pixel gesendet ({ACKS} ACKs)")

    await asyncio.sleep(45.0)
    try:
        await client.disconnect()
    except Exception:
        pass
    print(f"{now()}  Fertig ✔")


if __name__ == "__main__":
    asyncio.run(main())
