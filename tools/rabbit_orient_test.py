#!/usr/bin/env python3
"""Entscheidender Hasen-Test mit zwei Orientierungen.

Phase A: Hase in "rohen" Geratekoordinaten (x = Spalte, y = Zeile)
Phase B: Hase um 90 Grad vor-rotiert (device = (15-y, x))

Bitte wahrend Phase A und Phase B aufs Display schauen (bzw. Fotos machen).
Die Phase, in der der Hase aufrecht steht, entscheidet das Mapping.

Start: .venv/bin/python tools/rabbit_orient_test.py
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


def coords_raw(x: int, y: int) -> tuple[int, int]:
    return x, y


def coords_rot90(x: int, y: int) -> tuple[int, int]:
    # Mapping rot90: Geratekoordinaten (dx, dy) = (height-1-y, x)
    return (HEIGHT - 1 - y, x)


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


async def send_rabbit(client, wc, coord_fn, label: str, hold: float) -> None:
    print(f"{now()}  {label} - jetzt aufs Display schauen ({int(hold)} s)")
    n = 0
    for _ in range(2):  # zweimal senden, gegen Paketverluste
        for y, row in enumerate(RABBIT):
            for x, ch in enumerate(row):
                dx, dy = coord_fn(x, y)
                if await client.write_gatt_char(wc, pixel(COLORS[ch], dx, dy), response=False):
                    n += 1
                await asyncio.sleep(0.008)
        print(f"{now()}    {n} Pixel gesendet")
    await asyncio.sleep(hold)


async def main() -> None:
    client, wc = await connect()

    t = datetime.datetime.now()
    await client.write_gatt_char(wc, packet(0x8001, bytes([t.year % 100, t.month, t.day, t.weekday() + 1, t.hour, t.minute, t.second])), response=False)
    await client.write_gatt_char(wc, packet(0x0107, bytes([1])), response=False)
    await client.write_gatt_char(wc, packet(0x0003, b""), response=False)  # freeze
    await client.write_gatt_char(wc, packet(0x0104, bytes([1])), response=False)  # DIY
    await client.write_gatt_char(wc, packet(0x8004, bytes([100])), response=False)
    await asyncio.sleep(1.0)

    # Alles schwarz, damit beide Phasen sauber starten
    for y in range(HEIGHT):
        for x in range(WIDTH):
            await client.write_gatt_char(wc, pixel((0, 0, 0), x, y), response=False)
        await asyncio.sleep(0.01)
    await asyncio.sleep(3.0)

    print(f"{now()}  === PHASE A: Hase roh (x=Spalte, y=Zeile) ===")
    await send_rabbit(client, wc, coords_raw, "PHASE A", 60.0)

    print(f"{now()}  === PHASE B: Hase rot90 (dx=15-y, dy=x) ===")
    await send_rabbit(client, wc, coords_rot90, "PHASE B", 60.0)

    try:
        await client.disconnect()
    except Exception:
        pass
    print(f"{now()}  Fertig ({ACKS} ACKs)")


if __name__ == "__main__":
    asyncio.run(main())
