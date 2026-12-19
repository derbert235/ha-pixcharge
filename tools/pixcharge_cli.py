#!/usr/bin/env python3
"""Test-CLI für das PixCharge PC-15-1C (iPIXEL-Color-Protokoll).

Damit lässt sich das Protokoll am Rechner prüfen, bevor die
Home-Assistant-Integration eingerichtet wird.

Voraussetzung:  pip install bleak pillow

Beispiele:
  python pixcharge_cli.py scan
  python pixcharge_cli.py power AA:BB:CC:DD:EE:FF on
  python pixcharge_cli.py brightness AA:BB:CC:DD:EE:FF 75
  python pixcharge_cli.py pixel AA:BB:CC:DD:EE:FF 3 4 "#ff8800"
  python pixcharge_cli.py fill AA:BB:CC:DD:EE:FF "#00ff00"
  python pixcharge_cli.py clear AA:BB:CC:DD:EE:FF
  python pixcharge_cli.py image AA:BB:CC:DD:EE:FF bild.png
  python pixcharge_cli.py flip AA:BB:CC:DD:EE:FF on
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

NAME_PREFIXES = ("led_ble", "pixcharge", "pc-15", "oricopix", "idot", "idm")

CMD_SET_TIME = 0x8001
CMD_POWER = 0x0107
CMD_DIY = 0x0104
CMD_SET_PIXEL = 0x0105
CMD_BRIGHTNESS = 0x8004
CMD_UPSIDE_DOWN = 0x8006


def command(opcode: int, data: bytes = b"") -> bytes:
    total = 4 + len(data)
    return bytes([total & 0xFF, (total >> 8) & 0xFF, opcode & 0xFF, (opcode >> 8) & 0xFF]) + bytes(data)


def parse_color(value: str) -> tuple[int, int, int]:
    s = value.strip().lstrip("#")
    if len(s) == 3:
        return tuple(int(c * 2, 16) for c in s)
    if len(s) == 6:
        return tuple(int(s[i : i + 2], 16) for i in (0, 2, 4))
    if "," in s:
        parts = [int(p) for p in s.split(",")]
        if len(parts) == 3:
            return tuple(parts)
    raise ValueError(f"Farbe nicht verstehbar: {value}")


def is_interesting(name: str, uuids: list[str]) -> bool:
    name = (name or "").lower()
    if any(name.startswith(p) for p in NAME_PREFIXES):
        return True
    return SERVICE_UUID in (u.lower() for u in uuids)


async def cmd_scan() -> None:
    print("Suche BLE-Geräte (8 s) ...")
    advertisements = await BleakScanner.discover(timeout=8.0, return_adv=True)
    if not advertisements:
        print("Keine Geräte gefunden. Bluetooth-Adapter aktiv?")
        return
    for address, value in advertisements.items():
        device, adv = value if isinstance(value, tuple) else (value, value)
        name = getattr(adv, "name", None) or getattr(device, "name", "") or ""
        uuids = list(getattr(adv, "service_uuids", []) or [])
        flag = " <-- PixCharge/iPIXEL?" if is_interesting(name, uuids) else ""
        print(f"{address}  {name!r}  RSSI {getattr(adv, 'rssi', None)}{flag}")
    print(f"{len(advertisements)} Gerät(e) gefunden")


async def find_auto() -> str:
    devices = await BleakScanner.discover(timeout=10.0, return_adv=True)
    for addr, val in devices.items():
        device, adv = val if isinstance(val, tuple) else (val, val)
        name = (getattr(device, "name", "") or "").lower()
        uuids = [u.lower() for u in adv.service_uuids]
        if name.startswith(NAME_PREFIXES) or SERVICE_UUID in uuids:
            print(f"Auto: Gerät gefunden -> {addr} ({name})")
            return addr
    raise SystemExit("Kein PixCharge/iDotMatrix-Gerät gefunden")


async def _connect(address: str) -> tuple[BleakClient, object]:
    if address == "auto":
        address = await find_auto()
    client = BleakClient(address, timeout=20.0)
    await client.connect()
    write_char = notify_char = None
    for service in client.services:
        for char in service.characteristics:
            uuid = char.uuid.lower()
            if uuid == WRITE_UUID:
                write_char = char
            elif uuid == NOTIFY_UUID:
                notify_char = char
    if write_char is None:
        for service in client.services:
            for char in service.characteristics:
                if "write" in char.properties and write_char is None:
                    write_char = char
                if "notify" in char.properties and notify_char is None:
                    notify_char = char
    if write_char is None:
        raise SystemExit("Kein Schreib-Characteristic gefunden – falsches Gerät?")
    responses = []

    def on_notify(handle, data):
        responses.append(bytes(data))
        print(f"[notify {handle}] {bytes(data).hex()}")

    if notify_char is not None:
        try:
            if hasattr(client, "start_notify"):
                await client.start_notify(notify_char, on_notify)
            else:
                await client.subscribe(notify_char, on_notify)
        except Exception as err:
            print(f"(Notify nicht verfügbar: {err})")
    return client, write_char


async def _send(client, write_char, opcode: int, data: bytes = b"") -> None:
    payload = command(opcode, data)
    if hasattr(client, "write_gatt_char"):
        await client.write_gatt_char(write_char, payload, response=False)
    else:
        await client.write_characteristic(write_char, payload, response=False)


async def cmd_device_info(address: str) -> None:
    client, write = await _connect(address)
    now = datetime.datetime.now()
    await _send(client, write, CMD_SET_TIME, bytes([now.year % 100, now.month, now.day, now.weekday() + 1, now.hour, now.minute, now.second]))
    await asyncio.sleep(2.0)
    await client.disconnect()
    print("Geräte-Informationen siehe Notify-Ausgaben oben.")


async def cmd_power(address: str, on: bool) -> None:
    client, write = await _connect(address)
    await _send(client, write, CMD_POWER, bytes([1 if on else 0]))
    if on:
        await _send(client, write, CMD_DIY, bytes([1]))
    await asyncio.sleep(0.5)
    await client.disconnect()
    print(f"Display {'eingeschaltet' if on else 'ausgeschaltet'}")


async def cmd_brightness(address: str, value: int) -> None:
    client, write = await _connect(address)
    await _send(client, write, CMD_BRIGHTNESS, bytes([max(1, min(100, value))]))
    await asyncio.sleep(0.5)
    await client.disconnect()
    print(f"Helligkeit: {value}")


def pixel_packet(rgb: tuple[int, int, int], x: int, y: int) -> bytes:
    """iDotMatrix-Graffiti: [0, R, G, B, X, Y] – führende 0 ist zwingend."""
    r, g, b = (int(c) & 0xFF for c in rgb)
    return bytes([0, r, g, b, x & 0xFF, y & 0xFF])


async def cmd_pixel(address: str, x: int, y: int, color: str, width: int, height: int) -> None:
    if not (0 <= x < width and 0 <= y < height):
        raise SystemExit(f"Pixel ({x},{y}) außerhalb {width}x{height}")
    rgb = parse_color(color)
    client, write = await _connect(address)
    await _send(client, write, CMD_DIY, bytes([1]))
    await _send(client, write, CMD_SET_PIXEL, pixel_packet(rgb, x, y))
    await asyncio.sleep(0.5)
    await client.disconnect()
    print(f"Pixel ({x},{y}) -> {rgb}")


async def cmd_fill(address: str, color: str, width: int, height: int) -> None:
    rgb = parse_color(color)
    client, write = await _connect(address)
    await _send(client, write, CMD_DIY, bytes([1]))
    for y in range(height):
        for x in range(width):
            await _send(client, write, CMD_SET_PIXEL, pixel_packet(rgb, x, y))
            await asyncio.sleep(0.004)
    await asyncio.sleep(0.3)
    await client.disconnect()
    print(f"Matrix gefüllt mit {rgb}")


async def cmd_clear(address: str, width: int, height: int) -> None:
    await cmd_fill(address, "#000000", width, height)


async def cmd_image(address: str, path: str, width: int, height: int) -> None:
    try:
        from PIL import Image
    except ImportError:
        raise SystemExit("Pillow fehlt: pip install pillow")
    img = Image.open(path).convert("RGB").resize((width, height), Image.LANCZOS)
    client, write = await _connect(address)
    await _send(client, write, CMD_DIY, bytes([1]))
    for y in range(height):
        for x in range(width):
            r, g, b = img.getpixel((x, y))
            await _send(client, write, CMD_SET_PIXEL, pixel_packet((r, g, b), x, y))
            await asyncio.sleep(0.004)
    await asyncio.sleep(0.3)
    await client.disconnect()
    print(f"Bild '{path}' als {width}x{height} übertragen")


async def cmd_flip(address: str, enabled: bool) -> None:
    client, write = await _connect(address)
    await _send(client, write, CMD_UPSIDE_DOWN, bytes([1 if enabled else 0]))
    await asyncio.sleep(0.5)
    await client.disconnect()
    print(f"Kopfstand: {enabled}")


def main() -> None:
    parser = argparse.ArgumentParser(description="PixCharge PC-15-1C BLE-Testtool")
    parser.add_argument("--width", type=int, default=16)
    parser.add_argument("--height", type=int, default=16)
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("scan", help="BLE-Geräte in der Nähe finden")
    p_info = sub.add_parser("info", help="Geräteinfo abfragen")
    p_info.add_argument("address")
    p_power = sub.add_parser("power", help="Display an/aus")
    p_power.add_argument("address")
    p_power.add_argument("state", choices=["on", "off"])
    p_bright = sub.add_parser("brightness", help="Helligkeit 1-100")
    p_bright.add_argument("address")
    p_bright.add_argument("value", type=int)
    p_pixel = sub.add_parser("pixel", help="Ein Pixel färben")
    p_pixel.add_argument("address")
    p_pixel.add_argument("x", type=int)
    p_pixel.add_argument("y", type=int)
    p_pixel.add_argument("color", help="#rrggbb")
    p_fill = sub.add_parser("fill", help="Alles in einer Farbe")
    p_fill.add_argument("address")
    p_fill.add_argument("color", help="#rrggbb")
    p_clear = sub.add_parser("clear", help="Matrix löschen")
    p_clear.add_argument("address")
    p_image = sub.add_parser("image", help="Bild anzeigen (PNG/JPG)")
    p_image.add_argument("address")
    p_image.add_argument("path")
    p_flip = sub.add_parser("flip", help="Kopfstand an/aus")
    p_flip.add_argument("address")
    p_flip.add_argument("state", choices=["on", "off"])

    args = parser.parse_args()

    try:
        if args.cmd == "scan":
            asyncio.run(cmd_scan())
        elif args.cmd == "info":
            asyncio.run(cmd_device_info(args.address))
        elif args.cmd == "power":
            asyncio.run(cmd_power(args.address, args.state == "on"))
        elif args.cmd == "brightness":
            asyncio.run(cmd_brightness(args.address, args.value))
        elif args.cmd == "pixel":
            asyncio.run(cmd_pixel(args.address, args.x, args.y, args.color, args.width, args.height))
        elif args.cmd == "fill":
            asyncio.run(cmd_fill(args.address, args.color, args.width, args.height))
        elif args.cmd == "clear":
            asyncio.run(cmd_clear(args.address, args.width, args.height))
        elif args.cmd == "image":
            asyncio.run(cmd_image(args.address, args.path, args.width, args.height))
        elif args.cmd == "flip":
            asyncio.run(cmd_flip(args.address, args.state == "on"))
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as err:
        print(f"Fehler: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
