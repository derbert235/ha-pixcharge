#!/usr/bin/env python3
"""Erzeugt 16x16-Testbilder, mit denen sich die Matrix des PixCharge prüfen lässt.

  tools/matrix_test.png    – Ecken, Rand, Rampen (Orientierung + Achsen)
  tools/matrix_axes.png    – nur die beiden Achsen, sehr deutlich

Erwartung (wenn das rot90-Mapping korrekt arbeitet):
  * oben-links ROT, oben-rechts GRUEN, unten-links BLAU, unten-rechts GELB
  * rote Rampen werden nach RECHTS heller, grüne Rampen nach UNTEN heller
  * oberste Zeile und linke Spalte sind weiss

Start:  python tools/make_test_image.py
        python tools/make_test_image.py --send          # direkt auf das Powerbank senden
        python tools/make_test_image.py --send --raw    # ohne Mapping-Korrektur
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from PIL import Image

W = H = 16
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)
YELLOW = (255, 255, 0)


def parse_hex(value: str) -> tuple[int, int, int]:
    """'#ff8800', 'ff8800' oder 'rot/gruen/blau' -> RGB-Tupel."""
    named = {
        "rot": RED, "red": RED,
        "gruen": GREEN, "green": GREEN,
        "blau": BLUE, "blue": BLUE,
        "gelb": YELLOW, "yellow": YELLOW,
        "weiss": WHITE, "white": WHITE,
        "schwarz": BLACK, "black": BLACK,
    }
    key = str(value).strip().lower()
    if key in named:
        return named[key]
    key = key.lstrip("#")
    if len(key) == 6:
        return tuple(int(key[i:i + 2], 16) for i in (0, 2, 4))
    return GREEN


def blank() -> list[list[tuple[int, int, int]]]:
    return [[BLACK] * W for _ in range(H)]


def scaled(channel: int, factor: float) -> tuple[int, int, int]:
    """Farbe mit Helligkeitsfaktor 0..1 (nur den jeweiligen Kanal)."""
    return tuple(int(round(c * factor)) for c in channel)


def block(m, x0: int, y0: int, w: int, h: int, color: tuple[int, int, int]) -> None:
    for y in range(y0, y0 + h):
        for x in range(x0, x0 + w):
            if 0 <= x < W and 0 <= y < H:
                m[y][x] = color


def matrix_test() -> list[list[tuple[int, int, int]]]:
    m = blank()
    block(m, 0, 0, W, 1, WHITE)          # oberste Zeile
    block(m, 0, 0, 1, H, WHITE)          # linke Spalte
    block(m, 2, 2, 3, 3, RED)            # oben-links
    block(m, 11, 2, 3, 3, GREEN)         # oben-rechts
    block(m, 2, 11, 3, 3, BLUE)          # unten-links
    block(m, 11, 11, 3, 3, YELLOW)       # unten-rechts
    for i in range(4, 14):               # X-Rampe: wird nach rechts heller
        m[7][i] = scaled(RED, (i - 3) / 10)
    for i in range(4, 14):               # Y-Rampe: wird nach unten heller
        m[i][7] = scaled(GREEN, (i - 3) / 10)
    m[7][7] = WHITE                      # Schnittpunkt der Achsen
    return m


def matrix_axes() -> list[list[tuple[int, int, int]]]:
    m = blank()
    for x in range(W):                   # jede Spalte: rote Spitzensaüle oben
        m[0][x] = scaled(RED, (x + 1) / W)
    for y in range(H):                   # jede Zeile: grüne Saüle links
        m[y][0] = scaled(GREEN, (y + 1) / H)
    block(m, 12, 12, 4, 4, YELLOW)       # unten-rechts deutlich
    return m


def preview(m: list[list[tuple[int, int, int]]]) -> str:
    """Matrix als ASCII darstellen (R/G/B/Y/W, 'o' = dunkler Skalenstrich)."""
    lines = []
    for row in m:
        text = ""
        for c in row:
            if c == BLACK:
                text += "."
            elif max(c) < 90:
                text += "o"
            elif c[0] > 150 and c[1] > 150 and c[2] < 120:
                text += "Y"
            elif min(c) > 120:
                text += "W"
            elif c[0] > c[1] and c[0] > c[2]:
                text += "R"
            elif c[1] >= c[0] and c[1] > c[2]:
                text += "G"
            elif c[2] > c[1]:
                text += "B"
            else:
                text += "?"
        lines.append("      " + text)
    return "\n".join(lines)


def save(name: str, m: list[list[tuple[int, int, int]]]) -> Path:
    img = Image.new("RGB", (W, H))
    for y in range(H):
        for x in range(W):
            img.putpixel((x, y), m[y][x])
    path = Path(__file__).with_name(name)
    img.save(path)
    return path


def offline_device(raw: bool):
    """Device-Objekt nur für die Berechnung der Matrix (ohne BLE-Verbindung)."""
    import importlib.util
    import types

    base = Path("custom_components/pixcharge")
    pkg = "pixcharge_ref"
    parent = types.ModuleType(pkg)
    parent.__path__ = [str(base)]
    sys.modules[pkg] = parent

    def load(name: str):
        spec = importlib.util.spec_from_file_location(f"{pkg}.{name}", base / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[f"{pkg}.{name}"] = module
        spec.loader.exec_module(module)
        return module

    const = load("const")
    ble = load("ble")
    return ble, const, ble.PixChargeDevice(
        "auto",
        "Testbild",
        W,
        H,
        pixel_map=const.PIXEL_MAP_NONE if raw else const.PIXEL_MAP_ROT90,
    )


async def send(path: Path, raw: bool) -> None:
    _, _, device = offline_device(raw)
    with open(path, "rb") as fh:
        data = fh.read()
    await device.connect()
    await device.set_power(True)
    await device.display_image_bytes(data, path.name)
    print(f"\n{path.name} gesendet (Mapping: {device.pixel_map})")
    await device.disconnect()


async def send_matrix(rows: list[list[tuple[int, int, int]]], raw: bool, label: str) -> None:
    _, _, device = offline_device(raw)
    await device.connect()
    await device.set_power(True)
    await device._write_matrix(rows)
    print(f"\n{label} gesendet (Mapping: {device.pixel_map})")
    await device.disconnect()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="PixCharge-Testbilder erzeugen, Pegel/Zahlen anzeigen oder senden"
    )
    parser.add_argument("--send", action="store_true", help="direkt per BLE auf das Powerbank senden")
    parser.add_argument("--raw", action="store_true", help="ohne rot90-Korrektur senden")
    parser.add_argument("--level", type=float, help="nur Balken (ohne Zahl) anzeigen")
    parser.add_argument("--gauge", type=float, help="Dosisanzeige: Zahl oben + Balken darunter")
    parser.add_argument("--number", type=str, help="Text/Zahl auf der Matrix, z. B. '12.5'")
    parser.add_argument("--maximum", type=float, default=100.0, help="Skalenendwert")
    parser.add_argument(
        "--thresholds",
        default="1,10",
        help="Schwellwerte für grün/gelb/rot, z. B. '1,10' (µSv/h)",
    )
    parser.add_argument("--color", default="green", help="Farbe für --number, z. B. #ff8800")
    args = parser.parse_args()

    thresholds = tuple(float(v) for v in args.thresholds.split(","))
    _, _, device = offline_device(args.raw)

    if args.gauge is not None:
        rows = device._gauge_matrix(args.gauge, maximum=args.maximum, thresholds=thresholds)
        print(f"\nPegel {args.gauge} (max {args.maximum}, Schwellen {thresholds}):")
        print(preview(rows))
        if args.send:
            asyncio.run(send_matrix(rows, args.raw, f"Gauge {args.gauge}"))
        return 0

    if args.number:
        rows = device._text_matrix(args.number, parse_hex(args.color))
        print(f"\nText {args.number!r}:")
        print(preview(rows))
        if args.send:
            asyncio.run(send_matrix(rows, args.raw, f"Text {args.number}"))
        return 0

    if args.level is not None:
        fraction = device._fraction(args.level, 0.1, args.maximum, "log")
        filled = int(round(fraction * W))
        rows = device._column_matrix(
            [H] * filled + [0] * (W - filled),
            [device._status_color(args.level, thresholds)] * W,
        )
        print(f"\nPegel {args.level} (nur Balken):")
        print(preview(rows))
        if args.send:
            asyncio.run(send_matrix(rows, args.raw, f"Pegel {args.level}"))
        return 0

    for name, matrix in (("matrix_test.png", matrix_test()), ("matrix_axes.png", matrix_axes())):
        path = save(name, matrix)
        print(f"\n{name}  ({path})")
        print(preview(matrix))

    if args.send:
        asyncio.run(send(save("matrix_test.png", matrix_test()), args.raw))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
