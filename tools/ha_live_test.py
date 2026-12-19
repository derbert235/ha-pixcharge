#!/usr/bin/env python3
"""Live-Test der PixCharge-Integration in einer echten HA-Instanz.

Nutzt die Config aus .ha-live (echtes Gerät, kein Fake).
Benötigt die venv mit Home Assistant, z. B.:

  "/Users/saschabenker1/KI-Projekte/HA - RadiaCodePlus/.venv/bin/python" \
      tools/ha_live_test.py

Das Gerät muss wach sein (Power-Knopf drücken).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

BASE = Path(__file__).parent.parent
sys.path.insert(0, str(BASE))

from homeassistant import runner  # noqa: E402
from homeassistant.bootstrap import async_setup_hass  # noqa: E402
from homeassistant.runner import RuntimeConfig  # noqa: E402
from homeassistant.helpers.entity_registry import async_get as get_entity_registry  # noqa: E402

CONFIG_DIR = str(BASE / ".ha-live")

RABBIT = [
    "................",
    "....PP....PP....",
    "....PP....PP....",
    "....PP....PP....",
    "....PP....PP....",
    "....PP....PP....",
    "....PP....PP....",
    "...WWWWWWWWWW...",
    "...WWWWWWWWWW...",
    "...W.EWWWW.EW...",
    "...WWWWWWWWWW...",
    "...WWWWPPWWWW...",
    "...WWWWWWWWWW...",
    "....WW....WW....",
    "................",
    "................",
]

COLORS = {
    ".": (0, 0, 0),
    "W": (255, 255, 255),
    "P": (255, 80, 160),
    "E": (30, 30, 30),
}


async def main() -> int:
    runtime = RuntimeConfig(config_dir=CONFIG_DIR)
    hass = await async_setup_hass(runtime_config=runtime)
    if hass is None:
        print("HA-Setup fehlgeschlagen")
        return 1

    # Warten, bis die Integration geladen ist
    for _ in range(30):
        entry_loaded = any(
            e.domain == "pixcharge" and e.state.name == "LOADED"
            for e in hass.config_entries.async_entries("pixcharge")
        )
        if entry_loaded:
            break
        await asyncio.sleep(2)

    registry = get_entity_registry(hass)
    entities = [
        ent.entity_id
        for ent in registry.entities.values()
        if "pixcharge" in (ent.platform or "") or ent.entity_id.endswith(("display", "bild"))
    ]
    print("Entities:", entities)

    if not entities:
        print("Keine PixCharge-Entities gefunden")
        return 1

    entry = next(
        (e for e in hass.config_entries.async_entries("pixcharge") if e.state.name == "LOADED"),
        None,
    )
    device = None
    if entry:
        device = hass.data.get("pixcharge", {}).get(entry.entry_id, {}).get("device")

    if device is None:
        print("Kein PixCharge-Gerät im HA-Speicher gefunden")
        return 1

    connected = False
    print("Warte auf BLE-Gerät (Power-Knopf drücken) ...")
    for attempt in range(25):
        try:
            await device.connect()
            print(f"Gerät verbunden: {device.address}")
            connected = True
            break
        except Exception as err:
            print(f"Versuch {attempt + 1}: {err}")
            await asyncio.sleep(3)

    if not connected:
        print("Gerät nicht erreichbar - Test abgebrochen")
        return 1

    # 1) Helligkeit
    await hass.services.async_call("pixcharge", "set_brightness", {"brightness": 100}, blocking=True)
    print("Helligkeit gesetzt")

    # 2) Voll gelb als Verbindungstest
    await hass.services.async_call("pixcharge", "fill", {"color": [255, 255, 0]}, blocking=True)
    print("Gelb gesendet - Display beobachten (15 s)")
    await asyncio.sleep(15)

    # 3) Hasen-Muster pixelweise
    print("Hase über Service pixcharge.set_pixel ...")
    n = 0
    for y, row in enumerate(RABBIT):
        for x, ch in enumerate(row):
            await hass.services.async_call(
                "pixcharge", "set_pixel", {"x": x, "y": y, "color": COLORS[ch]}, blocking=True
            )
            n += 1
        await asyncio.sleep(0.02)
    print(f"{n} set_pixel-Aufrufe durch HA")
    await asyncio.sleep(120)

    await hass.async_stop()
    print("Fertig")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
