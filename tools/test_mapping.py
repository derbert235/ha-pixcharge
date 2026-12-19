#!/usr/bin/env python3
"""Decisiver Test: Koordinaten-Mapping + Paketverluste.

Schritte (jeweils lange sichtbar, langsames Sende-Tempo 10 ms/Pixel):

  1) Alles schwarz          (Neutralisieren)
  2) vier Ecken:            (0,0)=ROT   (15,0)=GRUEN
                            (0,15)=BLAU (15,15)=GELB
     -> Foto schicken: welche Farbe ist in welcher Ecke?
  3) linke Hlfte ROT / rechte Hlfte BLAU
  4) obere Halfte GRUEN / untere Halfte GELB
  5) Mittel-Block 2x2 WEISS (Zeilen/Spalten 7..8)
  6) diagonale Linie von (0,0) nach (15,15) WEISS
"""

from __future__ import annotations

import asyncio
import datetime

from bleak import BleakClient, BleakScanner

SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

WIDTH, HEIGHT = 16, 16
HOLD = 20.0
GAP = 0.01  # 10 ms pro Pixel -> weniger Paketverluste

ACKS = 0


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

                    if nc:
                        try:
                            await client.start_notify(nc, on_notify)
                        except Exception:
                            pass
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

    async def matrix(self, m) -> None:
        n = 0
        for y in range(HEIGHT):
            for x in range(WIDTH):
                if await self.send(pixel(m[y][x], x, y)):
                    n += 1
                await asyncio.sleep(GAP)
            if y % 4 == 3:
                await asyncio.sleep(0.15)  # kleine Pause, damit der Buffer leert
        print(f"{now()}    {n}/256 Pixel gesendet, {ACKS} ACKs gesamt")

    async def hold(self, seconds: float) -> None:
        end = asyncio.get_event_loop().time() + seconds
        while asyncio.get_event_loop().time() < end:
            await asyncio.sleep(1.0)
            await self.send(packet(0x0107, bytes([1])))


def black():
    return [[(0, 0, 0)] * WIDTH for _ in range(HEIGHT)]


async def main() -> None:
    s = Session()
    print("=" * 64)
    print(f"{now()}  Mapping-Test – jedes Muster 20 s")
    print("=" * 64)

    t = datetime.datetime.now()
    await s.send(packet(0x8001, bytes([t.year % 100, t.month, t.day, t.weekday() + 1, t.hour, t.minute, t.second])))
    await s.send(packet(0x0107, bytes([1])))
    await s.send(packet(0x0104, bytes([1])))
    await s.send(packet(0x8004, bytes([100])))

    print(f"\n{now()}  1) alles schwarz (Neutralisieren)")
    await s.matrix(black())
    await s.hold(5.0)

    print(f"{now()}  2) ECKEN: (0,0)=ROT (15,0)=GRUEN (0,15)=BLAU (15,15)=GELB  -> FOTO!")
    m = black()
    m[0][0] = (255, 0, 0)
    m[0][15] = (0, 255, 0)
    m[15][0] = (0, 0, 255)
    m[15][15] = (255, 255, 0)
    await s.matrix(m)
    await s.hold(HOLD)

    print(f"{now()}  3) linke Hälfte ROT, rechte Hälfte BLAU")
    m = black()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            m[y][x] = (255, 0, 0) if x < 8 else (0, 0, 255)
    await s.matrix(m)
    await s.hold(HOLD)

    print(f"{now()}  4) obere Hälfte GRÜN, untere Hälfte GELB")
    m = black()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            m[y][x] = (0, 255, 0) if y < 8 else (255, 255, 0)
    await s.matrix(m)
    await s.hold(HOLD)

    print(f"{now()}  5) Mittel-Block 2x2 WEISS (Zeilen/Spalten 7..8)")
    m = black()
    for y in (7, 8):
        for x in (7, 8):
            m[y][x] = (255, 255, 255)
    await s.matrix(m)
    await s.hold(HOLD)

    print(f"{now()}  6) weiße Diagonale (0,0) -> (15,15)")
    m = black()
    for i in range(WIDTH):
        m[i][i] = (255, 255, 255)
    await s.matrix(m)
    await s.hold(HOLD)

    print(f"{now()}  7) alles aus")
    await s.send(packet(0x0107, bytes([0])))

    try:
        if s.client:
            await s.client.disconnect()
    except Exception:
        pass
    print("=" * 64)
    print(f"{now()}  Fertig ✔")
    print("=" * 64)


if __name__ == "__main__":
    asyncio.run(main())
