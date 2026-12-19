#!/usr/bin/env python3
"""Prüft Gemälde-Speicher, Matrix-Parsing und PNG-Rundweg ohne Home Assistant.

Start:  python tests/test_paintings.py
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import tempfile
import types
from pathlib import Path

PKG = "pixcharge_paint"
BASE = Path(__file__).parent.parent / "custom_components" / "pixcharge"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _stub_homeassistant() -> None:
    """Minimal-Attrappen, damit __init__.py ohne Home Assistant importierbar ist."""
    ha = types.ModuleType("homeassistant")
    config_entries = types.ModuleType("homeassistant.config_entries")
    core = types.ModuleType("homeassistant.core")
    exceptions = types.ModuleType("homeassistant.exceptions")
    helpers = types.ModuleType("homeassistant.helpers")
    entity_registry = types.ModuleType("homeassistant.helpers.entity_registry")

    config_entries.ConfigEntry = type("ConfigEntry", (), {})
    core.HomeAssistant = type("HomeAssistant", (), {})
    core.ServiceCall = type("ServiceCall", (), {})
    core.ServiceResponse = type("ServiceResponse", (), {})
    core.SupportsResponse = type(
        "SupportsResponse", (), {"NONE": "none", "OPTIONAL": "optional", "ONLY": "only"}
    )
    exceptions.HomeAssistantError = type("HomeAssistantError", (Exception,), {})
    entity_registry.async_get = lambda hass: None

    ha.config_entries = config_entries
    ha.core = core
    ha.exceptions = exceptions
    ha.helpers = helpers
    helpers.entity_registry = entity_registry

    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.config_entries"] = config_entries
    sys.modules["homeassistant.core"] = core
    sys.modules["homeassistant.exceptions"] = exceptions
    sys.modules["homeassistant.helpers"] = helpers
    sys.modules["homeassistant.helpers.entity_registry"] = entity_registry


parent = types.ModuleType(PKG)
parent.__path__ = [str(BASE)]
sys.modules[PKG] = parent

_stub_homeassistant()

const = _load_module(f"{PKG}.const", BASE / "const.py")
ble = _load_module(f"{PKG}.ble", BASE / "ble.py")
init = _load_module(f"{PKG}.init", BASE / "__init__.py")

ImageStore = ble.ImageStore
PixChargeDevice = ble.PixChargeDevice
parse_matrix = init.parse_matrix

failures: list[str] = []


def check(condition: bool, message: str) -> bool:
    print(f"{'OK ' if condition else 'FAIL'}  {message}")
    if not condition:
        failures.append(message)
    return condition


def sample_pixels(width: int, height: int) -> list[tuple[int, int, int]]:
    """Einfarbig gerahmtes Muster, damit der Rundweg prüfbar ist."""
    pixels = []
    for y in range(height):
        for x in range(width):
            if x == 0 or y == 0 or x == width - 1 or y == height - 1:
                pixels.append((255, 0, 0))
            elif x == y:
                pixels.append((0, 0, 255))
            else:
                pixels.append((0, 0, 0))
    return pixels


async def check_store(tmp: str) -> None:
    store = ImageStore(tmp, "pixcharge_paintings")
    check(store.directory.endswith("pixcharge_paintings"), "Gemälde-Ordner getrennt von den Bildern")
    check(await store.refresh() == [], "Leerer Gemälde-Ordner")

    device = PixChargeDevice("AA:BB:CC:DD:EE:FF", "Test", 16, 16, paintings=store)
    saved = await device.save_painting("Sonne", sample_pixels(16, 16))
    check(saved == "Sonne.png", f"Gemälde gespeichert als {saved}")
    check(store.exists("Sonne.png"), "Datei existiert im Gemälde-Ordner")
    check(await store.refresh() == ["Sonne.png"], "Dropdown-Liste enthält das Gemälde")

    back = await device.load_painting_pixels("Sonne.png")
    check(back == sample_pixels(16, 16), "PNG-Rundweg: alle 256 Pixel unverändert")

    second = await device.save_painting("Feld", sample_pixels(16, 16))
    check(second == "Feld.png", f"zweites Gemälde gespeichert als {second}")
    check(store.names == ["Feld.png", "Sonne.png"], "Liste sortiert nach dem Speichern")

    await device.delete_painting("Sonne.png")
    check(not store.exists("Sonne.png"), "Gemälde von der Platte gelöscht")
    check(store.names == ["Feld.png"], "Liste nach dem Löschen aktualisiert")

    deleted = False
    try:
        await device.delete_painting("Sonne.png")
    except FileNotFoundError:
        deleted = True
    check(deleted, "erneutes Löschen meldet FileNotFoundError (Card zeigt Fehlermeldung)")

    weird = await device.save_painting("mein gemälde/2!", sample_pixels(16, 16))
    check("/" not in weird and " " not in weird, f"Sonderzeichen ersetzt: {weird}")

    try:
        await device.save_painting("falsch", sample_pixels(16, 16)[:100])
        check(False, "zu wenige Pixel werden abgelehnt")
    except ValueError:
        check(True, "zu wenige Pixel werden abgelehnt")


def check_matrix_input() -> None:
    expected = 16 * 16
    colors = ["#ff0000"] * expected
    check(parse_matrix(colors, expected) == [(255, 0, 0)] * expected, "Liste aus 256 Farben")

    text = " ".join(["#00ff00", "#0000ff"] + ["#123456"] * (expected - 2))
    parsed = parse_matrix(text, expected)
    check(
        parsed[0] == (0, 255, 0) and parsed[1] == (0, 0, 255) and parsed[-1] == (0x12, 0x34, 0x56),
        "String aus #-Farben (Card sendet genau das)",
    )

    triples = [[255, 0, 0]] * expected
    check(parse_matrix(triples, expected)[0] == (255, 0, 0), "Liste aus [r, g, b]")

    for raw, why in ((["#fff"] * 255, "zu wenige"), (["#fff"] * 257, "zu viele")):
        try:
            parse_matrix(raw, expected)
            check(False, f"{why} Pixel werden abgelehnt")
        except ValueError:
            check(True, f"{why} Pixel werden abgelehnt")


async def check_set_matrix() -> None:
    device = PixChargeDevice("AA:BB:CC:DD:EE:FF", "Test", 16, 16)
    try:
        await device.set_matrix([(255, 0, 0)] * 10)
        check(False, "set_matrix lehnt falsche Pixelzahl ab")
    except ValueError as err:
        check("256" in str(err), f"set_matrix lehnt falsche Pixelzahl ab ({err})")
    check(all(p == (0, 0, 0) for p in device.pixels), "Matrix bleibt bei abgelehnter Liste unverändert")


async def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        await check_store(tmp)
    check_matrix_input()
    await check_set_matrix()
    print("\n---", "alles OK" if not failures else f"{len(failures)} Fehler")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
