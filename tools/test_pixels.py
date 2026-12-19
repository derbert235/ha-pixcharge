#!/usr/bin/env python3
"""Gezielter Pixel-Test mit dem KORREKTEN iDotMatrix-Graffiti-Format.

Befehl für ein Pixel:  [10, 0, 05, 01, 00, R, G, B, X, Y]
Vollfarbe-Modus:       [7, 0, 02, 02, R, G, B]

Sichtbare Abfolge (jeweils 8 s):
  1) VOLL ROT
  2) nur Pixel (0,0) GRUEN, Rest schwarz
  3) 4x4-Block BLAU in der Mitte
  4) WEISSER Rahmen (Rand 1 Pixel)
  5) Schachbrett gelb/schwarz
  6) alles aus
"""

from __future__ import annotations

import asyncio
import datetime

from bleak import BleakClient, BleakScanner

SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

CMD_POWER = 0x0107
CMD_DIY = 0x0104
CMD_SET_PIXEL = 0x0105
CMD_FULLCOLOR = 0x0202
CMD_BRIGHTNESS = 0x8004
CMD_SET_TIME = 0x8001

WIDTH, HEIGHT = 16, 16
HOLD = 8.0


def now() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


def packet(opcode: int, data: bytes) -> bytes:
    total = 4 + len(data)
    return bytes([total & 0xFF, (total >> 8) & 0xFF, opcode & 0xFF, (opcode >> 8) & 0xFF]) + bytes(data)


def pixel_packet(r: int, g: int, b: int, x: int, y: int) -> bytes:
    return packet(CMD_SET_PIXEL, bytes([0, r & 0xFF, g & 0xFF, b & 0xFF, x & 0xFF, y & 0xFF]))


def _connected(client) -> bool:
    value = client.is_connected
    return bool(value()) if callable(value) else bool(value)


class Session:
    def __init__(self) -> None:
        self.client: BleakClient | None = None
        self.write_char = None

    async def ensure(self) -> None:
        if self.client and _connected(self.client):
            return
        for _ in range(60):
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

                    def on_notify(_handle, data):
                        print(f"{now()}    ACK {bytes(data).hex()}")

                    if nc:
                        try:
                            await client.start_notify(nc, on_notify)
                        except Exception as err:
                            print(f"{now()}  (notify: {err})")
                    self.client = client
                    self.write_char = wc
                    print(f"{now()}  verbunden ✔")
                    return
            print(f"{now()}  Gerät nicht sichtbar – Power-Knopf drücken …")
            await asyncio.sleep(5.0)
        raise RuntimeError("Gerät nicht erreichbar")

    async def send(self, data: bytes) -> None:
        for attempt in range(3):
            try:
                await self.ensure()
                await self.client.write_gatt_char(self.write_char, data, response=False)
                return
            except Exception as err:
                print(f"{now()}  Schreibfehler ({err}) – Reconnect {attempt + 1}")
                try:
                    if self.client:
                        await self.client.disconnect()
                except Exception:
                    pass
                self.client = None
                self.write_char = None
                await asyncio.sleep(3.0)
        raise RuntimeError("Senden fehlgeschlagen")

    async def pixel(self, x: int, y: int, rgb) -> None:
        await self.send(pixel_packet(*rgb, x, y))

    async def matrix(self, m) -> None:
        for y in range(HEIGHT):
            for x in range(WIDTH):
                await self.pixel(x, y, m[y][x])
            await asyncio.sleep(0.03)

    async def keep_awake(self, seconds: float) -> None:
        end = asyncio.get_event_loop().time() + seconds
        while asyncio.get_event_loop().time() < end:
            await asyncio.sleep(1.0)
            try:
                await self.send(packet(CMD_POWER, bytes([1])))
            except Exception:
                pass


async def main() -> None:
    s = Session()
    print("=" * 62)
    print(f"{now()}  PixCharge Pixel-Test (korrigiertes Format)")
    print("=" * 62)

    t = datetime.datetime.now()
    await s.send(packet(CMD_SET_TIME, bytes([t.year % 100, t.month, t.day, t.weekday() + 1, t.hour, t.minute, t.second])))
    await s.send(packet(CMD_POWER, bytes([1])))
    await s.send(packet(CMD_DIY, bytes([1])))
    await s.send(packet(CMD_BRIGHTNESS, bytes([100])))

    print(f"{now()}  1) VOLL ROT (8 s)")
    await s.matrix([[(255, 0, 0)] * WIDTH for _ in range(HEIGHT)])
    await s.keep_awake(HOLD)

    print(f"{now()}  2) nur (0,0) GRUEN (8 s)")
    await s.matrix([[(0, 0, 0)] * WIDTH for _ in range(HEIGHT)])
    await s.pixel(0, 0, (0, 255, 0))
    await s.keep_awake(HOLD)

    print(f"{now()}  3) 4x4-Block BLAU (6..9, 6..9) (8 s)")
    m = [[(0, 0, 0)] * WIDTH for _ in range(HEIGHT)]
    for y in range(6, 10):
        for x in range(6, 10):
            m[y][x] = (0, 0, 255)
    await s.matrix(m)
    await s.keep_awake(HOLD)

    print(f"{now()}  4) WEISSER RAND (8 s)")
    m = [[(0, 0, 0)] * WIDTH for _ in range(HEIGHT)]
    for x in range(WIDTH):
        m[0][x] = (255, 255, 255)
        m[HEIGHT - 1][x] = (255, 255, 255)
    for y in range(HEIGHT):
        m[y][0] = (255, 255, 255)
        m[y][WIDTH - 1] = (255, 255, 255)
    await s.matrix(m)
    await s.keep_awake(HOLD)

    print(f"{now()}  5) SCHACHBRETT gelb/schwarz (8 s)")
    m = [[(255, 255, 0) if (x + y) % 2 == 0 else (0, 0, 0) for x in range(WIDTH)] for y in range(HEIGHT)]
    await s.matrix(m)
    await s.keep_awake(HOLD)

    print(f"{now()}  6) alles aus")
    await s.matrix([[(0, 0, 0)] * WIDTH for _ in range(HEIGHT)])

    try:
        if s.client:
            await s.client.disconnect()
    except Exception:
        pass
    print(f"{now()}  Fertig ✔")


if __name__ == "__main__":
    asyncio.run(main())
