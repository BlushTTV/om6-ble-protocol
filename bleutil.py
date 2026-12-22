"""
Einen OM 6 finden - per Suche, ohne feste Adresse.

Zwei Probleme sind dabei zu loesen.

1. Ein **gekoppeltes und verbundenes** BLE-Geraet sendet keine Advertisements
   mehr. Windows verbindet sich nach dem Pairing von selbst, sobald der Gimbal
   eingeschaltet wird - ein Scan findet ihn dann nie, obwohl er praesent und
   ansprechbar ist. `BleakClient("F3:30:...")` mit einer Adress-Zeichenkette
   hilft nicht, weil bleak intern ebenfalls scannt.

   Loesung: Ein `BLEDevice` selbst bauen. Der WinRT-Backend braucht daraus nur
   die Adresse (`_address_to_int`) und verbindet ohne Scan. Dafuer muss die
   Adresse aber bekannt sein - deshalb merkt sich dieses Modul jedes einmal
   gefundene Geraet in `known_devices.json`.

2. Ohne feste Adresse muss der Gimbal am Advertisement erkannt werden. Drei
   Merkmale stehen zur Verfuegung, siehe `_score`.

Aufruf zum Nachsehen, was in Reichweite ist:

    python bleutil.py
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

from bleak import BleakScanner
from bleak.backends.device import BLEDevice

# Merkmale im Advertisement. Alle drei am eigenen OM6-XXXXXX beobachtet.
OM6_SERVICE = "0000fff0-0000-1000-8000-00805f9b34fb"   # DUML-Transport
HID_SERVICE = "00001812-0000-1000-8000-00805f9b34fb"   # HID over GATT
COMPANY_ID = 0x08AA           # NICHT DJIs bekannte 0x05A1
NAME_PREFIX = "OM6"

CACHE = Path(__file__).with_name("known_devices.json")


# ------------------------------------------------------------- Erkennung

def _score(device: BLEDevice, adv) -> tuple[int, list[str]]:
    """Bewertet ein Advertisement. Ab 3 Punkten gilt es als OM 6.

    Bewusst mehrere Merkmale statt nur des Namens: Der OM 6 sendet zusaetzlich
    ein iBeacon-aehnliches Advertisement ohne Namen, und fremde Geraete koennen
    aehnlich heissen.
    """
    pts, why = 0, []
    uuids = {u.lower() for u in (adv.service_uuids or [])}
    name = device.name or adv.local_name or ""

    if name.upper().startswith(NAME_PREFIX):
        pts += 3
        why.append(f"Name '{name}'")
    if OM6_SERVICE in uuids:
        pts += 3
        why.append("Service 0xFFF0")
    if HID_SERVICE in uuids:
        pts += 1
        why.append("Service 0x1812")

    md = adv.manufacturer_data or {}
    if COMPANY_ID in md:
        pts += 2
        why.append(f"Company ID 0x{COMPANY_ID:04X}")
        blob = md[COMPANY_ID]
        # Byte 3..8 sind die BLE-Adresse in derselben Reihenfolge.
        try:
            mac = ":".join(f"{b:02X}" for b in blob[3:9])
            if len(blob) >= 9 and mac == device.address.upper():
                pts += 2
                why.append("Adresse in den Herstellerdaten")
        except Exception:
            pass

    return pts, why


async def discover(timeout: float = 12.0, note=None
                   ) -> list[tuple[BLEDevice, int, list[str]]]:
    """Sucht OM-6-Geraete. Liefert (Geraet, Punkte, Gruende), beste zuerst."""
    def say(msg: str) -> None:
        if note:
            note(msg)

    seen: dict[str, tuple[BLEDevice, int, list[str]]] = {}

    def cb(device: BLEDevice, adv) -> None:
        pts, why = _score(device, adv)
        if pts < 3:
            return
        old = seen.get(device.address)
        # Bestes Advertisement je Geraet behalten - der Name fehlt nicht
        # in jedem Paket.
        if old is None or pts > old[1]:
            seen[device.address] = (device, pts, why)
            if old is None:
                say(f"gefunden: {device.name or device.address} "
                    f"({', '.join(why)})")

    say(f"Suche OM 6 in Reichweite (bis zu {timeout:.0f} s) ...")
    scanner = BleakScanner(detection_callback=cb, scanning_mode="active")
    await scanner.start()
    try:
        end = time.time() + timeout
        while time.time() < end:
            await asyncio.sleep(0.3)
            if seen and time.time() > end - timeout + 4.0:
                break        # frueh raus, sobald etwas da ist
    finally:
        await scanner.stop()

    return sorted(seen.values(), key=lambda t: -t[1])


# ------------------------------------------- Von Windows gekoppelte Geraete

def paired() -> list[dict]:
    r"""Gekoppelte BLE-Geraete, die nach einem OM 6 aussehen.

    Wichtig, weil ein gekoppeltes und verbundenes Geraet keine Advertisements
    mehr sendet: Der Scan findet es nie, Windows kennt es aber samt Adresse.
    Die Instanz-ID sieht so aus:

        BTHLE\DEV_AABBCCDDEEFF\A&00000000&0&AABBCCDDEEFF

    Nur Windows; auf anderen Systemen kommt eine leere Liste zurueck.
    """
    if sys.platform != "win32":
        return []
    try:
        import ctypes as ct
        from ctypes import wintypes
    except Exception:
        return []

    DIGCF_PRESENT, DIGCF_ALLCLASSES = 0x02, 0x04
    SPDRP_FRIENDLYNAME = 0x0C

    class GUID(ct.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ct.c_ubyte * 8)]

    class SP_DEVINFO_DATA(ct.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("ClassGuid", GUID),
                    ("DevInst", wintypes.DWORD),
                    ("Reserved", ct.POINTER(ct.c_ulong))]

    try:
        si = ct.WinDLL("setupapi", use_last_error=True)
    except Exception:
        return []

    # Vollstaendige Signaturen sind Pflicht: ohne restype kuerzt ctypes den
    # 64-Bit-Handle und der naechste Aufruf scheitert.
    si.SetupDiGetClassDevsW.restype = wintypes.HANDLE
    si.SetupDiGetClassDevsW.argtypes = [ct.POINTER(GUID), wintypes.LPCWSTR,
                                        wintypes.HWND, wintypes.DWORD]
    si.SetupDiEnumDeviceInfo.restype = wintypes.BOOL
    si.SetupDiEnumDeviceInfo.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                         ct.POINTER(SP_DEVINFO_DATA)]
    si.SetupDiGetDeviceInstanceIdW.restype = wintypes.BOOL
    si.SetupDiGetDeviceInstanceIdW.argtypes = [
        wintypes.HANDLE, ct.POINTER(SP_DEVINFO_DATA), wintypes.LPWSTR,
        wintypes.DWORD, ct.POINTER(wintypes.DWORD)]
    si.SetupDiGetDeviceRegistryPropertyW.restype = wintypes.BOOL
    si.SetupDiGetDeviceRegistryPropertyW.argtypes = [
        wintypes.HANDLE, ct.POINTER(SP_DEVINFO_DATA), wintypes.DWORD,
        ct.POINTER(wintypes.DWORD), ct.c_void_p, wintypes.DWORD,
        ct.POINTER(wintypes.DWORD)]
    si.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL
    si.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]

    out: list[dict] = []
    h = si.SetupDiGetClassDevsW(None, "BTHLE", None,
                                DIGCF_PRESENT | DIGCF_ALLCLASSES)
    if h == wintypes.HANDLE(-1).value:
        return []
    try:
        info = SP_DEVINFO_DATA()
        info.cbSize = ct.sizeof(SP_DEVINFO_DATA)
        i = 0
        while si.SetupDiEnumDeviceInfo(h, i, ct.byref(info)):
            i += 1
            buf = ct.create_unicode_buffer(512)
            need = wintypes.DWORD()
            if not si.SetupDiGetDeviceInstanceIdW(h, ct.byref(info), buf,
                                                  512, ct.byref(need)):
                continue
            inst = buf.value
            if "\\DEV_" not in inst.upper():
                continue
            raw = inst.upper().split("\\DEV_", 1)[1].split("\\", 1)[0]
            if len(raw) != 12:
                continue
            mac = ":".join(raw[j:j + 2] for j in range(0, 12, 2))

            name = ""
            nbuf = ct.create_unicode_buffer(256)
            if si.SetupDiGetDeviceRegistryPropertyW(
                    h, ct.byref(info), SPDRP_FRIENDLYNAME, None,
                    ct.cast(nbuf, ct.c_void_p), 512, ct.byref(need)):
                name = nbuf.value

            if name.upper().startswith(NAME_PREFIX):
                out.append({"address": mac, "name": name,
                            "source": "Windows-Kopplung"})
    finally:
        si.SetupDiDestroyDeviceInfoList(wintypes.HANDLE(h))
    return out


# --------------------------------------------------------------- Merken

def known() -> list[dict]:
    """Frueher gefundene Geraete, zuletzt gesehenes zuerst."""
    try:
        data = json.loads(CACHE.read_text(encoding="utf-8"))
        return sorted(data, key=lambda d: -d.get("seen", 0))
    except Exception:
        return []


def remember(address: str, name: str | None) -> None:
    """Haelt ein gefundenes Geraet fest, damit es auch ohne Advertisement
    wieder erreichbar ist."""
    entries = [d for d in known() if d.get("address") != address]
    entries.append({"address": address, "name": name or "",
                    "seen": int(time.time())})
    try:
        CACHE.write_text(json.dumps(entries, indent=2, ensure_ascii=False),
                         encoding="utf-8")
    except Exception:
        pass


# ------------------------------------------------------------- Aufloesen

async def resolve(address: str | None = None, scan_timeout: float = 10.0,
                  note=None) -> tuple[BLEDevice | None, str]:
    """Liefert (BLEDevice, Hinweistext) - oder (None, Grund).

    Ohne `address` wird gesucht. Wird nichts gefunden, werden frueher
    gefundene Adressen direkt probiert (gekoppelte Geraete advertisen nicht,
    waehrend sie verbunden sind).
    """
    def say(msg: str) -> None:
        if note:
            note(msg)

    if address:
        say(f"Suche {address} (bis zu {scan_timeout:.0f} s) ...")
        dev = await BleakScanner.find_device_by_address(
            address, timeout=scan_timeout)
        if dev is not None:
            remember(dev.address, dev.name)
            return dev, f"per Scan gefunden: {dev.name or dev.address}"
        say("Kein Advertisement - versuche Direktverbindung "
            "(gekoppelte Geraete advertisen nicht, waehrend sie verbunden "
            "sind)")
        return BLEDevice(address, None, None), "direkt ueber die Adresse"

    found = await discover(scan_timeout, note)
    if found:
        dev, pts, why = found[0]
        remember(dev.address, dev.name)
        extra = ""
        if len(found) > 1:
            extra = f"  ({len(found)} Geraete gefunden, bestes genommen)"
        return dev, (f"{dev.name or dev.address} - erkannt an "
                     f"{', '.join(why)}{extra}")

    # Nichts advertised. Ein gekoppeltes Geraet verhaelt sich genau so -
    # Windows kennt es aber trotzdem, und der eigene Cache vielleicht auch.
    fallbacks = paired() + [
        {"address": d["address"], "name": d.get("name", ""),
         "source": "zuletzt selbst gefunden"}
        for d in known()
    ]
    seen_addr: set[str] = set()
    for entry in fallbacks:
        if entry["address"] in seen_addr:
            continue
        seen_addr.add(entry["address"])
        say("Kein Advertisement - versuche Direktverbindung "
            "(gekoppelte Geraete advertisen nicht, waehrend sie verbunden "
            "sind)")
        label = entry["address"] + (f" ({entry['name']})"
                                    if entry.get("name") else "")
        return (BLEDevice(entry["address"], entry.get("name") or None, None),
                f"direkt ueber {label}, bekannt aus: {entry['source']}")

    return None, ("Kein OM 6 gefunden, keine Kopplung und keine bekannte "
                  "Adresse. Gimbal aufklappen und einschalten, oder die "
                  "Adresse angeben.")


# ----------------------------------------------------------------- Demo

async def _main() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    print("Von Windows gekoppelte OM-6-Geraete:")
    for d in paired() or []:
        print(f"   {d['address']}  {d['name']}")
    if not paired():
        print("   (keine)")

    print()
    print("Bekannte Geraete aus known_devices.json:")
    for d in known() or []:
        age = (time.time() - d.get("seen", 0)) / 3600.0
        print(f"   {d['address']}  {d.get('name', ''):<14} "
              f"zuletzt vor {age:.1f} h")
    if not known():
        print("   (noch keines)")

    print()
    found = await discover(12.0, lambda m: print("  *", m))
    print()
    if not found:
        print("Kein OM 6 advertised gerade.")
        dev, how = await resolve(None, 1.0)
        print("resolve() liefert trotzdem:", how if dev is None else how)
        return
    print(f"{len(found)} Geraet(e):")
    for dev, pts, why in found:
        print(f"   {dev.address}  {dev.name or '(ohne Namen)':<14} "
              f"{pts} Punkte  -  {', '.join(why)}")


if __name__ == "__main__":
    asyncio.run(_main())
