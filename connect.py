"""
Verbindet sich mit einem BLE-Geraet und listet alle GATT-Services,
Characteristics (mit Properties) und Descriptors auf.

NUR-LESEND: es werden keine Daten geschrieben, keine Notifications
abonniert und nichts am Geraet veraendert. Reine Service-Discovery.

Aufruf:
    python connect.py AA:BB:CC:DD:EE:FF
    python connect.py AA:BB:CC:DD:EE:FF --read-safe   # liest zusaetzlich
                                                      # unkritische Infofelder
"""

import asyncio
import sys

from bleak import BleakClient, BleakScanner
from bleak.uuids import normalize_uuid_str

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Characteristics, die nur beschreibende Textfelder liefern - optional lesbar
SAFE_TO_READ = {
    normalize_uuid_str(u)
    for u in (
        "00002a00-0000-1000-8000-00805f9b34fb",  # Device Name
        "00002a24-0000-1000-8000-00805f9b34fb",  # Model Number
        "00002a25-0000-1000-8000-00805f9b34fb",  # Serial Number
        "00002a26-0000-1000-8000-00805f9b34fb",  # Firmware Revision
        "00002a27-0000-1000-8000-00805f9b34fb",  # Hardware Revision
        "00002a28-0000-1000-8000-00805f9b34fb",  # Software Revision
        "00002a29-0000-1000-8000-00805f9b34fb",  # Manufacturer Name
        "00002a4a-0000-1000-8000-00805f9b34fb",  # HID Information
        "00002a4b-0000-1000-8000-00805f9b34fb",  # HID Report Map
        "00002a19-0000-1000-8000-00805f9b34fb",  # Battery Level
    )
}

KNOWN = {
    "00001800": "Generic Access",
    "00001801": "Generic Attribute",
    "0000180a": "Device Information",
    "0000180f": "Battery Service",
    "00001812": "Human Interface Device (HID over GATT)",
    "0000fff0": "Vendor-Service (DJI: vermutlich DUML-Transport)",
    "0000fee9": "Nordic / DFU",
    "0000fe59": "Nordic DFU",
}


def label(uuid: str) -> str:
    short = uuid[:8].lower()
    return KNOWN.get(short, "")


def hexdump(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


async def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    do_read = "--read-safe" in sys.argv

    if not args:
        print("Aufruf: python connect.py <BLE-Adresse> [--read-safe]")
        sys.exit(1)

    address = args[0]

    print(f"Suche Geraet {address} ...")
    device = await BleakScanner.find_device_by_address(address, timeout=20.0)
    if device is None:
        print("Geraet nicht gefunden. Eingeschaltet? In Reichweite?")
        print("Tipp: erst 'python scan.py' laufen lassen.")
        sys.exit(2)

    print(f"Gefunden: {device.address}  ({device.name or 'kein Name'})")
    print("Verbinde (nur lesend, es wird nichts geschrieben) ...\n")

    async with BleakClient(device, timeout=30.0) as client:
        print(f"Verbunden. MTU = {client.mtu_size}\n")
        print("=" * 78)

        services = list(client.services)
        print(f"{len(services)} GATT-Service(s)\n")

        for service in services:
            tag = label(service.uuid)
            tag = f"   [{tag}]" if tag else ""
            print(f"SERVICE  {service.uuid}{tag}")
            if service.description and service.description != "Unknown":
                print(f"         ({service.description})")

            if not service.characteristics:
                print("         (keine Characteristics)")

            for char in service.characteristics:
                props = ", ".join(char.properties)
                ctag = label(char.uuid)
                ctag = f"   [{ctag}]" if ctag else ""
                print(f"  CHAR   {char.uuid}{ctag}")
                print(f"         handle=0x{char.handle:04X}  properties: {props}")
                if char.description and char.description != "Unknown":
                    print(f"         beschreibung: {char.description}")

                for desc in char.descriptors:
                    print(
                        f"    DESC {desc.uuid}  handle=0x{desc.handle:04X}"
                        f"  ({desc.description})"
                    )

                if do_read and "read" in char.properties:
                    if normalize_uuid_str(char.uuid) in SAFE_TO_READ:
                        try:
                            value = await client.read_gatt_char(char)
                            text = value.decode("utf-8", errors="replace").strip("\x00")
                            printable = text if text.isprintable() and text else ""
                            extra = f'  -> "{printable}"' if printable else ""
                            print(f"         wert ({len(value)} B): {hexdump(value)}{extra}")
                        except Exception as exc:  # noqa: BLE001
                            print(f"         wert: nicht lesbar ({exc})")

            print("-" * 78)

        # Kompakte Uebersicht: was ist fuer Zoomrad/Tasten interessant?
        print("\nKandidaten fuer eingehende Events (notify/indicate):")
        found_any = False
        for service in services:
            for char in service.characteristics:
                if {"notify", "indicate"} & set(char.properties):
                    found_any = True
                    print(
                        f"  {char.uuid}  (Service {service.uuid[:8]})"
                        f"  properties: {', '.join(char.properties)}"
                    )
        if not found_any:
            print("  (keine)")

        print("\nKandidaten zum Senden von Kommandos (write / write-without-response):")
        found_any = False
        for service in services:
            for char in service.characteristics:
                if {"write", "write-without-response"} & set(char.properties):
                    found_any = True
                    print(
                        f"  {char.uuid}  (Service {service.uuid[:8]})"
                        f"  properties: {', '.join(char.properties)}"
                    )
        if not found_any:
            print("  (keine)")

    print("\nVerbindung getrennt. Am Geraet wurde nichts veraendert.")


if __name__ == "__main__":
    asyncio.run(main())
