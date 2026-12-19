#!/usr/bin/env python3
"""Hasen-Test, Version 2: alle Pixel mit response=True (bestaetigte Writes).

Der Halften-Test zeigte, dass Pixelwrites funktionieren, wenn sie langsam
genug gesendet werden. Hier wird jeder Pixel mit ATT-Response gesendet,
also verlustfrei.

Ablauf:
  1) Voll GELB (bekannter funktionierender Vollfarben-Befehl)  -> Beweis, dass Writes ankommen
  2) PHASE A: Hase roh (x=Spalte, y=Zeile), 60 s
  3) PHASE B: Hase rot90 (dx=15-y, dy=x), 60 s

Start: .venv/bin/python tools/rabbit_test_v2.py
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


def pixel(rgb, dx: int, dy: int) -> bytes:
    r, g, b = (int(c) & 0xFF for c in rgb)
    return packet(0x0105, bytes([0, r, g, b, dx & 0xFF, dy & 0xFF]))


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

                if nc:
                    try:
                        await client.start_notify(nc, on_notify)
                    except Exception:
                        pass
                return client, wc
        print(f"{now()}  Gert nicht sichtbar - Power-Knopf druecken ...")
        await asyncio.sleep(5.0)
    raise RuntimeError("Gerat nicht erreichbar")


async def send(client, wc, data: bytes, response: bool = False) -> bool:
    try:
        await client.write_gatt_char(wc, data, response=response)
        return True
    except Exception as err:
        print(f"{now()}  Schreibfehler: {err}")
        return False


async def send_rabbit(client, wc, rot90: bool) -> int:
    n = 0
    for y, row in enumerate(RABBIT):
        for x, ch in enumerate(row):
            dx, dy = (HEIGHT - 1 - y, x) if rot90 else (x, y)
            if await send(client, wc, pixel(COLORS[ch], dx, dy), response=True):
                n += 1
        await asyncio.sleep(0.02)
    return n


async def main() -> None:
    client, wc = await connect()

    t = datetime.datetime.now()
    await send(client, wc, packet(0x8001, bytes([t.year % 100, t.month, t.day, t.weekday() + 1, t.hour, t.minute, t.second])))
    await send(client, wc, packet(0x0107, bytes([1])), response=True)
    await send(client, wc, packet(0x0104, bytes([1])), response=True)
    await send(client, wc, packet(0x8004, bytes([100])), response=True)

    print(f"{now()}  1) TEST: Voll GELB (Vollfarben-Befehl 0x0202) - 20 s")
    await send(client, wc, packet(0x0202, bytes([255, 255, 0])), response=True)
    await asyncio.sleep(20.0)

    print(f"{now()}  2) PHASE A: Hase roh (x=Spalte, y=Zeile) - 60 s, FOTO!")
    n = await send_rabbit(client, wc, rot90=False)
    print(f"{now()}    {n}/256 Pixel bestaetigt")
    await asyncio.sleep(60.0)

    print(f"{now()}  3) PHASE B: Hase rot90 (dx=15-y, dy=x) - 60 s, FOTO!")
    n = await send_rabbit(client, wc, rot90=True)
    print(f"{now()}    {n}/256 Pixel bestaetigt")
    await asyncio.sleep(60.0)

    try:
        await client.disconnect()
    except Exception:
        pass
    print(f"{now()}  Fertig ({ACKS} device-ACKs)")


if __name__ == "__main__":
    asyncio.run(main())
