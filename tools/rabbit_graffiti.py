#!/usr/bin/env python3
"""Hasen-Test mit Freeze + Graffiti (kein PNG-Upload).

Ablauf:
  1) Freeze-Befehl (0x0003)  -> stoppt die Effekt-Animation
  2) DIY-Modus (0x0104 [1])
  3) Voll ROT per Graffiti (sichtbarer Beweisschritt, 15 s)
  4) Hasen-Muster pixelweise (7 ms Abstand)
  5) Verbindung 60 s halten, damit nichts zurückfällt

Start: .venv/bin/python tools/rabbit_graffiti.py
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
    "E": (40, 40, 40),
}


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

                def on_notify(_h, data):
                    global ACKS
                    ACKS += 1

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

    print(f"{now()}  1) Freeze (Animation stoppen)")
    await send(packet(0x0003, b""))
    await asyncio.sleep(1.0)
    await send(packet(0x0104, bytes([1])))
    await asyncio.sleep(0.5)

    print(f"{now()}  2) TEST: alles GELB (15 s) – wenn das erscheint, wirkt Graffiti")
    for y in range(HEIGHT):
        for x in range(WIDTH):
            await send(pixel((255, 255, 0), x, y))
        await asyncio.sleep(0.02)
    await asyncio.sleep(15.0)

    print(f"{now()}  3) Hasen-Muster (20 s) – FOTO machen!")
    n = 0
    for y, row in enumerate(RABBIT):
        for x, ch in enumerate(row):
            if await send(pixel(COLORS[ch], x, y)):
                n += 1
            await asyncio.sleep(0.007)
    print(f"{now()}    {n}/256 gesendet")
    await asyncio.sleep(20.0)

    print(f"{now()}  4) Hasen nochmal (Verbindung保持, 60 s)")
    for y, row in enumerate(RABBIT):
        for x, ch in enumerate(row):
            await send(pixel(COLORS[ch], x, y))
        await asyncio.sleep(0.02)
    await asyncio.sleep(60.0)

    try:
        await client.disconnect()
    except Exception:
        pass
    print(f"{now()}  Fertig ✔ ({ACKS} ACKs)")


if __name__ == "__main__":
    asyncio.run(main())
