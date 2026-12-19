#!/usr/bin/env python3
"""Ausführlicher Sichtbarkeitstest am PixCharge PC-15-1C (iDotMatrix).

Jedes Muster bleibt 15 Sekunden sichtbar - bitte direkt aufs Display schauen.
Ablauf (gesamtdauer ca. 2,5 Minuten):

  A) Vollfarben-Modus ROT        (0x0202)  -> ganzes Display rot?
  B) Vollfarben-Modus GRUEN      (0x0202)
  C) DIY/Graffiti: alles ROT     (0x0105 x 256)
  D) DIY: 8x8-GELB-Block (4..11) auf schwarz
  E) DIY: SCHACHBRETT rot/schwarz
  F) DIY: Rahmen WEISS, innen blau
  G) Regenbogen-Bild pixelweise
  H) PNG-Bulk-Upload (Experiment, 0x0002)
  I) alles aus
"""

from __future__ import annotations

import asyncio
import datetime
import io
import struct
import zlib

from bleak import BleakClient, BleakScanner
from PIL import Image

SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

WIDTH, HEIGHT = 16, 16
HOLD = 20.0
ACKS = 0


def now() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


def packet(opcode: int, data: bytes = b"") -> bytes:
    total = 4 + len(data)
    return (
        bytes([total & 0xFF, (total >> 8) & 0xFF, opcode & 0xFF, (opcode >> 8) & 0xFF])
        + bytes(data)
    )


def pixel(rgb, x: int, y: int) -> bytes:
    r, g, b = (int(c) & 0xFF for c in rgb)
    return packet(0x0105, bytes([0, r, g, b, x & 0xFF, y & 0xFF]))


def fullscreen(rgb) -> bytes:
    r, g, b = (int(c) & 0xFF for c in rgb)
    return packet(0x0202, bytes([r, g, b]))


def png_payload(png: bytes) -> bytes:
    """Bulk-Image-Transport wie in der Hersteller-App (4096-Byte-Chunks, CRC32)."""
    chunks = [png[i : i + 4096] for i in range(0, len(png), 4096)]
    out = bytearray()
    for i, chunk in enumerate(chunks):
        opt = 0 if i == 0 else 2
        out += struct.pack("<H", len(png) + len(chunks))
        out += bytes([0, 0, opt])
        out += struct.pack("<I", len(png))
        out += zlib.crc32(chunk).to_bytes(4, "little")
        out += chunk
    return bytes(out)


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

    async def send_many(self, frames: list[bytes], gap: float = 0.004) -> None:
        for frame in frames:
            await self.send(frame)
            await asyncio.sleep(gap)

    async def hold(self, seconds: float) -> None:
        end = asyncio.get_event_loop().time() + seconds
        while asyncio.get_event_loop().time() < end:
            await asyncio.sleep(1.0)
            await self.send(packet(0x0107, bytes([1])))

    async def matrix(self, m) -> None:
        frames = [pixel(m[y][x], x, y) for y in range(HEIGHT) for x in range(WIDTH)]
        await self.send_many(frames)


def black():
    return [[(0, 0, 0)] * WIDTH for _ in range(HEIGHT)]


async def main() -> None:
    s = Session()
    print("=" * 64)
    print(f"{now()}  PixCharge Sichtbarkeitstest – jedes Muster 15 s")
    print("=" * 64)

    t = datetime.datetime.now()
    await s.send(packet(0x8001, bytes([t.year % 100, t.month, t.day, t.weekday() + 1, t.hour, t.minute, t.second])))
    await s.send(packet(0x0107, bytes([1])))
    await s.send(packet(0x8004, bytes([100])))

    print(f"\n{now()}  A) VOLLFARBEN ROT     (1 Befehl 0x0202)")
    await s.send(fullscreen((255, 0, 0)))
    await s.hold(HOLD)

    print(f"{now()}  B) VOLLFARBEN GRUEN")
    await s.send(fullscreen((0, 255, 0)))
    await s.hold(HOLD)

    print(f"{now()}  C) DIY: alles ROT     (256 Pixelbefehle)")
    await s.send(packet(0x0104, bytes([1])))
    await s.matrix([[(255, 0, 0)] * WIDTH for _ in range(HEIGHT)])
    await s.hold(HOLD)

    print(f"{now()}  D) DIY: gelber 8x8-Block (Spalten/Zeilen 4..11) auf schwarz")
    m = black()
    for y in range(4, 12):
        for x in range(4, 12):
            m[y][x] = (255, 255, 0)
    await s.matrix(m)
    await s.hold(HOLD)

    print(f"{now()}  E) DIY: SCHACHBRETT rot/schwarz")
    m = [[(255, 0, 0) if (x + y) % 2 == 0 else (0, 0, 0) for x in range(WIDTH)] for y in range(HEIGHT)]
    await s.matrix(m)
    await s.hold(HOLD)

    print(f"{now()}  F) DIY: weisser Rahmen, innen blau")
    m = black()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            m[y][x] = (255, 255, 255) if y in (0, HEIGHT - 1) or x in (0, WIDTH - 1) else (0, 0, 255)
    await s.matrix(m)
    await s.hold(HOLD)

    print(f"{now()}  G) Regenbogen (pixelweise, 256 Befehle)")
    m = [[(255 * x // 15, 255 * y // 15, 128) for x in range(WIDTH)] for y in range(HEIGHT)]
    await s.matrix(m)
    await s.hold(HOLD)

    print(f"{now()}  H) PNG-Bulk-Upload (Experiment – erscheint ein Regenbogen?)")
    img = Image.new("RGB", (WIDTH, HEIGHT))
    for y in range(HEIGHT):
        for x in range(WIDTH):
            img.putpixel((x, y), (255 * x // 15, 255 * y // 15, 128))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    payload = png_payload(buf.getvalue())
    print(f"{now()}    Payload {len(payload)} Bytes in {(len(payload) + 4095) // 4096} Chunks")
    for i in range(0, len(payload), 4096):
        ok = await s.send(payload[i : i + 4096])
        if not ok:
            print(f"{now()}    ⚠ Chunk {i // 4096} fehlgeschlagen")
        await asyncio.sleep(0.05)
    await s.hold(HOLD)

    print(f"{now()}  I) alles aus")
    await s.send(packet(0x0107, bytes([0])))

    try:
        if s.client:
            await s.client.disconnect()
    except Exception:
        pass
    print("=" * 64)
    print(f"{now()}  Fertig ✔  ({ACKS} ACKs)")
    print("=" * 64)


if __name__ == "__main__":
    asyncio.run(main())
