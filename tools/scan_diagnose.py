#!/usr/bin/env python3
"""Diagnose-Scan: zeigt alle gefundenen BLE-Gerate mit Name und Service-UUIDs."""

import asyncio

from bleak import BleakScanner


async def main() -> None:
    for i in range(3):
        print(f"--- Scan {i + 1} (15 s) ---")
        try:
            ads = await BleakScanner.discover(timeout=15.0, return_adv=True)
        except Exception as err:
            print(f"Scan-Fehler: {err}")
            continue
        if not ads:
            print("  keine Gerate gefunden")
        for addr, val in ads.items():
            device, adv = val if isinstance(val, tuple) else (val, val)
            name = getattr(device, "name", None) or adv.local_name or "(kein Name)"
            uuids = adv.service_uuids or []
            print(f"  {addr}  name={name!r}  rssi={adv.rssi}  uuids={uuids}")
        await asyncio.sleep(2.0)


if __name__ == "__main__":
    asyncio.run(main())
