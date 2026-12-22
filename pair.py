"""
Koppelt (bondet) den Gimbal und prueft danach, ob das HID-Profil 0x1812
sichtbar wird. Liest die Report Map aus und dekodiert sie.

Hintergrund: HOGP-Geraete blenden ihre HID-Characteristics ohne Bonding aus.
Shutter und Zoomrad melden sich nicht ueber DUML - Verdacht ist, dass sie
als HID-Reports kommen.

Es wird NICHTS an den Gimbal gesendet ausser dem Pairing selbst und Lesezugriffen
auf beschreibende Characteristics.

Aufruf:
    python pair.py AA:BB:CC:DD:EE:FF            # koppeln + pruefen
    python pair.py AA:BB:CC:DD:EE:FF --check    # nur pruefen, nicht koppeln
    python pair.py AA:BB:CC:DD:EE:FF --unpair   # Kopplung wieder aufheben
"""

import asyncio
import sys

from bleak import BleakClient, BleakScanner

import hidparse

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HID_SERVICE = "00001812-0000-1000-8000-00805f9b34fb"
HID_INFO = "00002a4a-0000-1000-8000-00805f9b34fb"
REPORT_MAP = "00002a4b-0000-1000-8000-00805f9b34fb"
REPORT = "00002a4d-0000-1000-8000-00805f9b34fb"
PROTO_MODE = "00002a4e-0000-1000-8000-00805f9b34fb"
BATTERY_LVL = "00002a19-0000-1000-8000-00805f9b34fb"
REPORT_REF = "00002908-0000-1000-8000-00805f9b34fb"

LOGFILE = "pair.log"

REPORT_TYPES = {1: "Input", 2: "Output", 3: "Feature"}


def hx(b) -> str:
    return " ".join(f"{x:02X}" for x in b)


async def enumerate_all(client, emit) -> bool:
    """Listet alle Services. Gibt True zurueck, wenn HID vorhanden ist."""
    services = list(client.services)
    emit(f"{len(services)} Service(s):")
    hid_found = False
    for svc in services:
        mark = ""
        if svc.uuid.lower() == HID_SERVICE:
            hid_found = True
            mark = "   <== HID over GATT"
        emit(f"  {svc.uuid}{mark}  ({len(svc.characteristics)} Characteristics)")
        for ch in svc.characteristics:
            emit(f"      {ch.uuid}  handle=0x{ch.handle:04X}  "
                 f"{', '.join(ch.properties)}")
            for d in ch.descriptors:
                emit(f"        DESC {d.uuid}  handle=0x{d.handle:04X}")
    return hid_found


async def dump_hid(client, emit) -> None:
    emit("")
    emit("=" * 70)
    emit("HID-PROFIL")
    emit("=" * 70)

    # HID Information
    try:
        info = await client.read_gatt_char(HID_INFO)
        emit(f"HID Information (0x2A4A): {hx(info)}")
        if len(info) >= 4:
            bcd = int.from_bytes(info[0:2], "little")
            emit(f"  HID-Version {bcd >> 8}.{bcd & 0xFF:02X}, "
                 f"Country {info[2]}, Flags 0x{info[3]:02X}")
    except Exception as exc:  # noqa: BLE001
        emit(f"HID Information nicht lesbar: {type(exc).__name__}: {exc}")

    # Protocol Mode
    try:
        pm = await client.read_gatt_char(PROTO_MODE)
        mode = {0: "Boot Protocol", 1: "Report Protocol"}.get(pm[0], pm[0])
        emit(f"Protocol Mode (0x2A4E): {mode}")
    except Exception:  # noqa: BLE001
        pass

    # Report-Characteristics mit Report Reference
    emit("")
    emit("Report-Characteristics:")
    svc = client.services.get_service(HID_SERVICE)
    if svc is None:
        emit("  (HID-Service nicht auffindbar)")
        return
    for ch in svc.characteristics:
        if ch.uuid.lower() != REPORT:
            continue
        ref_txt = ""
        for d in ch.descriptors:
            if d.uuid.lower() == REPORT_REF:
                try:
                    ref = await client.read_gatt_descriptor(d.handle)
                    if len(ref) >= 2:
                        ref_txt = (f"  Report ID {ref[0]}, "
                                   f"{REPORT_TYPES.get(ref[1], ref[1])}")
                except Exception:  # noqa: BLE001
                    pass
        emit(f"  handle=0x{ch.handle:04X}  {', '.join(ch.properties)}{ref_txt}")

    # Report Map
    emit("")
    try:
        rmap = await client.read_gatt_char(REPORT_MAP)
    except Exception as exc:  # noqa: BLE001
        emit(f"Report Map nicht lesbar: {type(exc).__name__}: {exc}")
        return

    emit(f"Report Map (0x2A4B), {len(rmap)} Byte roh:")
    for off in range(0, len(rmap), 16):
        emit(f"  {off:04X}  {hx(rmap[off:off + 16])}")
    emit("")
    emit("=" * 70)
    emit("REPORT MAP DEKODIERT")
    emit("=" * 70)
    try:
        hidparse.parse(bytes(rmap), emit)
    except Exception as exc:  # noqa: BLE001
        emit(f"Dekodierung fehlgeschlagen: {type(exc).__name__}: {exc}")

    # Batterie, falls vorhanden
    try:
        lvl = await client.read_gatt_char(BATTERY_LVL)
        emit("")
        emit(f"Battery Level (0x2A19): {lvl[0]} %")
    except Exception:  # noqa: BLE001
        pass


async def main() -> None:
    argv = sys.argv[1:]
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        sys.exit(1)

    address = args[0]
    do_unpair = "--unpair" in argv
    check_only = "--check" in argv

    log = open(LOGFILE, "w", encoding="utf-8", newline="\n")

    def emit(line: str = "") -> None:
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    try:
        emit(f"Suche Geraet {address} ...")
        device = await BleakScanner.find_device_by_address(address, timeout=25.0)
        if device is None:
            emit("Geraet nicht gefunden. Gimbal aufklappen und erneut starten.")
            return
        emit(f"Gefunden: {device.address}  ({device.name or 'kein Name'})")

        if do_unpair:
            async with BleakClient(device, timeout=30.0) as client:
                emit("Hebe Kopplung auf ...")
                try:
                    await client.unpair()
                    emit("Kopplung aufgehoben.")
                except Exception as exc:  # noqa: BLE001
                    emit(f"unpair fehlgeschlagen: {type(exc).__name__}: {exc}")
                    emit("Alternativ: Windows-Einstellungen > Bluetooth > "
                         "Geraet entfernen.")
            return

        # --- Schritt 1: Zustand vorher ---
        emit("")
        emit("=" * 70)
        emit("VORHER")
        emit("=" * 70)
        async with BleakClient(device, timeout=30.0) as client:
            emit(f"Verbunden. MTU = {client.mtu_size}")
            had_hid = await enumerate_all(client, emit)
            emit("")
            emit(f"HID-Service vorhanden: {'JA' if had_hid else 'NEIN'}")

            if check_only:
                if had_hid:
                    await dump_hid(client, emit)
                return

            # --- Schritt 2: koppeln ---
            emit("")
            emit("=" * 70)
            emit("PAIRING")
            emit("=" * 70)
            emit("Koppele ... (Windows zeigt eventuell eine Rueckfrage)")
            try:
                await client.pair()
                emit("Pairing erfolgreich.")
            except Exception as exc:  # noqa: BLE001
                emit(f"Pairing fehlgeschlagen: {type(exc).__name__}: {exc}")
                emit("")
                emit("Alternative von Hand:")
                emit("  Windows-Einstellungen > Bluetooth und Geraete >")
                emit("  Geraet hinzufuegen > Bluetooth > OM6-XXXXXX")
                return

        # --- Schritt 3: neu verbinden, damit Windows die GATT-Tabelle neu liest
        emit("")
        emit("Trenne und verbinde neu, damit die GATT-Tabelle neu gelesen wird ...")
        await asyncio.sleep(3.0)

        device2 = await BleakScanner.find_device_by_address(address, timeout=25.0)
        target = device2 or device

        emit("")
        emit("=" * 70)
        emit("NACHHER")
        emit("=" * 70)
        async with BleakClient(target, timeout=30.0) as client:
            emit(f"Verbunden. MTU = {client.mtu_size}")
            has_hid = await enumerate_all(client, emit)
            emit("")
            emit(f"HID-Service vorhanden: {'JA' if has_hid else 'NEIN'}")
            if has_hid:
                await dump_hid(client, emit)
            else:
                emit("")
                emit("HID ist auch nach dem Pairing nicht sichtbar.")
                emit("Moegliche Gruende:")
                emit("  - Windows haelt das HID-Profil exklusiv und reicht es")
                emit("    nicht an bleak durch")
                emit("  - der Gimbal gibt HID erst frei, wenn er als Kamera-")
                emit("    Fernbedienung aktiv ist")

    except Exception as exc:  # noqa: BLE001
        emit("")
        emit(f"Abgebrochen: {type(exc).__name__}: {exc}")
    finally:
        emit("")
        emit(f"Protokoll: {LOGFILE}")
        emit("Kopplung rueckgaengig: python pair.py <adresse> --unpair")
        emit("oder Windows-Einstellungen > Bluetooth > Geraet entfernen.")
        log.close()


if __name__ == "__main__":
    asyncio.run(main())
