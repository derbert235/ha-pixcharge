#!/usr/bin/env python3
"""Orientierungs-Test für das PixCharge PC-15-1C (16x16).

Das Panel mappt Gerätkoordinaten (X, Y) auf die sichtbare Position
    Spalte = Y,   Zeile = (H-1) - X
(durch Fotos live verifiziert). Die Integration rechnet diese Drehung
seit Version 0.2.0 selbst; dieses Tool prüft sie an einem eindeutigen Muster.

Muster (jeweils 15 s sichtbar):
  1) alles schwarz
  2) vier Ecken: oben-links ROT, oben-rechts GRÜN, unten-links BLAU, unten-rechts GELB
  3) weißes "L" oben-links + umgekehrtes "L" unten-rechts
  4) rote Diagonale von oben-links nach unten-rechts
  5) obere Hälfte GRÜN, untere Hälfte GELB, linke Spalte BLAU

Start:  python tools/test_orientation.py [--raw]
        --raw  = ohne Korrektur senden (nur zum Vergleich)
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import sys

sys.path.insert(0, "custom_components")

from pixcharge.ble import PixChargeDevice  # noqa: E402
from pixcharge.const import PIXEL_MAP_NONE, PIXEL_MAP_ROT90  # noqa: E402

W, H = 16, 16
HOLD = 15.0

RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)
YELLOW = (255, 255, 0)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)

GLYPH = {RED: "R", GREEN: "G", BLUE: "B", YELLOW: "Y", WHITE: "W", BLACK: "."}


def now() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


def blank() -> list[list[tuple[int, int, int]]]:
    return [[BLACK] * W for _ in range(H)]


def ascii(m: list[list[tuple[int, int, int]]]) -> str:
    return "\n".join("      " + "".join(GLYPH[m[y][x]] for x in range(W)) for y in range(H))


async def show(device: PixChargeDevice, m: list[list[tuple[int, int, int]]], label: str) -> None:
    """Matrix setzen, ASCII-Erwartung ausgeben, dann HOLD Sekunden warten."""
    print(f"\n{now()}  {label}")
    print(ascii(m))
    device.pixels = [m[y][x] for y in range(H) for x in range(W)]
    await device._send_all_pixels()
    print(f"      -> {device.width}x{device.height} gesendet (Mapping: {device.pixel_map})")
    await asyncio.sleep(HOLD)


def pattern_corners() -> list[list[tuple[int, int, int]]]:
    m = blank()
    m[0][0] = RED
    m[0][W - 1] = GREEN
    m[H - 1][0] = BLUE
    m[H - 1][W - 1] = YELLOW
    return m


def pattern_L() -> list[list[tuple[int, int, int]]]:
    m = blank()
    for i in range(6):
        m[0][i] = WHITE
        m[i][0] = WHITE
        m[H - 1][W - 1 - i] = WHITE
        m[H - 1 - i][W - 1] = WHITE
    return m


def pattern_diagonal() -> list[list[tuple[int, int, int]]]:
    m = blank()
    for i in range(W):
        m[i][i] = RED
    return m


def pattern_halves() -> list[list[tuple[int, int, int]]]:
    m = blank()
    for y in range(H):
        for x in range(W):
            m[y][x] = GREEN if y < 8 else YELLOW
    for y in range(H):
        m[y][0] = BLUE
    return m


async def main() -> int:
    parser = argparse.ArgumentParser(description="PixCharge-Orientierungstest")
    parser.add_argument("--raw", action="store_true", help="ohne Koordinaten-Korrektur senden")
    parser.add_argument("--address", default="auto", help="MAC-Adresse oder 'auto'")
    args = parser.parse_args()

    device = PixChargeDevice(
        args.address,
        "PixCharge Orientierungstest",
        W,
        H,
        pixel_map=PIXEL_MAP_NONE if args.raw else PIXEL_MAP_ROT90,
    )

    print("=" * 64)
    print(f"{now()}  Orientierungs-Test  Mapping = {'raw' if args.raw else 'rot90 (korrigiert)'}")
    print("=" * 64)

    await device.connect()
    await device.set_power(True)

    await show(device, blank(), "1) alles schwarz")
    await show(
        device,
        pattern_corners(),
        "2) Ecken: oben-links ROT, oben-rechts GRUEN, unten-links BLAU, unten-rechts GELB",
    )
    await show(device, pattern_L(), "3) weisses L oben-links + umgekehrtes L unten-rechts")
    await show(device, pattern_diagonal(), "4) rote Diagonale oben-links -> unten-rechts")
    await show(device, pattern_halves(), "5) oben GRUEN / unten GELB, linke Spalte BLAU")

    print(f"\n{now()}  Fertig ✔ – bitte ein Foto vom letzten Muster machen")
    await device.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
