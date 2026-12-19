#!/usr/bin/env python3
"""Robuste Live-Demo mit Auto-Reconnect.

Drücke den Power-Knopf am PixCharge, wenn das Script sucht.
Ablauf: Power ON, Helligkeit 100, matrix ROT, dimmen auf 30, wieder 100,
Einzel-Pixels (Mitte grün, Ecken blau/gelb), dann löschen.
"""

from __future__ import annotations

import asyncio
import datetime

from bleak import BleakClient, BleakScanner

SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

CMD_SET_TIME = 0x8001
CMD_POWER = 0x0107
CMD_DIY = 0x0104
CMD_SET_PIXEL = 0x0105
CMD_BRIGHTNESS = 0x8004

WIDTH, HEIGHT = 16, 16

def pixel_packet(rgb, x: int, y: int) -> bytes:
    """iDotMatrix-Graffiti: [0, R, G, B, X, Y] (führende 0 ist Pflicht)."""
    r, g, b = (int(c) & 0xFF for c in rgb)
    return bytes([0, r, g, b, x & 0xFF, y & 0xFF])



def _is_connected(client) -> bool:
    """bleak >= 3.0 exposes is_connected as a property, older versions as a method."""
    value = client.is_connected
    return bool(value()) if callable(value) else bool(value)


def command(opcode: int, data: bytes = b"") -> bytes:
    total = 4 + len(data)
    return bytes([total & 0xFF, (total >> 8) & 0xFF, opcode & 0xFF, (opcode >> 8) & 0xFF]) + bytes(data)


class Session:
    def __init__(self) -> None:
        self.client: BleakClient | None = None
        self.write_char = None
        self.address: str | None = None

    async def ensure(self) -> None:
        if self.client and _is_connected(self.client):
            return
        # Gerät suchen (Advertisements kommen nur, wenn das Display wach ist)
        for _ in range(30):
            ads = await BleakScanner.discover(timeout=6.0, return_adv=True)
            for addr, val in ads.items():
                device, adv = val if isinstance(val, tuple) else (val, val)
                name = (getattr(device, "name", "") or "").lower()
                if name.startswith("idm") or SERVICE_UUID in [u.lower() for u in adv.service_uuids]:
                    print(f"Gerät gefunden: {addr} ({name}) rssi={adv.rssi}")
                    self.address = addr
                    break
            if self.address:
                break
            print("... Gerät nicht sichtbar – Power-Knopf am PixCharge drücken")
            await asyncio.sleep(4.0)
        else:
            raise RuntimeError("Gerät nicht sichtbar")

        client = BleakClient(self.address, timeout=20.0)
        await client.connect()
        write_char = notify_char = None
        for service in client.services:
            for char in service.characteristics:
                if char.uuid.lower() == WRITE_UUID:
                    write_char = char
                elif char.uuid.lower() == NOTIFY_UUID:
                    notify_char = char
        if write_char is None:
            raise RuntimeError("fa02 fehlt")
        self.client = client
        self.write_char = write_char
        print("Verbunden ✔")

    async def send(self, opcode: int, data: bytes = b"") -> None:
        for attempt in range(3):
            try:
                await self.ensure()
                await self.client.write_gatt_char(self.write_char, command(opcode, data), response=False)
                return
            except Exception as err:
                print(f"Schreibfehler ({err}) – verbinde neu (Versuch {attempt + 1})")
                try:
                    if self.client:
                        await self.client.disconnect()
                except Exception:
                    pass
                self.client = None
                self.address = None
                await asyncio.sleep(2.0)
        raise RuntimeError("Senden fehlgeschlagen")


async def main() -> None:
    session = Session()
    now = datetime.datetime.now()
    await session.send(CMD_SET_TIME, bytes([now.year % 100, now.month, now.day, now.weekday() + 1, now.hour, now.minute, now.second]))

    print("1) Power ON, Helligkeit 100")
    await session.send(CMD_POWER, bytes([1]))
    await session.send(CMD_DIY, bytes([1]))
    await session.send(CMD_BRIGHTNESS, bytes([100]))
    await asyncio.sleep(1.0)

    print("2) Matrix ROT füllen ...")
    for y in range(HEIGHT):
        for x in range(WIDTH):
            await session.send(CMD_SET_PIXEL, pixel_packet((255, 0, 0),  x, y))
        await asyncio.sleep(0.1)  # Display nach jeder Reihe kurz 'wach' halten
    await asyncio.sleep(2.0)

    print("3) Dimmen auf 30 ...")
    await session.send(CMD_BRIGHTNESS, bytes([30]))
    await asyncio.sleep(3.0)

    print("4) Zurück auf 100")
    await session.send(CMD_BRIGHTNESS, bytes([100]))
    await asyncio.sleep(1.0)

    print("5) Einzel-Pixels: (8,8) grün, (0,0) blau, (15,15) gelb")
    await session.send(CMD_SET_PIXEL, pixel_packet((0, 255, 0), 8, 8))
    await session.send(CMD_SET_PIXEL, pixel_packet((0, 0, 255), 0, 0))
    await session.send(CMD_SET_PIXEL, pixel_packet((255, 255, 0), 15, 15))
    await asyncio.sleep(2.0)

    print("6) Löschen")
    for y in range(HEIGHT):
        for x in range(WIDTH):
            await session.send(CMD_SET_PIXEL, pixel_packet((0, 0, 0),  x, y))
    await asyncio.sleep(1.0)

    if session.client:
        try:
            await session.client.disconnect()
        except Exception:
            pass
    print("Demo fertig ✔")


if __name__ == "__main__":
    asyncio.run(main())
