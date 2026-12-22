"""
Schneidet Notifications des Gimbals auf FFF4 und FFF3 mit.

Es wird NUR abonniert (CCCD-Write, vom Profil vorgesehen) und mitgelesen.
Es gehen KEINE Kommandos an FFF5 oder FFF3 raus - das Geraet wird nicht
angesteuert und nichts an seinem Zustand veraendert.

Jeder Frame wird mit relativem Zeitstempel, Kanal und Hexdump protokolliert,
dazu eine DUML-Strukturdeutung (Magic 0x55, Laenge, Sender/Receiver, Seq,
cmd_set, cmd, Payload) nach dem Aufbau aus alkersan/om-research.

Aufruf:
    python listen.py AA:BB:CC:DD:EE:FF [sekunden]
"""

import asyncio
import sys
import time

from bleak import BleakClient, BleakScanner

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

FFF0 = "0000fff0-0000-1000-8000-00805f9b34fb"
FFF4 = "0000fff4-0000-1000-8000-00805f9b34fb"
FFF3 = "0000fff3-0000-1000-8000-00805f9b34fb"

LOGFILE = "capture.log"

# cmd_set/cmd-Kombinationen, die aus dem Referenzprojekt bekannt sind
KNOWN_CMDS = {
    (0x04, 0x0C): "Rotate (SPEED)",
    (0x04, 0x14): "Rotate (sonstige Modi)",
    (0x05, 0x06): "Akku-Status",
}


def hexdump(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


def decode_duml(data: bytes) -> list[str]:
    """Deutet einen Puffer als Folge von DUML-Frames. Rein beschreibend."""
    out = []
    i = 0
    while i < len(data):
        if data[i] != 0x55:
            # kein Magic -> Rest als undeutbar ausgeben
            out.append(f"    kein DUML-Magic ab Offset {i}: {hexdump(data[i:])}")
            break
        if len(data) - i < 11:
            out.append(f"    zu kurz fuer DUML-Header ab Offset {i}: {hexdump(data[i:])}")
            break

        raw_len = int.from_bytes(data[i + 1 : i + 3], "little")
        length = raw_len & 0x3FF
        hdr_crc = data[i + 3]
        sender = data[i + 4]
        receiver = data[i + 5]
        seq = int.from_bytes(data[i + 6 : i + 8], "little")
        byte8 = data[i + 8]
        cmd_set = data[i + 9]
        cmd = data[i + 10]

        if length < 11 or i + length > len(data):
            out.append(
                f"    Laengenfeld unplausibel (raw=0x{raw_len:04X} -> {length}), "
                f"Rest: {hexdump(data[i:])}"
            )
            break

        frame = data[i : i + length]
        payload = frame[11:-2]
        crc16 = int.from_bytes(frame[-2:], "little")
        upper = raw_len >> 10

        name = KNOWN_CMDS.get((cmd_set, cmd), "unbekannt")
        out.append(
            f"    DUML len={length} (raw 0x{raw_len:04X}, obere Bits {upper}) "
            f"hdrCRC=0x{hdr_crc:02X}"
        )
        out.append(
            f"         sender=0x{sender:02X} (idx {sender & 0x7}, typ {sender >> 3})  "
            f"receiver=0x{receiver:02X} (idx {receiver & 0x7}, typ {receiver >> 3})  "
            f"seq={seq}  byte8=0x{byte8:02X}"
        )
        out.append(
            f"         cmd_set=0x{cmd_set:02X} cmd=0x{cmd:02X}  [{name}]  "
            f"crc16=0x{crc16:04X}"
        )
        out.append(f"         payload ({len(payload)} B): {hexdump(payload) or '-'}")
        i += length
    return out


async def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print("Aufruf: python listen.py <BLE-Adresse> [sekunden]")
        sys.exit(1)

    address = args[0]
    duration = float(args[1]) if len(args) > 1 else 120.0

    log = open(LOGFILE, "w", encoding="utf-8", newline="\n")

    def emit(line: str = "") -> None:
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    emit(f"Suche Geraet {address} ...")
    device = await BleakScanner.find_device_by_address(address, timeout=25.0)
    if device is None:
        emit("Geraet nicht gefunden. Gimbal aufklappen und erneut starten.")
        log.close()
        sys.exit(2)

    emit(f"Gefunden: {device.address}  ({device.name or 'kein Name'})")

    t0 = time.time()
    counters = {"FFF4": 0, "FFF3": 0}

    async with BleakClient(device, services=[FFF0], timeout=30.0) as client:
        emit(f"Verbunden. MTU = {client.mtu_size}")

        def make_handler(tag: str):
            def handler(_char, data: bytearray) -> None:
                counters[tag] += 1
                payload = bytes(data)
                dt = time.time() - t0
                emit("")
                emit(
                    f"[{dt:7.3f}s] {tag}  #{counters[tag]:<4d} "
                    f"{len(payload):3d} Byte"
                )
                emit(f"    raw: {hexdump(payload)}")
                for line in decode_duml(payload):
                    emit(line)

            return handler

        subscribed = []
        for uuid, tag in ((FFF4, "FFF4"), (FFF3, "FFF3")):
            try:
                await client.start_notify(uuid, make_handler(tag))
                subscribed.append((uuid, tag))
                emit(f"Abonniert: {tag}")
            except Exception as exc:  # noqa: BLE001
                emit(f"Abo auf {tag} fehlgeschlagen: {type(exc).__name__}: {exc}")

        if not subscribed:
            emit("Kein Kanal abonnierbar - Abbruch.")
            log.close()
            sys.exit(3)

        emit("")
        emit("=" * 70)
        emit(f"  JETZT DEN GIMBAL BEDIENEN  ({duration:.0f} s)")
        emit("")
        emit("  Nacheinander und mit kurzen Pausen dazwischen:")
        emit("   1. Zoomrad langsam nach oben")
        emit("   2. Zoomrad langsam nach unten")
        emit("   3. Ausloeser (Shutter) einmal druecken")
        emit("   4. M-Taste einmal druecken")
        emit("   5. Joystick in alle vier Richtungen")
        emit("   6. Trigger auf der Rueckseite druecken und halten")
        emit("=" * 70)
        emit("")

        try:
            await asyncio.sleep(duration)
        finally:
            for uuid, tag in subscribed:
                try:
                    await client.stop_notify(uuid)
                except Exception:
                    pass

    emit("")
    emit("=" * 70)
    emit(f"Fertig. FFF4: {counters['FFF4']} Frames, FFF3: {counters['FFF3']} Frames.")
    emit(f"Protokoll: {LOGFILE}")
    emit("Es wurden keine Kommandos gesendet.")
    log.close()


if __name__ == "__main__":
    asyncio.run(main())
