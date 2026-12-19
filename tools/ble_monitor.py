#!/usr/bin/env python3
"""Dauer-Monitor: wiederholte BLE-Scans über N Sekunden, zeigt alles Nicht-Apple."""

import asyncio
import sys
from datetime import datetime

from bleak import BleakScanner

DURATION = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
ROUND = 6.0

async def main() -> None:
    seen = {}
    rounds = int(DURATION / ROUND)
    for i in range(rounds):
        ads = await BleakScanner.discover(timeout=ROUND, return_adv=True)
        for addr, val in ads.items():
            device, adv = val if isinstance(val, tuple) else (val, val)
            if addr in seen:
                continue
            seen[addr] = True
            mfr = dict(adv.manufacturer_data)
            tag = "" if 76 in mfr else " <-- NICHT APPLE"
            name = getattr(device, "name", None) or ""
            print(
                f"{datetime.now():%H:%M:%S} | {addr} | {name!r} | "
                f"rssi={adv.rssi} | uuids={adv.service_uuids}{tag}"
            )
    print(f"Fertig: {len(seen)} verschiedene Geräte in {DURATION:.0f}s")

if __name__ == "__main__":
    asyncio.run(main())
