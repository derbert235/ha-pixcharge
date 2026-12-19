#!/usr/bin/env python3
"""BLE-Brücke für PixCharge (iDotMatrix) — läuft nativ auf dem Mac.

Home Assistant (z. B. der HA-Test-Server im Docker-Container) hat auf macOS
keinen Zugriff auf den Bluetooth-Adapter. Diese Brücke macht das Radio:
Sie verbindet per GATT mit der Powerbank und stellt die PixCharge-
`bridge_url`-Endpunkte bereit. Die gesamte PixCharge-Logik bleibt in
Home Assistant — die Brücke sendet nur fertige Protokoll-Bytes.

Protokoll (entspricht `PixChargeDevice.remote_url` in ble.py):
  GET  /health    -> 200 {"ok": true, "connected": bool, ...}
                      503, solange keine GATT-Verbindung zum Gerät besteht
  POST /send      -> {"payload": [5, 0, 4, 128, 50]}  -> {"ok": true}
  GET  /response  -> letztes Notify (fa03) als {"payload": [...]} (für Diagnose)
  GET  /scan      -> entdeckte BLE-Geräte (Name, RSSI, Service-UUIDs)

Gerät wird per Name-Präfix (IDM-*, PC-15-*, ...) oder Service-UUID
000000fa-0000-1000-8000-00805f9b34fb erkannt; alternativ fix pinnen:
  --address A1EBD969-D67B-FC07-D165-B01C6EA980BF   (CoreBluetooth-UUID)

Start:
  .venv-bridge/bin/python tools/pixcharge_bridge.py --address auto --port 8090
  (venv anlegen: python3 -m venv .venv-bridge && .venv-bridge/bin/pip install bleak aiohttp)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from aiohttp import web
from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
LOGGER = logging.getLogger("pixcharge_bridge")

SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"
NAME_PREFIXES = ("led_ble", "pixcharge", "pc-15", "oricopix", "idot", "idm")


def _client_connected(client) -> bool:
    """bleak >= 3.0: `is_connected` ist eine Property, ältere Versionen eine Methode."""
    value = client.is_connected
    return bool(value()) if callable(value) else bool(value)


class Bridge:
    """Hält die GATT-Verbindung zur Powerbank und verwaltet Reconnects."""

    def __init__(self, address: str, match: str | None = None) -> None:
        self.address = address
        self.match = (match or "").lower()
        self.client: BleakClient | None = None
        self.write_char = None
        self.notify_char = None
        self.last_response: bytes | None = None
        self._lock = asyncio.Lock()
        self._connect_lock = asyncio.Lock()
        self._keepalive_task: asyncio.Task | None = None

    # ------------------------------------------------------------------
    # Entdeckung + Verbindung
    # ------------------------------------------------------------------
    def _matches(self, name: str, uuids: list[str]) -> bool:
        name = (name or "").lower()
        if self.match and self.match not in name:
            return False
        return SERVICE_UUID in uuids or any(name.startswith(p) for p in NAME_PREFIXES)

    async def find_device(self, timeout: float = 8.0) -> str | None:
        """Sucht die Powerbank; gibt die (macOS-)Adresse zurück oder None."""
        if self.address != "auto":
            return self.address
        try:
            devices = await BleakScanner.discover(timeout=timeout, return_adv=True)
        except Exception as err:
            LOGGER.warning("BLE-Scan fehlgeschlagen (Bluetooth an?): %s", err)
            return None
        for addr, value in devices.items():
            device, adv = value if isinstance(value, tuple) else (value, value)
            name = getattr(device, "name", "") or ""
            uuids = [u.lower() for u in getattr(adv, "service_uuids", [])]
            if self._matches(name, uuids):
                LOGGER.info("Gerät gefunden: %s (%s)", name or addr, addr)
                return addr
        return None

    async def connect(self) -> None:
        """GATT-Verbindung aufbauen (inkl. Notify-Subscription)."""
        async with self._connect_lock:
            if self.client is not None and _client_connected(self.client):
                return
            if self.client is not None:
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
                self.client = None

            addr = await self.find_device()
            if addr is None:
                raise BleakError(
                    "Kein PixCharge-Gerät gefunden (Name-Präfix "
                    f"{NAME_PREFIXES} oder Service {SERVICE_UUID}). "
                    "Power-Knopf am Gerät drücken und erneut versuchen."
                )

            client = BleakClient(addr, timeout=20.0)

            def _on_disconnected(_client) -> None:
                LOGGER.warning("Verbindung zum Gerät getrennt")

            client.disconnected_callback = _on_disconnected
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
                # Fallback: beliebiges schreibbares Characteristic
                for service in client.services:
                    for char in service.characteristics:
                        if write_char is None and "write" in char.properties:
                            write_char = char
            if write_char is None:
                await client.disconnect()
                raise BleakError("Gerät hat keinen fa02-Schreib-Characteristic")

            if notify_char is not None:
                try:
                    if hasattr(client, "start_notify"):
                        await client.start_notify(notify_char, self._on_notify)
                    else:
                        await client.subscribe(notify_char, self._on_notify)
                except Exception as err:  # Notify ist optional
                    LOGGER.debug("Notify nicht möglich: %s", err)
                    notify_char = None

            self.client = client
            self.write_char = write_char
            self.notify_char = notify_char
            self.address = addr
            LOGGER.info("Verbunden: %s (%s)", getattr(client, "name", None) or addr, addr)

    async def _on_notify(self, _handle: int, data: bytearray) -> None:
        self.last_response = bytes(data)
        LOGGER.debug("Notify: %s", self.last_response.hex())

    def is_connected(self) -> bool:
        return bool(self.client is not None and _client_connected(self.client))

    async def send(self, payload: bytes) -> None:
        """Byte-Paket an das Gerät schreiben (ATT-Quittung, wie in ble.py)."""
        async with self._lock:
            if not self.is_connected():
                await self.connect()
            assert self.client is not None and self.write_char is not None
            if hasattr(self.client, "write_gatt_char"):
                await self.client.write_gatt_char(self.write_char, payload, response=True)
            else:
                await self.client.write_characteristic(self.write_char, payload, response=True)

    async def close(self) -> None:
        async with self._connect_lock:
            if self.client is not None:
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
                self.client = None
            self.write_char = None
            self.notify_char = None

    async def start_keepalive(self) -> None:
        """Hintergrund-Aufgabe: disconnected Verbindungen neu aufbauen."""

        async def _loop() -> None:
            while True:
                await asyncio.sleep(15.0)
                if not self.is_connected():
                    try:
                        await self.connect()
                    except Exception as err:
                        LOGGER.debug("Reconnect fehlgeschlagen: %s", err)

        self._keepalive_task = asyncio.create_task(_loop())

    async def stop_keepalive(self) -> None:
        if self._keepalive_task is not None:
            self._keepalive_task.cancel()
            self._keepalive_task = None


def create_app(bridge: Bridge) -> web.Application:
    async def health(request: web.Request) -> web.Response:
        if not bridge.is_connected():
            return web.json_response(
                {"ok": False, "connected": False, "error": "Gerät nicht verbunden",
                 "address": bridge.address},
                status=503,
            )
        return web.json_response(
            {"ok": True, "connected": True, "address": bridge.address}
        )

    async def send(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "JSON erwartet"}, status=400)
        payload = data.get("payload")
        if not isinstance(payload, list):
            return web.json_response(
                {"ok": False, "error": "payload ist eine Liste von Bytes"}, status=400
            )
        try:
            await bridge.send(bytes(int(b) & 0xFF for b in payload))
        except Exception as err:
            return web.json_response({"ok": False, "error": str(err)}, status=500)
        return web.json_response({"ok": True})

    async def response_view(request: web.Request) -> web.Response:
        return web.json_response(
            {"payload": list(bridge.last_response) if bridge.last_response else []}
        )

    async def scan(request: web.Request) -> web.Response:
        found = await bridge.find_device(timeout=8.0)
        try:
            devices = await BleakScanner.discover(timeout=8.0, return_adv=True)
        except Exception as err:
            return web.json_response({"error": str(err)}, status=500)
        result = []
        for addr, value in devices.items():
            device, adv = value if isinstance(value, tuple) else (value, value)
            result.append(
                {
                    "address": addr,
                    "name": getattr(device, "name", None),
                    "rssi": getattr(adv, "rssi", None),
                    "matched": addr == found,
                }
            )
        return web.json_response(result)

    app = web.Application()
    app.router.add_get("/health", health)
    app.router.add_post("/send", send)
    app.router.add_get("/response", response_view)
    app.router.add_get("/scan", scan)
    return app


async def main() -> None:
    parser = argparse.ArgumentParser(description="BLE-Brücke für PixCharge (läuft auf dem Host)")
    parser.add_argument(
        "--address",
        default="auto",
        help="CoreBluetooth-UUID/MAC oder 'auto' (sucht per Name/Service-UUID)",
    )
    parser.add_argument("--match", default=None, help="nur Namen, die dieses Substring enthalten")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--host", default="0.0.0.0", help="Bind-Adresse (Docker: 0.0.0.0)")
    args = parser.parse_args()

    bridge = Bridge(args.address, match=args.match)
    app = create_app(bridge)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, args.host, args.port)
    await site.start()
    LOGGER.info("Bridge läuft auf http://%s:%d (Adresse: %s)", args.host, args.port, args.address)
    try:
        await bridge.start_keepalive()
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await bridge.stop_keepalive()
        await bridge.close()
        await runner.cleanup()
        LOGGER.info("Bridge beendet")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
