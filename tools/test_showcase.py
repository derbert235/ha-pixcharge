#!/usr/bin/env python3
"""Langer Live-Test mit dem KORREKTEN iDotMatrix-Graffiti-Format.

Pixel:  [10, 0, 05, 01, 00, R, G, B, X, Y]
Dauer: ca. 3 Minuten, jedes Muster 12 s sichtbar.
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
CMD_UPSIDE_DOWN = 0x8006

WIDTH, HEIGHT = 16, 16
HOLD = 12.0
ACKS = 0


def now() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


def packet(opcode: int, data: bytes) -> bytes:
    total = 4 + len(data)
    return bytes([total & 0xFF, (total >> 8) & 0xFF, opcode & 0xFF, (opcode >> 8) & 0xFF]) + bytes(data)


def pixel_packet(rgb, x: int, y: int) -> bytes:
    r, g, b = (int(c) & 0xFF for c in rgb)
    return packet(CMD_SET_PIXEL, bytes([0, r, g, b, x & 0xFF, y & 0xFF]))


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
        for _ in range(80):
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
                        global ACKS
                        ACKS += 1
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

    async def send(self, data: bytes) -> bool:
        for attempt in range(3):
            try:
                await self.ensure()
                await self.client.write_gatt_char(self.write_char, data, response=False)
                return True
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
        print(f"{now()}  ⚠ Befehl nicht gesendet")
        return False

    async def pixel(self, x: int, y: int, rgb) -> None:
        await self.send(pixel_packet(rgb, x, y))

    async def matrix(self, m) -> None:
        for y in range(HEIGHT):
            for x in range(WIDTH):
                await self.pixel(x, y, m[y][x])
            await asyncio.sleep(0.03)

    async def fill(self, rgb) -> None:
        await self.matrix([[(rgb[0] % 256, rgb[1] % 256, rgb[2] % 256)] * WIDTH for _ in range(HEIGHT)])

    async def keep_awake(self, seconds: float) -> None:
        end = asyncio.get_event_loop().time() + seconds
        while asyncio.get_event_loop().time() < end:
            await asyncio.sleep(1.0)
            try:
                await self.send(packet(CMD_POWER, bytes([1])))
            except Exception:
                pass


def black():
    return [[(0, 0, 0)] * WIDTH for _ in range(HEIGHT)]


async def main() -> None:
    s = Session()
    print("=" * 62)
    print(f"{now()}  PixCharge Live-Test – korrektes Pixel-Format (~3 Min)")
    print("=" * 62)

    t = datetime.datetime.now()
    await s.send(packet(CMD_SET_TIME, bytes([t.year % 100, t.month, t.day, t.weekday() + 1, t.hour, t.minute, t.second])))
    await s.send(packet(CMD_POWER, bytes([1])))
    await s.send(packet(CMD_DIY, bytes([1])))
    await s.send(packet(CMD_BRIGHTNESS, bytes([100])))

    print(f"{now()}  1) VOLL ROT           (12 s)")
    await s.fill((255, 0, 0))
    await s.keep_awake(HOLD)

    print(f"{now()}  2) VOLL GRUEN         (12 s)")
    await s.fill((0, 255, 0))
    await s.keep_awake(HOLD)

    print(f"{now()}  3) VOLL BLAU          (12 s)")
    await s.fill((0, 0, 255))
    await s.keep_awake(HOLD)

    print(f"{now()}  4) HELLIGKEIT 10 % (6 s) -> 50 % (6 s) -> 100 % (6 s)")
    await s.send(packet(CMD_BRIGHTNESS, bytes([10])))
    await s.keep_awake(6.0)
    await s.send(packet(CMD_BRIGHTNESS, bytes([50])))
    await s.keep_awake(6.0)
    await s.send(packet(CMD_BRIGHTNESS, bytes([100])))
    await s.keep_awake(6.0)

    print(f"{now()}  5) 4x4-BLOCK in der Mitte CYAN (12 s)")
    m = black()
    for y in range(6, 10):
        for x in range(6, 10):
            m[y][x] = (0, 255, 255)
    await s.matrix(m)
    await s.keep_awake(HOLD)

    print(f"{now()}  6) WEISSER RAHMEN (12 s)")
    m = black()
    for x in range(WIDTH):
        m[0][x] = (255, 255, 255)
        m[HEIGHT - 1][x] = (255, 255, 255)
    for y in range(HEIGHT):
        m[y][0] = (255, 255, 255)
        m[y][WIDTH - 1] = (255, 255, 255)
    await s.matrix(m)
    await s.keep_awake(HOLD)

    print(f"{now()}  7) HORIZONTALE 3-FARBEN-BANDEN rot/gelb/blau (12 s)")
    m = black()
    for y in range(HEIGHT):
        color = (255, 0, 0) if y < 6 else ((255, 255, 0) if y < 11 else (0, 0, 255))
        for x in range(WIDTH):
            m[y][x] = color
    await s.matrix(m)
    await s.keep_awake(HOLD)

    print(f"{now()}  8) DIAGONALE magenta (12 s)")
    m = black()
    for i in range(WIDTH):
        m[i][i] = (255, 0, 255)
    await s.matrix(m)
    await s.keep_awake(HOLD)

    print(f"{now()}  9) KLOPFEN: Herz an/aus, 6 x je 1,5 s")
    cells = {
        (4, 2), (5, 2), (10, 2), (11, 2),
        (3, 3), (6, 3), (9, 3), (12, 3),
        (2, 4), (7, 4), (8, 4), (13, 4),
        (2, 5), (3, 5), (4, 5), (5, 5), (6, 5), (7, 5), (8, 5), (9, 5), (10, 5), (11, 5), (12, 5), (13, 5),
        (3, 6), (4, 6), (5, 6), (6, 6), (7, 6), (8, 6), (9, 6), (10, 6), (11, 6), (12, 6),
        (4, 7), (5, 7), (6, 7), (7, 7), (8, 7), (9, 7), (10, 7), (11, 7),
        (5, 8), (6, 8), (7, 8), (8, 8), (9, 8), (10, 8),
        (6, 9), (7, 9), (8, 9), (9, 9),
        (7, 10), (8, 10),
    }
    for _ in range(6):
        m = black()
        for (x, y) in cells:
            m[y][x] = (255, 0, 0)
        await s.matrix(m)
        await asyncio.sleep(1.5)
        await s.matrix(black())
        await asyncio.sleep(1.5)

    print(f"{now()}  10) alles aus")
    await s.matrix(black())

    try:
        if s.client:
            await s.client.disconnect()
    except Exception:
        pass
    print("=" * 62)
    print(f"{now()}  Fertig ✔  ({ACKS} ACKs)")
    print("=" * 62)


if __name__ == "__main__":
    asyncio.run(main())
