"""BLE-Client für das PixCharge PC-15-1C (iPIXEL-Color-Protokoll).

Protokoll (reverse-engineert, wie bei iPixel Color / BGLight):
  Paket: [LEN_LO][LEN_HI][CMD_LO][CMD_HI][DATEN...]  (alles little-endian)
  Service:   000000fa-0000-1000-8000-00805f9b34fb
  Schreiben: 0000fa02-0000-1000-8000-00805f9b34fb
  Notify:    0000fa03-0000-1000-8000-00805f9b34fb
"""

from __future__ import annotations

import asyncio
import datetime
import io
import logging
import math
import os
import re

import httpx
from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError
from PIL import Image

from .const import (
    CMD_BRIGHTNESS,
    CMD_DIY,
    CMD_POWER,
    CMD_SET_PIXEL,
    CMD_SET_TIME,
    CMD_UPSIDE_DOWN,
    DEFAULT_RECONNECT_INTERVAL,
    NAME_PREFIXES,
    NOTIFY_CHAR_UUID,
    PIXEL_MAP_NONE,
    PIXEL_MAPS,
    SERVICE_UUID,
    WRITE_CHAR_UUID,
    device_coords,
)

LOGGER = logging.getLogger(__name__)

# 3x5-Schrift für Zahlen und kurze Texte auf der Matrix (z. B. die Dosisrate)
FONT = {
    "0": ("XXX", "X.X", "X.X", "X.X", "XXX"),
    "1": ("XX.", ".X.", ".X.", ".X.", "XXX"),
    "2": ("XXX", "..X", "XXX", "X..", "XXX"),
    "3": ("XXX", "..X", "XXX", "..X", "XXX"),
    "4": ("X.X", "X.X", "XXX", "..X", "..X"),
    "5": ("XXX", "X..", "XXX", "..X", "XXX"),
    "6": ("XXX", "X..", "XXX", "X.X", "XXX"),
    "7": ("XXX", "..X", "..X", "..X", "..X"),
    "8": ("XXX", "X.X", "XXX", "X.X", "XXX"),
    "9": ("XXX", "X.X", "XXX", "..X", "XXX"),
    "A": ("XXX", "X.X", "XXX", "X.X", "X.X"),
    "B": ("XX.", "X.X", "XX.", "X.X", "XX."),
    "C": ("XXX", "X..", "X..", "X..", "XXX"),
    "D": ("XX.", "X.X", "X.X", "X.X", "XX."),
    "E": ("XXX", "X..", "XX.", "X..", "XXX"),
    "F": ("XXX", "X..", "XX.", "X..", "X.."),
    "G": ("XXX", "X..", "X.X", "X.X", "XXX"),
    "H": ("X.X", "X.X", "XXX", "X.X", "X.X"),
    "I": ("XXX", ".X.", ".X.", ".X.", "XXX"),
    "J": (".XX", "..X", "..X", "X.X", "XXX"),
    "K": ("X.X", "X.X", "XX.", "X.X", "X.X"),
    "L": ("X..", "X..", "X..", "X..", "XXX"),
    "M": ("X.X", "XXX", "XXX", "X.X", "X.X"),
    "N": ("X.X", "XX.", "X.X", "X.X", "X.X"),
    "O": ("XXX", "X.X", "X.X", "X.X", "XXX"),
    "P": ("XXX", "X.X", "XX.", "X..", "X.."),
    "Q": ("XXX", "X.X", "X.X", "XX.", ".X."),
    "R": ("XXX", "X.X", "XX.", "X.X", "X.X"),
    "S": ("XXX", "X..", "XXX", "..X", "XXX"),
    "T": ("XXX", ".X.", ".X.", ".X.", ".X."),
    "U": ("X.X", "X.X", "X.X", "X.X", "XXX"),
    "V": ("X.X", "X.X", "X.X", ".X.", ".X."),
    "W": ("X.X", "X.X", "XXX", "XXX", "X.X"),
    "X": ("X.X", "X.X", ".X.", "X.X", "X.X"),
    "Y": ("X.X", "X.X", ".X.", ".X.", ".X."),
    "Z": ("XXX", "..X", ".X.", "X..", "XXX"),
    "µ": (".X.", ".X.", "X.X", "X.X", "XXX"),
    "+": ("...", ".X.", "XXX", ".X.", "..."),
    "-": ("...", "...", "XXX", "...", "..."),
    "/": ("..X", "..X", ".X.", "X..", "X.."),
    ":": ("...", ".X.", ".X.", ".X.", "..."),
    "%": ("X.X", "X.X", ".X.", "X.X", "X.X"),
    "?": ("XXX", "..X", ".X.", "...", ".X."),
    "=": ("...", "XXX", "...", "XXX", "..."),
}


# Bekannte Geräte-Typen -> Matrixgröße (nur zur Diagnose)
DEVICE_DIMENSIONS = {
    128: (64, 64),
    129: (32, 32),
    130: (32, 16),
    131: (64, 16),
    132: (96, 16),
    133: (64, 20),
}


def _command(opcode: int, data: bytes = b"") -> bytes:
    """Baut ein iPIXEL-Kommandopaket."""
    total = 4 + len(data)
    return bytes([total & 0xFF, (total >> 8) & 0xFF, opcode & 0xFF, (opcode >> 8) & 0xFF]) + bytes(data)


def _client_connected(client) -> bool:
    """bleak >= 3.0: `is_connected` ist eine Property, ältere Versionen eine Methode."""
    value = client.is_connected
    return bool(value()) if callable(value) else bool(value)


def _text_cells(text: str) -> list[tuple[int, int]]:
    """Text in (dx, dy) Pixelpositionen einer 3x5-Schrift umwandeln."""
    cells: list[tuple[int, int]] = []
    col = 0
    for char in str(text):
        if char == " ":
            col += 2
            continue
        if char == ".":
            cells.append((col + 1, 4))
            col += 2
            continue
        glyph = FONT.get(char) or FONT.get(char.upper())
        if glyph is None:
            continue
        for dy, row in enumerate(glyph):
            for dx, bit in enumerate(row):
                if bit != ".":
                    cells.append((col + dx, dy))
        col += 4
    return cells


class ImageStore:
    """Gespeicherte Bilder/Gemälde im Konfigurationsverzeichnis von Home Assistant.

    Die Dateisystemzugriffe laufen in einem Executor-Thread, damit Home
    Assistant keine blockierenden Aufrufe im Event-Loop meldet.
    """

    def __init__(self, config_dir: str, subdir: str = "pixcharge_images") -> None:
        self.directory = os.path.join(config_dir, subdir)
        self.names: list[str] = []

    @staticmethod
    def _sanitize(name: str) -> str:
        name = re.sub(r"[^A-Za-z0-9._-]", "_", name or "").strip() or "bild"
        if not name.lower().endswith(".png"):
            name += ".png"
        return name

    def _scan(self) -> list[str]:
        try:
            return sorted(
                f for f in os.listdir(self.directory) if f.lower().endswith(".png")
            )
        except OSError:
            return []

    async def refresh(self) -> list[str]:
        self.names = await asyncio.to_thread(self._scan)
        return self.names

    def list_names(self) -> list[str]:
        return self.names

    async def save(self, name: str, png_bytes: bytes) -> str:
        filename = self._sanitize(name)

        def _write() -> None:
            os.makedirs(self.directory, exist_ok=True)
            with open(os.path.join(self.directory, filename), "wb") as fh:
                fh.write(png_bytes)

        await asyncio.to_thread(_write)
        if filename not in self.names:
            self.names.append(filename)
            self.names.sort()
        return filename

    async def load(self, name: str) -> bytes:
        filename = self._sanitize(name)

        def _read() -> bytes:
            with open(os.path.join(self.directory, filename), "rb") as fh:
                return fh.read()

        return await asyncio.to_thread(_read)

    def exists(self, name: str) -> bool:
        return os.path.exists(os.path.join(self.directory, self._sanitize(name)))

    async def delete(self, name: str) -> str:
        """Löscht ein gespeichertes Bild/Gemälde; OSError, wenn es fehlt."""
        filename = self._sanitize(name)

        def _remove() -> None:
            os.remove(os.path.join(self.directory, filename))

        await asyncio.to_thread(_remove)
        if filename in self.names:
            self.names.remove(filename)
        return filename


class PixChargeDevice:
    """Verbindung + Matrix-Zustand eines PixCharge-Pixel-Powerbanks."""

    def __init__(
        self,
        address: str,
        name: str,
        width: int = 16,
        height: int = 16,
        brightness: int = 100,
        images: ImageStore | None = None,
        paintings: ImageStore | None = None,
        remote_url: str | None = None,
        pixel_map: str = PIXEL_MAP_NONE,
        hass=None,
    ) -> None:
        self.address = address
        self.name = name
        self.hass = hass
        self.width = width
        self.height = height
        self.brightness = max(1, min(100, brightness))
        self.pixel_map = pixel_map if pixel_map in PIXEL_MAPS else PIXEL_MAP_NONE
        self.on = False
        self.images = images
        self.paintings = paintings
        self.remote_url = remote_url
        self.device_type: int | None = None
        self.last_response: bytes | None = None

        self.pixels: list[tuple[int, int, int]] = [(0, 0, 0)] * (width * height)
        self._sent_pixels: list[tuple[int, int, int]] | None = None
        self._client: BleakClient | None = None
        self._write_char = None
        self._http: httpx.AsyncClient | None = None
        self._remote_ok = False
        self._lock = asyncio.Lock()
        self._connect_lock = asyncio.Lock()
        self._reconnect_task: asyncio.Task | None = None
        self._entities: list = []
        self.last_reconnect_error: str | None = None

    # ------------------------------------------------------------------
    # Verbindung
    # ------------------------------------------------------------------
    def is_connected(self) -> bool:
        if self.remote_url:
            return self._remote_ok
        return bool(self._client and _client_connected(self._client))

    def _matches(self, name: str, uuids: list[str]) -> bool:
        name = (name or "").lower()
        return SERVICE_UUID in uuids or any(name.startswith(p) for p in NAME_PREFIXES)

    def register_entity(self, entity) -> None:
        """Entity merken, damit der Auto-Reconnect UI-Zustände aktualisieren kann."""
        if entity is not None:
            self._entities.append(entity)

    async def update_entities(self) -> None:
        """Zustände der zugehörigen Entities in Home Assistant aktualisieren."""
        await self._update_entities_state()

    async def _update_entities_state(self) -> None:
        for entity in self._entities:
            try:
                await entity.async_update_ha_state(force_refresh=True)
            except Exception as err:
                LOGGER.debug("PixCharge: Entity-Update fehlgeschlagen: %s", err)

    async def _discover_device(self):
        """Gerät suchen; gibt `(Adresse, BLEDevice)` zurück.

        Innerhalb von Home Assistant wird zuerst die Bluetooth-Discovery von
        HA/habluetooth verwendet. Das ist auf macOS nötig, weil CoreBluetooth
        die Adresse geändert hat und nur der HA-Scanner die verfügbaren
        Verbindungsslots koordiniert.
        """
        if self.hass is not None:
            try:
                from homeassistant.components.bluetooth.api import (
                    async_discovered_service_info,
                    async_request_active_scan,
                )
            except Exception:
                async_discovered_service_info = None
                async_request_active_scan = None

            if async_request_active_scan is not None:
                try:
                    await async_request_active_scan(self.hass, duration=5.0)
                except Exception as err:
                    LOGGER.debug("HA-Active-Scan nicht verfügbar: %s", err)

            if async_discovered_service_info is not None:
                try:
                    infos = async_discovered_service_info(self.hass, connectable=True)
                except Exception as err:
                    LOGGER.debug("HA-Bluetooth-Discovery nicht verfügbar: %s", err)
                else:
                    for info in infos:
                        uuids = [u.lower() for u in getattr(info, "service_uuids", [])]
                        if self._matches(getattr(info, "name", ""), uuids):
                            return info.address, getattr(info, "device", None)

        advertisements = await BleakScanner.discover(timeout=10.0, return_adv=True)
        for addr, value in advertisements.items():
            device, adv = value if isinstance(value, tuple) else (value, value)
            uuids = [u.lower() for u in getattr(adv, "service_uuids", [])]
            if self._matches(getattr(device, "name", ""), uuids):
                return addr, device
        return None, None

    async def connect_if_needed(self) -> bool:
        """Connect only if the device is currently unreachable."""
        if self.is_connected():
            return True

        async with self._connect_lock:
            if self.is_connected():
                return True

            try:
                await self.connect()
                LOGGER.info(
                    "PixCharge automatisch verbunden: %s (%s)", self.address, self.name
                )
                await self._update_entities_state()
                self.last_reconnect_error = None
                return True
            except Exception as err:
                self.last_reconnect_error = str(err)
                LOGGER.debug(
                    "Auto-Reconnect zu PixCharge %s fehlgeschlagen: %s",
                    self.address,
                    err,
                )
                return False

    def start_auto_reconnect(self, interval: int = DEFAULT_RECONNECT_INTERVAL) -> None:
        """Start a background task that reconnects after a disconnect/offline state."""
        if self._reconnect_task is not None:
            return

        interval = max(5, int(interval or DEFAULT_RECONNECT_INTERVAL))

        async def _loop() -> None:
            while True:
                await asyncio.sleep(interval)
                if await self.connect_if_needed():
                    LOGGER.debug("PixCharge Auto-Reconnect erfolgreich")

        self._reconnect_task = asyncio.create_task(_loop())
        LOGGER.info(
            "PixCharge Auto-Reconnect startet alle %s Sekunden", interval
        )

    def stop_auto_reconnect(self) -> None:
        if self._reconnect_task is not None:
            self._reconnect_task.cancel()
            self._reconnect_task = None

    async def connect(self) -> None:
        if self.remote_url:
            if self._http is None:
                self._http = httpx.AsyncClient(timeout=15.0)
            resp = await self._http.get(self.remote_url.rstrip("/") + "/health")
            if resp.status_code != 200:
                raise BleakError(f"BLE-Brücke {self.remote_url} nicht erreichbar")
            self._remote_ok = True
            LOGGER.info("PixCharge über Brücke %s verbunden", self.remote_url)
            return

        if self.is_connected():
            return

        # Viele iDotMatrix-Geräte advertisieren nur sporadisch. Vor dem Connect
        # den CoreBluetooth-Cache auffrischen, sonst "device not found".
        found_addr, found_device = await self._discover_device()
        if found_addr:
            self.address = found_addr

        if found_device is None:
            raise BleakError(
                "PixCharge-Gerät nicht sichtbar. Power-Knopf am Gerät drücken und "
                "erneut versuchen."
            )

        # Innerhalb von Home Assistant (habluetooth) gibt es ein geteiltes
        # CoreBluetooth-Backend mit begrenzten Verbindungsslots. establish_connection
        # koordiniert diese Slots; ein nacktes BleakClient.connect() kann dadurch
        # "No backend with an available connection slot" verursachen.
        try:
            from bleak_retry_connector import establish_connection  # type: ignore
        except ImportError:
            establish_connection = None

        if establish_connection is not None:
            client = await establish_connection(
                BleakClient,
                found_device,
                self.name,
                disconnected_callback=self._on_disconnect,
            )
        else:
            client = BleakClient(found_device, timeout=20.0)
            await client.connect()

        write_char = notify_char = None
        for service in client.services:
            for char in service.characteristics:
                uuid = char.uuid.lower()
                if uuid == WRITE_CHAR_UUID:
                    write_char = char
                elif uuid == NOTIFY_CHAR_UUID:
                    notify_char = char
        # Fallback: beliebige Schreib-/Notify-Characteristics
        if write_char is None or notify_char is None:
            for service in client.services:
                for char in service.characteristics:
                    props = char.properties
                    if write_char is None and "write" in props:
                        write_char = char
                    if notify_char is None and "notify" in props:
                        notify_char = char
        if write_char is None:
            await client.disconnect()
            raise BleakError("Kein Schreib-Characteristic am Gerät gefunden")

        self._client = client
        self._write_char = write_char
        self._sent_pixels = None  # neue Verbindung -> alles neu senden

        if notify_char is not None:
            try:
                if hasattr(client, "start_notify"):
                    await client.start_notify(notify_char, self._on_notify)
                else:
                    await client.subscribe(notify_char, self._on_notify)
            except Exception as err:  # pragma: no cover - Notify ist optional
                LOGGER.debug("Notify nicht möglich: %s", err)

        # Gerät initialisieren (Zeit im Format der Hersteller-App)
        now = datetime.datetime.now()
        await self._send(
            CMD_SET_TIME,
            bytes(
                [
                    now.year % 100,
                    now.month,
                    now.day,
                    now.weekday() + 1,
                    now.hour,
                    now.minute,
                    now.second,
                ]
            ),
        )
        if self.last_response and len(self.last_response) >= 5:
            self.device_type = self.last_response[4]
            dims = DEVICE_DIMENSIONS.get(self.device_type)
            if dims:
                LOGGER.debug("Gerätetyp %s gemeldet: %sx%s", self.device_type, *dims)

        if not self.on:
            await self._send(CMD_POWER, bytes([1]), response=True)
            self.on = True

    async def disconnect(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
        self._remote_ok = False
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:  # pragma: no cover
                pass
            self._client = None
            self._write_char = None
            self.on = False

    async def _ensure_connected(self) -> None:
        if not self.is_connected():
            LOGGER.info("Verbindung zu PixCharge %s neu aufbauen", self.address)
            if not await self.connect_if_needed():
                raise BleakError(
                    f"PixCharge-Gerät nicht erreichbar: {self.last_reconnect_error}"
                )

    def _on_notify(self, handle: int, data: bytearray) -> None:
        self.last_response = bytes(data)
        LOGGER.debug("Notify (%s): %s", handle, self.last_response.hex())

    def _on_disconnect(self, client) -> None:
        LOGGER.info("PixCharge: Verbindung zum Gerät getrennt")
        if self._client is client:
            self._client = None
            self._write_char = None
            self._sent_pixels = None
            self.on = False

    async def _send(self, opcode: int, data: bytes = b"", response: bool = False) -> None:
        payload = _command(opcode, data)
        if self.remote_url:
            resp = await self._http.post(
                self.remote_url.rstrip("/") + "/send",
                json={"payload": list(payload)},
            )
            body = resp.json() if resp.text else {}
            if resp.status_code != 200 or not body.get("ok"):
                raise BleakError(f"Brücke meldete Fehler: {body.get('error', resp.status_code)}")
            return
        # response=True quittiert auf ATT-Ebene: Live-Test zeigte, dass
        # Pixel-Writes ohne Quittung verloren gehen können.
        if hasattr(self._client, "write_gatt_char"):
            await self._client.write_gatt_char(self._write_char, payload, response=response)
        else:
            await self._client.write_characteristic(self._write_char, payload, response=response)

    # ------------------------------------------------------------------
    # Anzeige
    # ------------------------------------------------------------------
    async def set_power(self, on: bool) -> None:
        async with self._lock:
            await self._ensure_connected()
            await self._send(CMD_POWER, bytes([1 if on else 0]))
            self.on = on
            self._sent_pixels = None  # beim Schalten resettet das Display
            if on:
                # DIY-Modus aktivieren, damit Pixelbefehle direkt wirken
                await self._send(CMD_DIY, bytes([1]))
                await self._send(CMD_BRIGHTNESS, bytes([self.brightness]))
                await self._send_all_pixels()

    async def set_brightness(self, value: int) -> None:
        value = max(1, min(100, int(value)))
        self.brightness = value
        async with self._lock:
            await self._ensure_connected()
            await self._send(CMD_BRIGHTNESS, bytes([value]))

    @staticmethod
    def _pixel_data(rgb: tuple[int, int, int], x: int, y: int) -> bytes:
        """iDotMatrix-Graffiti-Befehl: [0, R, G, B, X, Y] (führende 0 ist Pflicht)."""
        r, g, b = (int(c) & 0xFF for c in rgb)
        return bytes([0, r, g, b, x & 0xFF, y & 0xFF])

    def _device_xy(self, x: int, y: int) -> tuple[int, int]:
        """Bildkoordinaten (x = Spalte, y = Zeile) -> Koordinaten des Panels."""
        return device_coords(x, y, self.width, self.height, self.pixel_map)

    async def set_pixel(self, x: int, y: int, color: tuple[int, int, int]) -> None:
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise ValueError(
                f"Pixel ({x},{y}) liegt außerhalb der Matrix {self.width}x{self.height}"
            )
        rgb = (int(color[0]) & 0xFF, int(color[1]) & 0xFF, int(color[2]) & 0xFF)
        self.pixels[y * self.width + x] = rgb
        async with self._lock:
            await self._ensure_connected()
            await self._send(
                CMD_SET_PIXEL,
                self._pixel_data(rgb, *self._device_xy(x, y)),
                response=True,
            )

    async def fill(self, color: tuple[int, int, int]) -> None:
        for i in range(self.width * self.height):
            self.pixels[i] = (int(color[0]) & 0xFF, int(color[1]) & 0xFF, int(color[2]) & 0xFF)
        async with self._lock:
            await self._ensure_connected()
            await self._send_all_pixels()

    async def set_fullscreen_color(self, color: tuple[int, int, int]) -> None:
        """Schneller Weg: die "Vollfläche"-Funktion des Geräts (1 Befehl statt 256)."""
        rgb = (int(color[0]) & 0xFF, int(color[1]) & 0xFF, int(color[2]) & 0xFF)
        for i in range(self.width * self.height):
            self.pixels[i] = rgb
        async with self._lock:
            await self._ensure_connected()
            await self._send(CMD_FULLCOLOR, bytes(rgb))

    async def clear(self) -> None:
        await self.fill((0, 0, 0))

    async def show_off(self) -> None:
        """Profil 'Keines': Matrix leeren und das Display ausschalten."""
        await self.clear()
        await self.set_power(False)
        await self.update_entities()

    # ------------------------------------------------------------------
    # Pegel- / Histogramm-Anzeige (für Messwerte aus Home Assistant)
    # ------------------------------------------------------------------
    async def _write_matrix(self, rows: list[list[tuple[int, int, int]]]) -> None:
        self.pixels = [rgb for row in rows for rgb in row]
        async with self._lock:
            await self._ensure_connected()
            await self._send_all_pixels()

    @staticmethod
    def _status_color(value: float, thresholds) -> tuple[int, int, int]:
        """Grün < Schwelle 1, gelb < Schwelle 2, sonst rot."""
        if thresholds and len(thresholds) >= 2:
            if value >= thresholds[1]:
                return (255, 0, 0)
            if value >= thresholds[0]:
                return (255, 255, 0)
        return (0, 255, 0)

    @staticmethod
    def _fraction(value: float, minimum: float, maximum: float, scale: str) -> float:
        """Wert als 0.0 .. 1.0, linear oder logarithmisch (für Pegelanzeigen)."""
        try:
            v = float(value)
        except (TypeError, ValueError):
            return 0.0
        if v <= 0:
            return 0.0
        if scale == "log":
            lo = math.log10(max(minimum, 1e-9))
            hi = math.log10(max(maximum, minimum * 10))
            if hi <= lo:
                return 1.0
            return min(1.0, max(0.0, (math.log10(max(v, minimum)) - lo) / (hi - lo)))
        return min(1.0, max(0.0, v / maximum))

    def _column_matrix(
        self,
        heights: list[float],
        colors: list[tuple[int, int, int]],
    ) -> list[list[tuple[int, int, int]]]:
        """Spaltenhöhen (0..H) -> Matrix; die Balken wachsen von unten nach oben."""
        rows = [[(0, 0, 0)] * self.width for _ in range(self.height)]
        for col, height in enumerate(heights[: self.width]):
            filled = max(0, min(self.height, int(round(height))))
            color = colors[col] if col < len(colors) else (colors[0] if colors else (0, 255, 0))
            for row in range(self.height - filled, self.height):
                rows[row][col] = color
        return rows

    async def show_level(
        self,
        value: float,
        maximum: float = 100.0,
        minimum: float = 0.1,
        scale: str = "log",
        thresholds: tuple[float, float] | None = None,
        color: tuple[int, int, int] | None = None,
    ) -> None:
        """Pegelanzeige: Balken füllt die Matrix von links nach rechts."""
        fraction = self._fraction(value, minimum, maximum, scale)
        filled = int(round(fraction * self.width))
        status = color or self._status_color(float(value or 0.0), thresholds)
        heights = [self.height] * filled + [0] * (self.width - filled)
        colors = [status] * self.width
        if filled:
            colors[filled - 1] = (255, 255, 255)  # leading Kante
        await self._write_matrix(self._column_matrix(heights, colors))

    async def show_histogram(
        self,
        values: list[float],
        maximum: float | None = None,
        thresholds: tuple[float, float] | None = None,
        color: tuple[int, int, int] | None = None,
    ) -> None:
        """16 Balken, einer pro Spalte – Höhe = Wert (z. B. ein 16-Bin-Spektrum)."""
        vals = [float(v) for v in list(values)[: self.width]]
        peak = float(maximum) if maximum else (max(vals) if vals else 1.0)
        if peak <= 0:
            peak = 1.0
        heights = [min(self.height, (v / peak) * self.height) for v in vals]
        colors = [color or self._status_color(v, thresholds) for v in vals]
        await self._write_matrix(self._column_matrix(heights, colors))

    # ------------------------------------------------------------------
    # Profile: mehrere Balken für Systemwerte, z. B. CPU und RAM
    # ------------------------------------------------------------------
    @staticmethod
    def _profile_rgb(color) -> tuple[int, int, int]:
        if isinstance(color, (list, tuple)) and len(color) >= 3:
            return (int(color[0]) & 0xFF, int(color[1]) & 0xFF, int(color[2]) & 0xFF)
        if isinstance(color, dict):
            return (int(color.get("r", 0)) & 0xFF, int(color.get("g", 0)) & 0xFF, int(color.get("b", 0)) & 0xFF)
        if isinstance(color, str):
            s = color.strip().lstrip("#")
            if len(s) == 6 and all(c in "0123456789abcdefABCDEF" for c in s):
                return tuple(int(s[i : i + 2], 16) for i in (0, 2, 4))
        return (255, 255, 255)

    def _profile_matrix(self, bars: list[dict]) -> list[list[tuple[int, int, int]]]:
        rows = [[(0, 0, 0) for _ in range(self.width)] for _ in range(self.height)]
        n = min(len(bars), self.height)
        if n == 0:
            return rows

        def percent(bar: dict) -> float:
            # profiles.py berechnet den Anteil bereits; wenn er fehlt, aus Wert und Maximum ableiten
            if "percent" in bar:
                try:
                    value = float(bar["percent"])
                except (TypeError, ValueError):
                    value = 0.0
                return max(0.0, min(100.0, value))

            try:
                value = float(bar.get("value", 0.0))
            except (TypeError, ValueError):
                value = 0.0
            maximum = float(bar.get("maximum", 100.0) or 100.0)
            if maximum <= 0:
                maximum = 100.0
            return max(0.0, min(100.0, 100.0 * value / maximum))

        def filled_columns(bar: dict) -> int:
            return max(0, min(self.width, int(round(percent(bar) * self.width / 100.0))))

        # Für zwei Profile nutzen wir einen Label-Layout mit Text + Balken.
        if n <= 2 and self.height >= 12:
            chunk = max(6, self.height // n)
            bar_height = 2

            for i, bar in enumerate(bars[:n]):
                rgb = self._profile_rgb(bar.get("color"))
                start = i * chunk

                label = str(bar.get("label", "")).strip()
                if label:
                    cells = _text_cells(label)
                    if cells:
                        label_width = max(dx for dx, _ in cells) + 1
                        start_x = max(0, min(self.width - label_width, (self.width - label_width) // 2))
                        for dx, dy in cells:
                            x = start_x + dx
                            y = start + dy
                            if 0 <= x < self.width and 0 <= y < self.height:
                                rows[y][x] = rgb

                bar_row = min(start + 6, self.height - bar_height)
                filled = filled_columns(bar)
                for row in range(bar_row, min(bar_row + bar_height, self.height)):
                    for col in range(filled):
                        rows[row][col] = rgb
                    if filled:
                        rows[row][filled - 1] = (255, 255, 255)

                dim = tuple(int(c * 0.25) for c in rgb)
                scale_row = min(start + chunk - 1, self.height - 1)
                for col in range(filled, self.width):
                    if (col + 1) % 4 == 0:
                        rows[scale_row][col] = dim

            return rows

        # Vertical layout for 3-4 bars: colored vertical bars + one-character labels.
        if n >= 3 and self.height >= 10:
            label_height = 5
            bar_area_height = max(1, self.height - label_height)
            gap = 1 if n > 1 else 0
            col_width = max(1, (self.width - (n - 1) * gap) // n)

            for i, bar in enumerate(bars[:n]):
                rgb = self._profile_rgb(bar.get("color"))
                filled_rows = max(0, min(bar_area_height, int(round(percent(bar) * bar_area_height / 100.0))))
                start_col = i * (col_width + gap)
                end_col = min(start_col + col_width, self.width)

                if filled_rows:
                    top_row = self.height - label_height - filled_rows
                    for row in range(top_row, self.height - label_height):
                        for col in range(start_col, end_col):
                            rows[row][col] = rgb if row != top_row else (255, 255, 255)

                short_label = str(bar.get("short_label") or bar.get("label") or "").strip()[:1] or "?"
                cells = _text_cells(short_label)
                if cells:
                    label_width = max(dx for dx, _ in cells) + 1
                    x_offset = start_col + max(0, (col_width - label_width) // 2)
                    for dx, dy in cells:
                        x = x_offset + dx
                        y = self.height - label_height + dy
                        if 0 <= x < self.width and 0 <= y < self.height:
                            rows[y][x] = rgb

            return rows

        # Kompaktlayout für mehr Balken: jeder Balken bekommt eine eigene Zeilengruppe.
        chunk = max(1, self.height // n)
        bar_height = max(1, min(2, chunk))

        for i, bar in enumerate(bars[:n]):
            rgb = self._profile_rgb(bar.get("color"))
            filled = filled_columns(bar)
            row = i * chunk + max(0, chunk // 2 - bar_height // 2)
            for r in range(row, min(row + bar_height, self.height)):
                for col in range(filled):
                    rows[r][col] = rgb
                if filled:
                    rows[r][filled - 1] = (255, 255, 255)

        return rows

    async def show_profile(self, bars: list[dict]) -> None:
        """Zeigt ein Profil auf der Matrix.

        Eine leere Balkenliste (z. B. das Profil 'Keines') schaltet das
        Display komplett aus. Ist das Display aus, wird es zum Zeichnen
        eines echten Profils automatisch wieder angeknipst.
        """
        if not bars:
            await self.show_off()
            return
        if not self.on:
            await self.set_power(True)
        await self._write_matrix(self._profile_matrix(bars))

    # ------------------------------------------------------------------
    # Zahlenanzeige (3x5-Schrift) – Messwert direkt auf der Matrix
    # ------------------------------------------------------------------
    @staticmethod
    def _format_number(value: float, decimals: int | None = None) -> str:
        """Wert als Text, automatisch mit passenden Nachkommastellen."""
        try:
            v = float(value)
        except (TypeError, ValueError):
            return ""
        if decimals is None:
            a = abs(v)
            decimals = 0 if a >= 100 else 1 if a >= 10 else 1 if a >= 1 else 2
        text = f"{v:.{decimals}f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text

    def _blank_matrix(self) -> list[list[tuple[int, int, int]]]:
        return [[(0, 0, 0)] * self.width for _ in range(self.height)]

    def _text_matrix(
        self,
        text: str,
        color: tuple[int, int, int],
        row: int = 0,
        center: bool = True,
    ) -> list[list[tuple[int, int, int]]]:
        """Text (3x5-Schrift) in eine Matrix schreiben, zentriert."""
        rows = self._blank_matrix()
        cells = _text_cells(text)
        if not cells:
            return rows
        width = max(dx for dx, _ in cells) + 1
        start = (self.width - width) // 2 if center else 0
        start = max(0, min(start, self.width - width))
        rgb = (int(color[0]) & 0xFF, int(color[1]) & 0xFF, int(color[2]) & 0xFF)
        for dx, dy in cells:
            x, y = start + dx, row + dy
            if 0 <= x < self.width and 0 <= y < self.height:
                rows[y][x] = rgb
        return rows

    async def show_number(
        self,
        value: float,
        decimals: int | None = None,
        color: tuple[int, int, int] = (0, 255, 0),
        row: int = 0,
        text: str | None = None,
    ) -> None:
        """Messwert als Zahl auf der Matrix (ohne Balken)."""
        label = text if text is not None else self._format_number(value, decimals)
        await self._write_matrix(self._text_matrix(label, color, row=row))

    def _gauge_matrix(
        self,
        value: float,
        maximum: float = 100.0,
        minimum: float = 0.1,
        scale: str = "log",
        thresholds: tuple[float, float] | None = None,
        color: tuple[int, int, int] | None = None,
        text: str | None = None,
        decimals: int | None = None,
    ) -> list[list[tuple[int, int, int]]]:
        fraction = self._fraction(value, minimum, maximum, scale)
        status = color or self._status_color(float(value or 0.0), thresholds)
        label = text if text is not None else self._format_number(value, decimals)
        rows = self._text_matrix(label, status, row=0)

        top = min(6, self.height)
        filled = int(round(fraction * self.width))
        for col in range(filled):
            rgb = (255, 255, 255) if col == filled - 1 else status
            for row in range(top, self.height):
                rows[row][col] = rgb

        # Skalenstriche alle 25 % in der untersten Zeile
        dim = tuple(int(c * 0.3) for c in status)
        for col in range(filled, self.width):
            if (col + 1) % 4 == 0:
                rows[self.height - 1][col] = dim

        return rows

    async def show_gauge(
        self,
        value: float,
        maximum: float = 100.0,
        minimum: float = 0.1,
        scale: str = "log",
        thresholds: tuple[float, float] | None = None,
        color: tuple[int, int, int] = None,
        text: str | None = None,
        decimals: int | None = None,
    ) -> None:
        """Zahl oben, Pegel-Balken darunter: die Dosisrate auf einen Blick."""
        await self._write_matrix(
            self._gauge_matrix(
                value,
                maximum=maximum,
                minimum=minimum,
                scale=scale,
                thresholds=thresholds,
                color=color,
                text=text,
                decimals=decimals,
            )
        )

    async def set_upside_down(self, enabled: bool) -> None:
        async with self._lock:
            await self._ensure_connected()
            await self._send(CMD_UPSIDE_DOWN, bytes([1 if enabled else 0]))

    async def _send_all_pixels(self, force: bool = False) -> None:
        """Pixel senden – nur die, die sich seit der letzten Übertragung ändern.

        Pixelbefehle werden mit response=True (ATT-Quittung) gesendet; der
        Live-Test zeigte, dass unquittierte Writes verloren gingen. Durch das
        Delta-Verfahren sind Pegel-Updates meist mit nur wenigen Paketen
        möglich (~5 s für ein volles 16x16-Bild).
        """
        w, h = self.width, self.height
        previous = None if force else self._sent_pixels
        sent = list(self.pixels)
        changed = 0
        for index, rgb in enumerate(self.pixels):
            if previous is not None and previous[index] == rgb:
                continue
            x, y = index % w, index // w
            await self._send(
                CMD_SET_PIXEL,
                self._pixel_data(rgb, *self._device_xy(x, y)),
                response=True,
            )
            changed += 1
        self._sent_pixels = sent
        LOGGER.debug("PixCharge: %d/%d Pixel gesendet", changed, w * h)

    async def refresh(self) -> None:
        """Alle 256 Pixel nochmal senden (falls das Display verstört ist)."""
        async with self._lock:
            await self._ensure_connected()
            await self._send_all_pixels(force=True)

    # ------------------------------------------------------------------
    # Bilder
    # ------------------------------------------------------------------
    def _pixels_from_image(self, image_bytes: bytes) -> list[tuple[int, int, int]]:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        img = img.resize((self.width, self.height), Image.LANCZOS)
        return [img.getpixel((x, y)) for y in range(self.height) for x in range(self.width)]

    async def display_image_bytes(self, image_bytes: bytes, name: str | None = None) -> str | None:
        """Bild (PNG/JPG/...) decodieren, auf Matrixgröße bringen und anzeigen."""
        pixels = self._pixels_from_image(image_bytes)
        saved = None
        if self.images is not None and name:
            resized = io.BytesIO()
            img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
            img = img.resize((self.width, self.height), Image.LANCZOS)
            img.save(resized, format="PNG")
            saved = await self.images.save(name, resized.getvalue())
        self.pixels = pixels
        async with self._lock:
            await self._ensure_connected()
            await self._send_all_pixels()
        return saved

    async def show_saved_image(self, name: str) -> None:
        if self.images is None:
            raise ValueError("Kein Bild-Speicher eingerichtet")
        data = await self.images.load(name)
        await self.display_image_bytes(data, name)

    async def delete_image(self, name: str) -> str:
        """Hochgeladenes Bild aus dem Bild-Speicher löschen."""
        if self.images is None:
            raise ValueError("Kein Bild-Speicher eingerichtet")
        return await self.images.delete(name)

    # ------------------------------------------------------------------
    # Gemälde (vom Paint-Editor der Lovelace-Card)
    # ------------------------------------------------------------------
    @staticmethod
    def _normalize_pixels(pixels: list) -> list[tuple[int, int, int]]:
        return [(int(c[0]) & 0xFF, int(c[1]) & 0xFF, int(c[2]) & 0xFF) for c in pixels]

    def _check_pixels(self, pixels: list) -> list[tuple[int, int, int]]:
        if len(pixels) != self.width * self.height:
            raise ValueError(
                f"Erwartet {self.width * self.height} Pixel "
                f"({self.width}x{self.height}), erhalten: {len(pixels)}"
            )
        return self._normalize_pixels(pixels)

    async def set_matrix(self, pixels: list) -> None:
        """Ganze Matrix setzen – der Paint-Editor sendet damit seinen ganzen Zustand."""
        self.pixels = self._check_pixels(pixels)
        async with self._lock:
            await self._ensure_connected()
            await self._send_all_pixels()

    def _png_from_pixels(self, pixels: list[tuple[int, int, int]]) -> bytes:
        """Pixelliste (zeilenweise) als PNG in Matrixgröße."""
        img = Image.new("RGB", (self.width, self.height))
        for y in range(self.height):
            for x in range(self.width):
                img.putpixel((x, y), pixels[y * self.width + x])
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()

    async def save_painting(self, name: str, pixels: list | None = None) -> str:
        """Aktuellen Matrix-Zustand (oder die Pixel des Editors) als Gemälde sichern."""
        if self.paintings is None:
            raise ValueError("Kein Gemälde-Speicher eingerichtet")
        src = self._check_pixels(pixels if pixels is not None else list(self.pixels))
        return await self.paintings.save(name, self._png_from_pixels(src))

    async def show_painting(self, name: str) -> None:
        """Gespeichertes Gemälde auf der Matrix zeigen."""
        if self.paintings is None:
            raise ValueError("Kein Gemälde-Speicher eingerichtet")
        data = await self.paintings.load(name)
        self.pixels = self._pixels_from_image(data)
        async with self._lock:
            await self._ensure_connected()
            await self._send_all_pixels()

    async def load_painting_pixels(self, name: str) -> list[tuple[int, int, int]]:
        """Pixel eines Gemäldes holen, ohne das Gerät zu verändern."""
        if self.paintings is None:
            raise ValueError("Kein Gemälde-Speicher eingerichtet")
        data = await self.paintings.load(name)
        return self._pixels_from_image(data)

    async def delete_painting(self, name: str) -> str:
        """Gemälde aus dem Gemälde-Speicher löschen."""
        if self.paintings is None:
            raise ValueError("Kein Gemälde-Speicher eingerichtet")
        return await self.paintings.delete(name)

    def list_paintings(self) -> list[str]:
        return self.paintings.list_names() if self.paintings is not None else []

    def matrix_hex(self) -> list[str]:
        return [f"#{r:02x}{g:02x}{b:02x}" for r, g, b in self.pixels]
