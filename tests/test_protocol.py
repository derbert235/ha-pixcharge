#!/usr/bin/env python3
"""Prüft die Kommandobytes gegen die bekannte iDotMatrix-Referenz.

Start:  python tests/test_protocol.py
"""

from __future__ import annotations

import importlib.util
import sys
import types

PKG = "pixcharge_ref"
BASE = "custom_components/pixcharge"


def _load_module(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


parent = types.ModuleType(PKG)
parent.__path__ = [BASE]
sys.modules[PKG] = parent

const = _load_module(f"{PKG}.const", f"{BASE}/const.py")
ble = _load_module(f"{PKG}.ble", f"{BASE}/ble.py")

_command = ble._command
_device_coords = const.device_coords
_pixel_data = ble.PixChargeDevice._pixel_data
CMD_BRIGHTNESS = const.CMD_BRIGHTNESS
CMD_DIY = const.CMD_DIY
CMD_FULLCOLOR = const.CMD_FULLCOLOR
CMD_POWER = const.CMD_POWER
CMD_SET_PIXEL = const.CMD_SET_PIXEL
CMD_UPSIDE_DOWN = const.CMD_UPSIDE_DOWN
PIXEL_MAP_NONE = const.PIXEL_MAP_NONE
PIXEL_MAP_ROT90 = const.PIXEL_MAP_ROT90


def check(name: str, got: bytes, expected: bytes) -> bool:
    ok = got == expected
    print(f"{'OK ' if ok else 'FAIL'}  {name}: {got.hex(' ')}  erwartet {expected.hex(' ')}")
    return ok


def main() -> int:
    pixel_data = bytes([0, 255, 0, 0, 15, 15])
    # Live-Test am PC-15-1C (18.11.2026): (X, Y) erscheint direkt als
    # Spalte=X, Zeile=Y. Standard-Mapping ist daher 'none'; 'rot90' bleibt
    # als Fallback für vertauschte Geräte verfügbar.
    none_map = {(x, y): _device_coords(x, y, 16, 16, PIXEL_MAP_NONE)
                for y in range(16) for x in range(16)}
    mapping_ok = (
        len(none_map) == 256
        and all(0 <= dx < 16 and 0 <= dy < 16 for dx, dy in none_map.values())
        and none_map[(0, 0)] == (0, 0)
        and none_map[(15, 15)] == (15, 15)
        and none_map[(3, 7)] == (3, 7)
    )
    rot = {(x, y): _device_coords(x, y, 16, 16, PIXEL_MAP_ROT90)
           for y in range(16) for x in range(16)}
    rot_ok = (
        len(rot) == 256
        and all(0 <= dx < 16 and 0 <= dy < 16 for dx, dy in rot.values())
        and rot[(0, 0)] == (15, 0)
        and rot[(15, 15)] == (0, 15)
        and rot[(15, 0)] == (15, 15)
        and rot[(0, 15)] == (0, 0)
    )
    print(f"{'OK ' if mapping_ok else 'FAIL'}  Standard-Mapping 'none' (live verifiziert)")
    print(f"{'OK ' if rot_ok else 'FAIL'}  Fallback-Mapping 'rot90' (256 eindeutige Pixel)")

    ok = all(
        [
            mapping_ok,
            check("Power on", _command(CMD_POWER, bytes([1])), bytes([5, 0, 7, 1, 1])),
            check("Power off", _command(CMD_POWER, bytes([0])), bytes([5, 0, 7, 1, 0])),
            check("DIY an", _command(CMD_DIY, bytes([1])), bytes([5, 0, 4, 1, 1])),
            check("Helligkeit 50", _command(CMD_BRIGHTNESS, bytes([50])), bytes([5, 0, 4, 128, 50])),
            check("Kopfstand", _command(CMD_UPSIDE_DOWN, bytes([1])), bytes([5, 0, 6, 128, 1])),
            check("Vollfarbe", _command(CMD_FULLCOLOR, bytes([255, 0, 0])), bytes([7, 0, 2, 2, 255, 0, 0])),
            check(
                "Pixel (15,15) rot",
                _command(CMD_SET_PIXEL, pixel_data),
                bytes([10, 0, 5, 1, 0, 255, 0, 0, 15, 15]),
            ),
            check(
                "Bild-Pixel (0,0) rot -> Fallback rot90 Gerat (15,0)",
                _command(CMD_SET_PIXEL, _pixel_data((255, 0, 0), *_device_coords(0, 0, 16, 16, PIXEL_MAP_ROT90))),
                bytes([10, 0, 5, 1, 0, 255, 0, 0, 15, 0]),
            ),
            check(
                "Standard: Bild-Pixel (3,7) gruen -> Gerat (3,7)",
                _command(CMD_SET_PIXEL, _pixel_data((0, 255, 0), *_device_coords(3, 7, 16, 16, PIXEL_MAP_NONE))),
                bytes([10, 0, 5, 1, 0, 0, 255, 0, 3, 7]),
            ),
        ]
    )

    dev = ble.PixChargeDevice("test", "Test", 16, 16)
    log = ble.PixChargeDevice._fraction
    checks = [
        ("log 0 -> 0", log(0, 0.1, 100, "log") == 0.0),
        ("log 100 -> 1", log(100, 0.1, 100, "log") == 1.0),
        ("log 10 -> 0.667", abs(log(10, 0.1, 100, "log") - 0.6667) < 1e-3),
        ("linear 8/16 -> 0.5", log(8, 0.1, 16, "linear") == 0.5),
        ("Statusfarbe gruen", dev._status_color(0.4, (1, 10)) == (0, 255, 0)),
        ("Statusfarbe gelb", dev._status_color(5, (1, 10)) == (255, 255, 0)),
        ("Statusfarbe rot", dev._status_color(25, (1, 10)) == (255, 0, 0)),
    ]
    for name, result in checks:
        print(f"{'OK ' if result else 'FAIL'}  {name}")
    ok = ok and all(r for _, r in checks)

    gauge = dev._column_matrix([16] * 8 + [0] * 8, [(0, 255, 0)] * 16)
    bar_ok = gauge[15][7] == (0, 255, 0) and gauge[15][8] == (0, 0, 0) and gauge[0][7] == (0, 255, 0)
    hist = dev._column_matrix([8, 16, 4], [(0, 255, 0), (255, 0, 0), (0, 0, 255)])
    hist_ok = hist[8][0] == (0, 255, 0) and hist[0][1] == (255, 0, 0) and hist[12][2] == (0, 0, 255)
    print(f"{'OK ' if bar_ok else 'FAIL'}  Pegel-Matrix (Balken von unten, 8 von 16 Spalten)")
    print(f"{'OK ' if hist_ok else 'FAIL'}  Histogramm-Matrix (3 Balken)")
    ok = ok and bar_ok and hist_ok

    fmt = ble.PixChargeDevice._format_number
    checks = [
        ("Zahlenformat 0.35", fmt(0.35) == "0.35"),
        ("Zahlenformat 12.34 -> 12.3", fmt(12.34) == "12.3"),
        ("Zahlenformat 103.7 -> 104", fmt(103.7) == "104"),
        ("Zahlenformat 2.0 -> 2", fmt(2.0) == "2"),
        ("Zahlenformat leer", fmt(None) == ""),
        ("Schrift 5 Zeilen hoch", all(dy < 5 for _, dy in ble._text_cells("0.35"))),
        ("Schrift bleibt in der Matrix", all(0 <= dx < 16 for dx, _ in ble._text_cells("12.3"))),
    ]
    for name, result in checks:
        print(f"{'OK ' if result else 'FAIL'}  {name}")
    ok = ok and all(r for _, r in checks)

    g = dev._gauge_matrix(0.35, maximum=100, thresholds=(1, 10))
    text_ok = any(c != (0, 0, 0) for c in g[0]) and all(c == (0, 0, 0) for c in g[5])
    bar_ok = g[15][0] == (0, 255, 0) and g[15][2] == (255, 255, 255) and g[15][4] == (0, 0, 0)
    tick_ok = g[15][7] == (0, 76, 0) and g[15][8] == (0, 0, 0) and g[10][7] == (0, 0, 0)
    for name, result in (
        ("Dosisanzeige: Zahl oben, Reihe 5 leer", text_ok),
        ("Dosisanzeige: Balken + weisse Kante", bar_ok),
        ("Dosisanzeige: Skalenstriche alle 25 %", tick_ok),
    ):
        print(f"{'OK ' if result else 'FAIL'}  {name}")
    ok = ok and text_ok and bar_ok and tick_ok

    print("---", "alles OK" if ok else "FEHLER in der Protokollzuschreibung")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
