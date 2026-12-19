#!/usr/bin/env python3
"""Probiere unbekannte BLE-Geräte: hat eines den PixCharge/iPIXEL Service (fa00)?"""

import asyncio
from bleak import BleakClient

CANDIDATES = [
    "7543FEAE-946C-3697-9666-9DF2442C5502",
    "4F8DB956-7563-A567-E511-4B73393B2D04",
    "22AA838D-625A-AF46-F4E5-B18A2C8A0AA6",
    "AE63CCAE-D6BF-DC8E-3E15-53446D76848D",
    "27BCD381-B5EC-0E63-769C-C24230AEF2BA",
]

async def probe(address: str) -> None:
    try:
        client = BleakClient(address, timeout=8.0)
        await client.connect()
        print(f"\n{address}: verbunden")
        for service in client.services:
            print(f"  Service {service.uuid}")
            for char in service.characteristics:
                print(f"    Char {char.uuid}  [{', '.join(char.properties)}]")
        await client.disconnect()
    except Exception as err:
        print(f"\n{address}: kein Connect ({err})")

async def main() -> None:
    for address in CANDIDATES:
        await probe(address)

if __name__ == "__main__":
    asyncio.run(main())
