#!/usr/bin/env python3
"""Decisiver Koordinaten-Test.

Schritt 2: 4 Einzel-Pixel an asymmetrischen Positionen
  (2,0) ROT   -> erwartet: oben, 3. Spalte von links
  (0,2) GRUEN -> erwartet: links, 3. Reihe von oben
  (13,15) BLAU  -> unten, 2. Spalte von rechts
  (15,13) GELB  -> rechts, 3. Reihe von unten

Schritt 3: linke Hlfte ROT, rechte Hlfte BLAU
  Wenn das Ergebnis eine Hlfte oben/unten statt links/rechts ist,
  vertauscht das Gert X und Y.

Bitte whrend Schritt 3 ein Foto machen.
"""

from __future__ import annotations

import asyncio
import datetime

from bleak import BleakClient, BleakScanner

SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

WIDTH, HEIGHT = 16, 16
ACKS = 0

MARKS = [
    ((2, 0), (255, 0, 0)),
    ((0, 2), (0, 255, 0)),
    ((13, 15), (0, 0, 255)),
    ((15, 13), (255, 255, 0)),
]


def now() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


def packet(opcode: int, data: bytes = b"") -> bytes:
    total = 4 + len(data)
    return bytes([total & 0xFF, (total >> 8) & 0xFF, opcode & 0xFF, (opcode >> 8) & 0xFF]) + bytes(data)


def pixel(rgb, x: int, y: int) -> bytes:
    r, g, b = (int(c) & 0xFF for c in rgb)
    return packet(0x0105, bytes([0, r, g, b, x & 0xFF, y & 0xFF]))


def _connected(client) -> bool:
    value = client.is_connected
    return bool(value()) if callable(value) else bool(value)


async def main() -> None:
    addr = name = None
    for _ in range(40):
        ads = await BleakScanner.discover(timeout=8.0, return_adv=True)
        for a, val in ads.items():
            device, adv = val if isinstance(val, tuple) else (val, val)
            nm = (getattr(device, "name", "") or "").lower()
            uuids = [u.lower() for u in adv.service_uuids]
            if nm.startswith("idm") or SERVICE_UUID in uuids:
                addr, name = a, nm
                break
        if addr:
            break
        print(f"{now()}  Gert nicht sichtbar – Power-Knopf drcken …")
        await asyncio.sleep(5.0)
    if addr is None:
        print(f"{now()}  Kein Gert gefunden")
        return
    print(f"{now()}  gefunden: {addr} ({name})")

    client = BleakClient(addr, timeout=20.0)
    await client.connect()
    wc = nc = None
    for service in client.services:
        for char in service.characteristics:
            if char.uuid.lower() == WRITE_UUID:
                wc = char
            elif char.uuid.lower() == NOTIFY_UUID:
                nc = char

    def on_notify(_h, data):
        global ACKS
        ACKS += 1

    if nc:
        try:
            await client.start_notify(nc, on_notify)
        except Exception:
            pass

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
    await send(packet(0x0104, bytes([1])))
    await send(packet(0x8004, bytes([100])))

    print(f"{now()}  1) alles schwarz")
    for y in range(HEIGHT):
        for x in range(WIDTH):
            await send(pixel((0, 0, 0), x, y))
        await asyncio.sleep(0.04)
    await asyncio.sleep(3.0)

    print(f"{now()}  2) 4 Einzel-Pixel (30 s)")
    for (x, y), rgb in MARKS:
        await send(pixel(rgb, x, y))
        await asyncio.sleep(0.05)
    await asyncio.sleep(30.0)

    print(f"{now()}  3) LINKS=ROT, RECHTS=BLAU (60 s) – jetzt Fotos machen!")
    n = 0
    for y in range(HEIGHT):
        for x in range(WIDTH):
            rgb = (255, 0, 0) if x < 8 else (0, 0, 255)
            if await send(pixel(rgb, x, y)):
                n += 1
            await asyncio.sleep(0.01)
    print(f"{now()}    {n}/256 gesendet")
    await asyncio.sleep(60.0)

    try:
        await client.disconnect()
    except Exception:
        pass
    print(f"{now()}  Fertig ({ACKS} ACKs)")


if __name__ == "__main__":
    asyncio.run(main())
