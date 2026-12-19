#!/usr/bin/env python3
"""Hasen-Show: endgueltiges Mapping 'none' (x=Spalte, y=Zeile), live bestaetigt.

Ablauf: alles schwarz -> Hase (bestaetigte Pixel-Writes) -> 3 Minuten halten.

Start: .venv/bin/python tools/rabbit_show.py
"""

from __future__ import annotations

import asyncio
import datetime

from bleak import BleakClient, BleakScanner

SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

WIDTH, HEIGHT = 16, 16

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
    "E": (30, 30, 30),
}


def now() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


def packet(opcode: int, data: bytes = b"") -> bytes:
    total = 4 + len(data)
    return bytes([total & 0xFF, (total >> 8) & 0xFF, opcode & 0xFF, (opcode >> 8) & 0xFF]) + bytes(data)


def pixel(rgb, x: int, y: int) -> bytes:
    r, g, b = (int(c) & 0xFF for c in rgb)
    return packet(0x0105, bytes([0, r, g, b, x & 0xFF, y & 0xFF]))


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
                wc = None
                for service in client.services:
                    for char in service.characteristics:
                        if char.uuid.lower() == WRITE_UUID:
                            wc = char
                if wc is None:
                    raise RuntimeError("fa02 fehlt")
                return client, wc
        print(f"{now()}  Gert nicht sichtbar - Power-Knopf druecken ...")
        await asyncio.sleep(5.0)
    raise RuntimeError("Gerat nicht erreichbar")


async def main() -> None:
    client, wc = await connect()

    async def send(data: bytes, response: bool = False) -> bool:
        try:
            await client.write_gatt_char(wc, data, response=response)
            return True
        except Exception as err:
            print(f"{now()}  Schreibfehler: {err}")
            return False

    t = datetime.datetime.now()
    await send(packet(0x8001, bytes([t.year % 100, t.month, t.day, t.weekday() + 1, t.hour, t.minute, t.second])))
    await send(packet(0x0107, bytes([1])), response=True)
    await send(packet(0x0104, bytes([1])), response=True)
    await send(packet(0x8004, bytes([100])), response=True)

    print(f"{now()}  alles schwarz ...")
    for y in range(HEIGHT):
        for x in range(WIDTH):
            await send(pixel((0, 0, 0), x, y), response=True)
        await asyncio.sleep(0.02)

    print(f"{now()}  Hase wird gezeichnet (256 bestaetigte Pixel) - jetzt schauen!")
    n = 0
    for y, row in enumerate(RABBIT):
        for x, ch in enumerate(row):
            if await send(pixel(COLORS[ch], x, y), response=True):
                n += 1
        await asyncio.sleep(0.02)
    print(f"{now()}  {n}/256 Pixel bestaetigt - Muster bleibt 3 Minuten sichtbar")
    await asyncio.sleep(180.0)

    try:
        await client.disconnect()
    except Exception:
        pass
    print(f"{now()}  Fertig")


if __name__ == "__main__":
    asyncio.run(main())
