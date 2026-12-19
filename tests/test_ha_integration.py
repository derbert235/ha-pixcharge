"""End-to-End-Test: PixCharge-Integration in einer echten Home-Assistant-Instanz.

Ein simuliertes BLE-Gerät ersetzt das Powerbank, es wird keine Hardware benötigt.
Geprüft werden Config-Flow, Light-Entity und alle Aktionen (show_gauge,
show_number, show_histogram, refresh ...).

Start:  python tests/test_ha_integration.py
(Läuft mit der venv der RadiaCodePlus-Integration, die Home Assistant enthält.)
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import shutil
import sys
from pathlib import Path

from PIL import Image

BASE = Path(__file__).parent.parent
sys.path.insert(0, str(BASE))

from homeassistant import runner  # noqa: E402
from homeassistant.bootstrap import async_setup_hass  # noqa: E402
from homeassistant.config_entries import ConfigEntryState  # noqa: E402

from custom_components.pixcharge import ble, config_flow  # noqa: E402

# Keine echte Bluetooth-Discovery im Test
config_flow.async_discovered_service_info = lambda hass, connectable=False: []

CONFIG_DIR = BASE / ".ha-e2e"
ADDRESS = "AA:BB:CC:DD:EE:FF"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"


class FakeChar:
    def __init__(self, uuid: str) -> None:
        self.uuid = uuid
        self.properties = ["write"] if uuid == WRITE_UUID else ["notify"]
        self.handle = 3


class FakeService:
    def __init__(self) -> None:
        self.characteristics = [FakeChar(WRITE_UUID), FakeChar(NOTIFY_UUID)]


class FakeClient:
    """Simuliert ein iDotMatrix-Gerät: jede Write wird protokolliert."""

    def __init__(self, *args, **kwargs) -> None:
        self._connected = False
        self.writes: list[bytes] = []

    async def connect(self, *args, **kwargs) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def services(self) -> list[FakeService]:
        return [FakeService()]

    async def start_notify(self, char, callback) -> None:
        pass

    async def write_gatt_char(self, char, payload, response=False) -> None:
        self.writes.append(bytes(payload))
        # Auf das Zeit-Kommando antwortet das Gerät mit einem Geräte-Typ
        if payload[:4] == bytes([9, 0, 4, 0]):
            pass


def ascii_matrix(pixels: list[tuple[int, int, int]], w: int, h: int) -> list[str]:
    rows = []
    for y in range(h):
        row = ""
        for x in range(w):
            r, g, b = pixels[y * w + x]
            if max(r, g, b) < 60:
                row += "."
            elif r > 150 and g > 150 and b < 120:
                row += "Y"
            elif min(r, g, b) > 120:
                row += "W"
            elif r > 120 and g < 120 and b < 120:
                row += "R"
            elif g > 120 and r < 120:
                row += "G"
            elif b > 120:
                row += "B"
            else:
                row += "?"
        rows.append(row)
    return rows


async def main() -> int:
    if CONFIG_DIR.exists():
        shutil.rmtree(CONFIG_DIR)
    CONFIG_DIR.mkdir(parents=True)
    (CONFIG_DIR / "configuration.yaml").write_text("default: {}\n", encoding="utf-8")
    target = CONFIG_DIR / "custom_components"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(
        BASE / "custom_components",
        target,
        ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"),
    )

    runtime_conf = runner.RuntimeConfig(
        config_dir=str(CONFIG_DIR),
        verbose=False,
        log_rotate_days=None,
        log_file=None,
        log_no_color=True,
        skip_pip=True,
        skip_pip_packages=[],
        recovery_mode=False,
        debug=False,
        open_ui=False,
        safe_mode=False,
    )

    fake = FakeClient()
    ble.BleakClient = lambda *args, **kwargs: fake

    class FakeBLEDevice:
        def __init__(self, address: str) -> None:
            self.address = address
            self.name = "Fake PixCharge"

    async def fake_discover(self):
        return ADDRESS, FakeBLEDevice(ADDRESS)

    ble.PixChargeDevice._discover_device = fake_discover

    hass = await async_setup_hass(runtime_conf)
    if hass is None:
        print("HA-Bootstrap fehlgeschlagen")
        return 1

    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        print(f"{'OK ' if condition else 'FAIL'}  {message}")
        if not condition:
            failures.append(message)

    # 1) Config-Flow
    result = await hass.config_entries.flow.async_init(
        "pixcharge", context={"source": "user"}
    )
    check(result["type"] == "form" and result["step_id"] == "user", "Config-Flow öffnet Formular")

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"address": ADDRESS, "width": 16, "height": 16, "pixel_map": "none"},
    )
    check(result["type"] == "create_entry", "Gerät angelegt")
    entries = hass.config_entries.async_entries("pixcharge")
    check(bool(entries), "Konfigurationseintrag vorhanden")
    entry = entries[0]

    for _ in range(30):
        if entry.state is ConfigEntryState.LOADED:
            break
        await asyncio.sleep(0.2)
    check(entry.state is ConfigEntryState.LOADED, "Integration läuft")

    entity = next(
        (e for e in hass.states.async_all("light") if "pixcharge" in e.entity_id or "display" in e.entity_id),
        None,
    )
    if entity is None:
        print("  Entities:", sorted(e.entity_id for e in hass.states.async_all()))
    check(entity is not None, f"Light-Entity vorhanden ({entity.entity_id if entity else '—'})")

    registered = hass.services.async_services()
    for name in (
        "set_pixel",
        "fill",
        "clear",
        "set_brightness",
        "show_level",
        "show_histogram",
        "show_number",
        "show_gauge",
        "refresh",
        "upside_down",
        "upload_image",
        "show_image",
        "delete_image",
        "set_matrix",
        "save_painting",
        "show_painting",
        "delete_painting",
        "get_painting",
        "show_profile",
        "set_profile_interval",
    ):
        check(name in registered.get("pixcharge", {}), f"Aktion {name} registriert")

    profile_entity = next(
        (
            e
            for e in hass.states.async_all("select")
            if "profil" in e.entity_id.lower() or "profil" in str(e.attributes.get("friendly_name", "")).lower()
        ),
        None,
    )
    check(profile_entity is not None, f"Profil-Dropdown vorhanden ({profile_entity.entity_id if profile_entity else '—'})")

    device = hass.data["pixcharge"][entry.entry_id]["device"]

    if entity is not None and profile_entity is not None:
        fake.writes.clear()
        await hass.services.async_call(
            "pixcharge",
            "show_profile",
            {
                "entity_id": entity.entity_id,
                "values": "[75, 25]",
                "labels": "[CPU, RAM]",
                "maximum": 100,
            },
            blocking=True,
        )
        check(len(fake.writes) == 256, f"show_profile sendet 256 Pixel ({len(fake.writes)})")
        lit = sum(1 for p in device.pixels if max(p) > 0)
        check(lit > 0, f"show_profile zeichnet Balken ({lit} Pixel)")

        fake.writes.clear()
        device._sent_pixels = None
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": profile_entity.entity_id, "option": "System"},
            blocking=True,
        )
        check(len(fake.writes) == 256, f"Profil 'System' sendet 256 Pixel ({len(fake.writes)})")
        check(
            profile_entity.attributes.get("options")
            == ["System", "CPU", "RAM", "Energie", "Keines"],
            "Profil-Optionen vorhanden",
        )

        fake.writes.clear()
        device._sent_pixels = None
        hass.states.async_set(
            "sensor.evcc_pv_power",
            "6000",
            {"unit_of_measurement": "W", "friendly_name": "Test PV"},
        )
        hass.states.async_set(
            "sensor.evcc_grid_power",
            "-1000",
            {"unit_of_measurement": "W", "friendly_name": "Test Netz"},
        )
        hass.states.async_set(
            "sensor.evcc_home_power",
            "400",
            {"unit_of_measurement": "W", "friendly_name": "Test Haus"},
        )
        hass.states.async_set(
            "sensor.evcc_battery_soc",
            "65",
            {"unit_of_measurement": "%", "friendly_name": "Test Hausbatterie"},
        )
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": profile_entity.entity_id, "option": "Energie"},
            blocking=True,
        )
        check(len(fake.writes) == 256, f"Profil 'Energie' sendet 256 Pixel ({len(fake.writes)})")
        lit = sum(1 for p in device.pixels if max(p) > 0)
        check(lit > 0, f"Profil 'Energie' zeichnet Balken ({lit} Pixel)")
        energy_rows = ascii_matrix(device.pixels, 16, 16)
        print("\n  Energieprofil (PV 6000 W, Netz -1000 W, Haus 400 W, Batt 65 %):")
        print("  " + "\n  ".join(energy_rows))

        def bar_height(col: int) -> int:
            return sum(1 for row in energy_rows[:11] if row[col] != ".")

        check(bar_height(0) == 7, "PV-Balken: 60 % von 11 Reihen = 7 Reihen")
        check(bar_height(4) == 1, "Netz-Balken: 10 % = 1 Reihe")
        check(bar_height(8) == 4, "Haus-Balken: 40 % = 4 Reihen")
        check(bar_height(12) == 7, "Batt-Balken: 65 % = 7 Reihen")
        check(energy_rows[4][0] == "W", "weisse Kante an der Oberseite des PV-Balkens")
        check(energy_rows[4][12] == "W", "weisse Kante an der Oberseite des Batt-Balkens")
        check(energy_rows[11][0] != ".", "Label 'P' unter dem PV-Balken")
        check(energy_rows[11][12] != ".", "Label 'B' unter dem Batt-Balken")
        check(sum(1 for row in energy_rows[:4] for c in row if c != ".") == 0, "Balken bleiben im oberen Balkenbereich")

        # 1c) Automatische Aktualisierung der Profil-Anzeige
        entry_data = hass.data["pixcharge"][entry.entry_id]
        check(entry_data["profile_interval"] == 60, "Standard-Intervall 60 Sekunden")
        check(entry_data["profile_refresh_task"] is not None, "Refresh-Task ist gestartet")

        await hass.services.async_call(
            "pixcharge",
            "set_profile_interval",
            {"entity_id": entity.entity_id, "interval": 10},
            blocking=True,
        )
        check(entry_data["profile_interval"] == 10, "Intervall per Aktion auf 10 s gesetzt")
        check(
            "profile_interval" in hass.states.get(entity.entity_id).attributes,
            "Intervall in den Entity-Attributen sichtbar",
        )
        check(hass.states.get(entity.entity_id).attributes["current_profile"] == "Energie", "Aktuelles Profil gemerkt")

        fake.writes.clear()
        hass.states.async_set(
            "sensor.evcc_pv_power",
            "9500",
            {"unit_of_measurement": "W", "friendly_name": "Test PV"},
        )
        await asyncio.sleep(11.5)
        check(len(fake.writes) > 0, f"Profil wird automatisch nachgezeichnet ({len(fake.writes)} Pakete)")
        pv_rows = sum(1 for y in range(11) if max(device.pixels[y * 16 + 0]) > 0)
        check(pv_rows == 10, f"PV-Balken wächst live auf 10 Reihen ({pv_rows})")

        await hass.services.async_call(
            "pixcharge",
            "set_profile_interval",
            {"entity_id": entity.entity_id, "interval": 0},
            blocking=True,
        )
        check(entry_data["profile_refresh_task"] is None, "Intervall 0 stoppt die Automatik")

        # 1d) Profil 'Keines': das Display bleibt aus
        fake.writes.clear()
        device._sent_pixels = None
        await hass.services.async_call(
            "pixcharge",
            "show_profile",
            {"entity_id": entity.entity_id, "profile": "Keines"},
            blocking=True,
        )
        check(
            any(w[:5] == bytes([5, 0, 7, 1, 0]) for w in fake.writes),
            "Profil 'Keines' sendet Power-Off",
        )
        check(device.on is False, "Display nach 'Keines' aus")
        check(all(p == (0, 0, 0) for p in device.pixels), "Matrix vollständig schwarz")
        light_state = hass.states.get(entity.entity_id)
        check(light_state.state == "off", f"Light-Entity ist aus ({light_state.state})")
        check(
            light_state.attributes.get("current_profile") == "Keines",
            "Aktuelles Profil 'Keines' in den Attributen",
        )

        fake.writes.clear()
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": profile_entity.entity_id, "option": "Keines"},
            blocking=True,
        )
        check(
            hass.states.get(profile_entity.entity_id).state == "Keines",
            "Profil-Dropdown zeigt 'Keines'",
        )
        check(device.on is False, "Select 'Keines' hält das Display aus")

        # Das Intervall erzwingt 'aus': Display manuell an -> Refresh macht's wieder aus
        await hass.services.async_call(
            "pixcharge",
            "set_profile_interval",
            {"entity_id": entity.entity_id, "interval": 10},
            blocking=True,
        )
        await device.set_power(True)
        check(device.on is True, "Display manuell wieder angeknipst")
        fake.writes.clear()
        await asyncio.sleep(11.5)
        check(
            any(w[:5] == bytes([5, 0, 7, 1, 0]) for w in fake.writes),
            "Intervall-Refresh schaltet bei 'Keines' wieder aus",
        )
        check(device.on is False, "Display bleibt per Intervall aus")
        check(
            len(fake.writes) == 1,
            f"Refresh bei 'Keines': nur 1 Paket (Power-Off), Pixel gleich ({len(fake.writes)})",
        )
        await hass.services.async_call(
            "pixcharge",
            "set_profile_interval",
            {"entity_id": entity.entity_id, "interval": 0},
            blocking=True,
        )

    # 2) Dosisanzeige: Zahl + Balken
    fake.writes.clear()
    await hass.services.async_call(
        "pixcharge",
        "show_gauge",
        {"entity_id": entity.entity_id, "value": 12, "maximum": 100, "thresholds": [1, 10]},
        blocking=True,
    )
    rows = ascii_matrix(device.pixels, 16, 16)
    print("\n  " + "\n  ".join(rows))
    check(any(c != "." for c in rows[0]), "Zahl oben gezeichnet")
    check(rows[15][:11].count(".") == 0, "Balken füllt 11 von 16 Spalten")
    check(rows[15][10] == "W", "weisse Kante an der führenden Balkenseite")
    check(device.pixels[15 * 16 + 11] == (76, 0, 0), "dunkler Skalenstrich bei 75 %")
    check(device.pixels[15 * 16 + 12] == (0, 0, 0), "Balken endet nach 11 Spalten")

    # 3) Nur eine Zahl
    await hass.services.async_call(
        "pixcharge",
        "show_number",
        {"entity_id": entity.entity_id, "value": 0.35, "color": "#00aaff"},
        blocking=True,
    )
    lit = sum(1 for p in device.pixels if max(p) > 60)
    check(20 <= lit <= 40, f"Zahl 0.35 gezeichnet ({lit} Pixel)")

    # 4) Histogramm
    await hass.services.async_call(
        "pixcharge",
        "show_histogram",
        {
            "entity_id": entity.entity_id,
            "values": [16, 8, 4, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1],
        },
        blocking=True,
    )
    rows = ascii_matrix(device.pixels, 16, 16)
    print("\n  " + "\n  ".join(rows))
    check(all(r[0] != "." for r in rows), "vollster Balken (Spalte 0) über 16 Reihen")
    check(rows[15][3] != "." and rows[13][3] == ".", "Balken Spalte 3 = 2 Reihen (Höhe 2/16)")
    check(rows[15][15] != "." and rows[0][15] == ".", "Balken Spalte 15 = 1 Reihe")

    # 5) refresh sendet alle 256 Pixel
    fake.writes.clear()
    await hass.services.async_call(
        "pixcharge", "refresh", {"entity_id": entity.entity_id}, blocking=True
    )
    check(len(fake.writes) == 256, f"refresh sendet 256 Pixel ({len(fake.writes)})")

    # 6) Delta: gleicher Wert nochmal -> nur die Striche ändern sich
    fake.writes.clear()
    await hass.services.async_call(
        "pixcharge",
        "show_gauge",
        {"entity_id": entity.entity_id, "value": 12, "maximum": 100, "thresholds": [1, 10]},
        blocking=True,
    )
    first = len(fake.writes)
    fake.writes.clear()
    await hass.services.async_call(
        "pixcharge",
        "show_gauge",
        {"entity_id": entity.entity_id, "value": 12, "maximum": 100, "thresholds": [1, 10]},
        blocking=True,
    )
    check(first <= 256, f"erste Dosisanzeige: {first} Pakete")
    check(len(fake.writes) == 0, f"gleiche Anzeige nochmal: {len(fake.writes)} Pakete (Delta)")

    # 6b) Paint-Editor: ganze Matrix setzen, Gemälde speichern, laden, löschen
    def paint_pattern() -> list[str]:
        out = []
        for y in range(16):
            for x in range(16):
                if x == y:
                    out.append("#00ff00")
                elif x + y == 15:
                    out.append("#0000ff")
                else:
                    out.append("#000000")
        return out

    fake.writes.clear()
    device._sent_pixels = None
    await hass.services.async_call(
        "pixcharge",
        "set_matrix",
        {"entity_id": entity.entity_id, "colors": paint_pattern()},
        blocking=True,
    )
    check(len(fake.writes) == 256, f"set_matrix sendet alle 256 Pixel ({len(fake.writes)})")
    check(
        device.matrix_hex() == paint_pattern(),
        "set_matrix setzt jeden einzelnen Pixel",
    )

    await hass.services.async_call(
        "pixcharge",
        "save_painting",
        {"entity_id": entity.entity_id, "name": "Kreuz", "colors": paint_pattern()},
        blocking=True,
    )
    painting_file = CONFIG_DIR / "pixcharge_paintings" / "Kreuz.png"
    check(painting_file.exists(), "Gemälde als PNG im Ordner pixcharge_paintings")
    check(
        "Kreuz.png" in hass.states.get(entity.entity_id).attributes.get("paintings", []),
        "Gemälde im Attribut 'paintings' der Light-Entity",
    )

    painting_entity = next(
        (
            e
            for e in hass.states.async_all("select")
            if "gemalde" in e.entity_id.lower() or "gemälde" in str(e.attributes.get("friendly_name", "")).lower()
        ),
        None,
    )
    check(
        painting_entity is not None
        and "Kreuz.png" in (painting_entity.attributes.get("options") or []),
        f"Gemälde-Dropdown {painting_entity.entity_id if painting_entity else '—'} zeigt das Gemälde",
    )

    response = await hass.services.async_call(
        "pixcharge",
        "get_painting",
        {"entity_id": entity.entity_id, "name": "Kreuz.png"},
        blocking=True,
        return_response=True,
    )
    check(
        response.get("colors") == paint_pattern(),
        "get_painting gibt die Pixel zurück (Card lädt damit ins Malprogramm)",
    )

    await hass.services.async_call(
        "pixcharge", "clear", {"entity_id": entity.entity_id}, blocking=True
    )
    fake.writes.clear()
    await hass.services.async_call(
        "pixcharge",
        "show_painting",
        {"entity_id": entity.entity_id, "name": "Kreuz.png"},
        blocking=True,
    )
    check(len(fake.writes) == 32, f"show_painting sendet nur die 32 Kreuz-Pixel ({len(fake.writes)})")
    check(device.matrix_hex() == paint_pattern(), "show_painting malt das gespeicherte Gemälde")

    await hass.services.async_call(
        "pixcharge",
        "delete_painting",
        {"entity_id": entity.entity_id, "name": "Kreuz.png"},
        blocking=True,
    )
    check(not painting_file.exists(), "delete_painting löscht das Gemälde von der Platte")
    check(
        "Kreuz.png" not in hass.states.get(entity.entity_id).attributes.get("paintings", []),
        "Gemälde nach dem Löschen nicht mehr in der Liste",
    )

    # 6c) Bild hochladen und wieder löschen
    png = io.BytesIO()
    Image.new("RGB", (16, 16), (255, 0, 0)).save(png, format="PNG")
    await hass.services.async_call(
        "pixcharge",
        "upload_image",
        {
            "entity_id": entity.entity_id,
            "name": "Testbild",
            "image": base64.b64encode(png.getvalue()).decode(),
        },
        blocking=True,
    )
    image_file = CONFIG_DIR / "pixcharge_images" / "Testbild.png"
    check(image_file.exists(), "upload_image speichert im Ordner pixcharge_images")
    check(
        "Testbild.png" in hass.states.get(entity.entity_id).attributes.get("images", []),
        "Bild im Attribut 'images' der Light-Entity",
    )
    await hass.services.async_call(
        "pixcharge",
        "delete_image",
        {"entity_id": entity.entity_id, "name": "Testbild.png"},
        blocking=True,
    )
    check(not image_file.exists(), "delete_image löscht das Bild von der Platte")

    # 7) Auto-Reconnect: Gerät "offline" -> wieder sichtbar -> neu verbinden
    await fake.disconnect()
    device._on_disconnect(fake)
    await hass.async_block_till_done()
    check(not device.is_connected(), "Gerät nach simulierter Trennung offline")

    fake.writes.clear()
    connected_again = await device.connect_if_needed()
    check(connected_again, "Auto-Reconnect verbindet wieder")
    check(any(w[:5] == bytes([5, 0, 7, 1, 1]) for w in fake.writes), "Reconnect sendet Power-on")

    # 8) Options-Flow: bestehende Integration ohne Neuanlage konfigurieren
    options_result = await hass.config_entries.options.async_init(entry.entry_id)
    check(
        options_result["type"] == "form" and options_result["step_id"] == "init",
        "Options-Flow öffnet Formular",
    )
    if options_result["type"] == "form":
        options_result = await hass.config_entries.options.async_configure(
            options_result["flow_id"],
            {
                "reconnect_interval": 15,
                "profile_interval": 120,
                "profiles_json": json.dumps(
                    [
                        {
                            "name": "Eigens",
                            "bars": [
                                {
                                    "label": "Test",
                                    "entity": "sensor.pixcharge_test",
                                    "maximum": 100,
                                    "color": "#ffaa00",
                                }
                            ],
                        }
                    ]
                ),
            },
        )
        check(options_result["type"] == "create_entry", "Optionen werden gespeichert")
        await hass.async_block_till_done()
        updated = hass.config_entries.async_get_entry(entry.entry_id)
        check(
            updated is not None and updated.options.get("reconnect_interval") == 15,
            "Reconnect-Intervall gespeichert",
        )
        check(
            updated is not None and updated.options.get("profile_interval") == 120,
            "Profil-Intervall gespeichert",
        )
        await hass.async_block_till_done()
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        check(
            hass.data["pixcharge"].get(entry.entry_id, {}).get("profile_interval") == 120,
            "Neuer Intervall nach Reload aktiv",
        )
        check(
            updated is not None and "Eigens" in updated.options.get("profiles", ""),
            "Eigenes Profil gespeichert",
        )

    await hass.async_block_till_done()
    await hass.async_stop(force=True)
    print("\n---", "alles OK" if not failures else f"{len(failures)} Fehler")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
