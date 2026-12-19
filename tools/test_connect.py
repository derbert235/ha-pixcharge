#!/usr/bin/env python3
"""Verbindet sich robust mit dem PixCharge (IDM-*), auch wenn Advertisements nur sporadisch kommen.

Usage:
  python test_connect.py                          # nur verbinden + Services auflisten
  python test_connect.py --cmd power on
  python test_connect.py --cmd brightness 80
  python test_connect.py --cmd pixel 8 8 "#ff0000"
  python test_connect.py --cmd fill "#00ff00"
  python test_connect.py --cmd clear
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import sys

from bleak import BleakClient, BleakScanner

SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

CMD_SET_TIME = 0x8001
CMD_POWER = 0x0107
CMD_DIY = 0x0104
CMD_SET_PIXEL = 0x0105
CMD_BRIGHTNESS = 0x8004
CMD_UPSIDE_DOWN = 0x8006
CMD_DEFAULT = 0x8003

WIDTH, HEIGHT = 16, 16


def command(opcode: int, data: bytes = b"") -> bytes:
    total = 4 + len(data)
    return bytes([total & 0xFF, (total >> 8) & 0xFF, opcode & 0xFF, (opcode >> 8) & 0xFF]) + bytes(data)


def pixel_packet(rgb, x: int, y: int) -> bytes:
    """iDotMatrix-Graffiti: [0, R, G, B, X, Y]"""
    r, g, b = (int(c) & 0xFF for c in rgb)
    return bytes([0, r, g, b, x & 0xFF, y & 0xFF])


def parse_color(s: str) -> tuple[int, int, int]:
    s = s.strip().lstrip("#")
    return tuple(int(s[i:i+2], 16) for i in (0, 2, 4))


async def find_device(max_wait: float = 120.0) -> str:
    """Wartet, bis ein IDM-* Gerät advertisiert, und gibt die (aktuelle) CoreBluetooth-UUID zurück."""
    waited = 0.0
    while waited < max_wait:
        ads = await BleakScanner.discover(timeout=6.0, return_adv=True)
        for addr, val in ads.items():
            device, adv = val if isinstance(val, tuple) else (val, val)
            name = (getattr(device, "name", "") or "").lower()
            if name.startswith("idm") or SERVICE_UUID in [u.lower() for u in adv.service_uuids]:
                print(f"Gerät gefunden: {addr} ({name or 'IDM'}) rssi={adv.rssi}")
                return addr
        waited += 6.0
        print(f"... noch suchen ({waited:.0f}s) – ggf. Power-Knopf am Powerbank drücken")
    raise SystemExit("Gerät innerhalb 120s nicht sichtbar")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cmd", default=None, help="power|brightness|pixel|fill|clear|flip|default")
    parser.add_argument("args", nargs="*", help="Argumente für den Befehl")
    ns = parser.parse_args()

    address = await find_device()
    client = BleakClient(address, timeout=20.0)
    await client.connect()
    print("Verbunden!")

    write_char = notify_char = None
    for service in client.services:
        for char in service.characteristics:
            uuid = char.uuid.lower()
            if uuid == WRITE_UUID:
                write_char = char
            elif uuid == NOTIFY_UUID:
                notify_char = char
            print(f"  Service {service.uuid} | char {char.uuid} [{','.join(char.properties)}]")
    if write_char is None:
        raise SystemExit("fa02 Schreib-Characteristic fehlt!")

    def on_notify(handle, data):
        print(f"  ACK {handle}: {bytes(data).hex()}")

    if notify_char:
        try:
            if hasattr(client, "start_notify"):
                await client.start_notify(notify_char, on_notify)
            else:
                await client.subscribe(notify_char, on_notify)
        except Exception as e:
            print(f"  (notify nicht: {e})")

    async def send(opcode, data=b""):
        payload = command(opcode, data)
        if hasattr(client, "write_gatt_char"):
            await client.write_gatt_char(write_char, payload, response=False)
        else:
            await client.write_characteristic(write_char, payload, response=False)
        await asyncio.sleep(0.05)

    # Zeit synchronisieren (wie in der App)
    now = datetime.datetime.now()
    await send(CMD_SET_TIME, bytes([now.year % 100, now.month, now.day, now.weekday() + 1, now.hour, now.minute, now.second]))

    if ns.cmd == "power":
        on = ns.args[0] == "on"
        await send(CMD_POWER, bytes([1 if on else 0]))
        print(f"Power {'on' if on else 'off'} gesendet")
    elif ns.cmd == "brightness":
        v = max(1, min(100, int(ns.args[0])))
        await send(CMD_BRIGHTNESS, bytes([v]))
        print(f"Brightness {v} gesendet")
    elif ns.cmd == "pixel":
        x, y, color = int(ns.args[0]), int(ns.args[1]), parse_color(ns.args[2])
        await send(CMD_DIY, bytes([1]))
        await send(CMD_SET_PIXEL, pixel_packet(color, x, y))
        print(f"Pixel ({x},{y}) -> {color} gesendet")
    elif ns.cmd == "fill":
        color = parse_color(ns.args[0])
        await send(CMD_DIY, bytes([1]))
        for y in range(HEIGHT):
            for x in range(WIDTH):
                await send(CMD_SET_PIXEL, pixel_packet(color, x, y))
        print(f"Fill {color} gesendet (256 Pixel)")
    elif ns.cmd == "clear":
        await send(CMD_DIY, bytes([1]))
        for y in range(HEIGHT):
            for x in range(WIDTH):
                await send(CMD_SET_PIXEL, pixel_packet((0, 0, 0),  x, y))
        print("Clear gesendet")
    elif ns.cmd == "flip":
        await send(CMD_UPSIDE_DOWN, bytes([1 if ns.args[0] == "on" else 0]))
        print("Flip gesendet")
    elif ns.cmd == "default":
        await send(CMD_DEFAULT)
        print("Default-Modus gesendet")
    else:
        print("Nur Verbindungstest (kein --cmd)")

    await asyncio.sleep(1.0)
    await client.disconnect()
    print("Getrennt.")


if __name__ == "__main__":
    asyncio.run(main())
