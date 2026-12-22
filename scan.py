"""
BLE-Scanner: sammelt 15 Sekunden lang Advertisements und gibt
Adresse, Name, RSSI, Hersteller-Daten und Service-UUIDs aus.

Rein passiv/lesend - es wird nichts verbunden und nichts geschrieben.

Aufruf:  python scan.py [sekunden]
"""

import asyncio
import sys
from datetime import datetime

from bleak import BleakScanner

# Geraetenamen koennen Emojis enthalten -> Windows-Konsole (cp1252) wuerde sonst crashen
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SCAN_SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 15.0

# Bekannte DJI Bluetooth-SIG Company IDs (0x05A1 = SZ DJI Technology Co., Ltd.)
KNOWN_COMPANY_IDS = {
    0x05A1: "SZ DJI Technology Co., Ltd.",
    0x0BE7: "DJI (weitere Zuteilung)",
}

# Was auf einen Gimbal hindeutet
INTERESTING_NAME_HINTS = ("OM", "OSMO", "DJI", "RS", "RSC", "GIMBAL")


def looks_interesting(name: str | None, mfr: dict) -> bool:
    if any(cid in KNOWN_COMPANY_IDS for cid in mfr):
        return True
    if name:
        upper = name.upper()
        return any(upper.startswith(h) or h in upper for h in INTERESTING_NAME_HINTS)
    return False


def hexdump(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


async def main() -> None:
    # address -> gesammelte Infos ueber alle Advertisements hinweg
    seen: dict[str, dict] = {}

    def callback(device, adv):
        entry = seen.setdefault(
            device.address,
            {
                "name": None,
                "rssi_values": [],
                "mfr": {},
                "service_uuids": set(),
                "service_data": {},
                "tx_power": None,
                "count": 0,
                "first_seen": datetime.now(),
            },
        )
        entry["count"] += 1
        if adv.local_name:
            entry["name"] = adv.local_name
        elif device.name and not entry["name"]:
            entry["name"] = device.name
        if adv.rssi is not None:
            entry["rssi_values"].append(adv.rssi)
        for cid, payload in (adv.manufacturer_data or {}).items():
            entry["mfr"][cid] = bytes(payload)
        entry["service_uuids"].update(adv.service_uuids or [])
        for uuid, payload in (adv.service_data or {}).items():
            entry["service_data"][uuid] = bytes(payload)
        if adv.tx_power is not None:
            entry["tx_power"] = adv.tx_power

    print(f"Scanne {SCAN_SECONDS:.0f} s nach BLE-Geraeten (aktiver Scan)...\n")

    # scanning_mode="active" -> es werden auch Scan Responses (Namen) angefragt
    async with BleakScanner(detection_callback=callback, scanning_mode="active"):
        await asyncio.sleep(SCAN_SECONDS)

    if not seen:
        print("Keine BLE-Geraete gefunden. Bluetooth aktiv? Adapter vorhanden?")
        return

    # staerkstes Signal zuerst
    def best_rssi(item):
        vals = item[1]["rssi_values"]
        return max(vals) if vals else -999

    ordered = sorted(seen.items(), key=best_rssi, reverse=True)

    print(f"{len(ordered)} Geraet(e) gefunden:\n")
    print("=" * 78)

    candidates = []
    for address, info in ordered:
        vals = info["rssi_values"]
        rssi_txt = (
            f"max {max(vals)} dBm / min {min(vals)} dBm / "
            f"avg {sum(vals) / len(vals):.1f} dBm"
            if vals
            else "n/a"
        )
        flag = "  <== KANDIDAT" if looks_interesting(info["name"], info["mfr"]) else ""
        if flag:
            candidates.append((address, info))

        print(f"Adresse      : {address}{flag}")
        print(f"Name         : {info['name'] or '(kein Name im Advertisement)'}")
        print(f"RSSI         : {rssi_txt}   ({info['count']} Advertisements)")
        print(f"TX Power     : {info['tx_power'] if info['tx_power'] is not None else 'n/a'}")

        if info["mfr"]:
            print("Hersteller-Daten:")
            for cid, payload in sorted(info["mfr"].items()):
                vendor = KNOWN_COMPANY_IDS.get(cid, "")
                vendor = f"  [{vendor}]" if vendor else ""
                print(f"  CompanyID 0x{cid:04X}{vendor}")
                print(f"    {len(payload):3d} Byte: {hexdump(payload)}")
        else:
            print("Hersteller-Daten: (keine)")

        if info["service_uuids"]:
            print("Service-UUIDs (Advertisement):")
            for uuid in sorted(info["service_uuids"]):
                print(f"  {uuid}")
        else:
            print("Service-UUIDs (Advertisement): (keine)")

        if info["service_data"]:
            print("Service-Daten:")
            for uuid, payload in sorted(info["service_data"].items()):
                print(f"  {uuid}: {hexdump(payload)}")

        print("-" * 78)

    print()
    if candidates:
        print(f"{len(candidates)} moegliche(r) DJI/Gimbal-Kandidat(en):")
        for address, info in candidates:
            print(f"  {address}  {info['name'] or '(kein Name)'}")
        print("\nNaechster Schritt:  python connect.py <Adresse>")
    else:
        print("Kein offensichtlicher DJI/Gimbal-Kandidat gefunden.")
        print("Tipp: Gimbal einschalten und ggf. in den Pairing-Modus bringen,")
        print("      dann erneut scannen. Ist er noch mit dem Handy verbunden,")
        print("      sendet er evtl. keine verbindbaren Advertisements.")


if __name__ == "__main__":
    asyncio.run(main())
