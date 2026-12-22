"""
Gefuehrter Mitschnitt: fragt jede Eingabe einzeln ab und ordnet die
empfangenen Frames dem jeweiligen Zeitfenster zu.

Jeder Schritt wartet auf ENTER. Nur das Messfenster wird ausgewertet.

ROBUSTHEIT: Jeder Frame wird SOFORT nach guided_raw.tsv geschrieben.
Bricht die Verbindung ab oder stuerzt etwas ab, bleiben die Daten erhalten
und koennen nachtraeglich ausgewertet werden:

    python guided.py --analyze guided_raw.tsv

Es wird NUR abonniert und mitgelesen. Keine Kommandos an den Gimbal.

Aufruf:  python guided.py <adresse> [messsekunden]
         Standard: 10 s Messung je Schritt
"""

import asyncio
import sys
import time
from collections import Counter, defaultdict

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

FFF0 = "0000fff0-0000-1000-8000-00805f9b34fb"
FFF4 = "0000fff4-0000-1000-8000-00805f9b34fb"

RAWFILE = "guided_raw.tsv"
LOGFILE = "guided.log"
REST5 = b"\x00\x00\x00\x00\x01"

STEPS = [
    ("RUHE-1", "Nichts anfassen. Gimbal ruhig halten."),
    ("ZOOM-HOCH", "Zoomrad langsam nach OBEN schieben und dort HALTEN."),
    ("RUHE-2", "Loslassen. Nichts anfassen."),
    ("ZOOM-RUNTER", "Zoomrad langsam nach UNTEN schieben und dort HALTEN."),
    ("RUHE-3", "Loslassen. Nichts anfassen."),
    ("SHUTTER", "Ausloeser (Shutter) 3-4x kurz ANTIPPEN, mit Pausen dazwischen."),
    ("RUHE-4", "Loslassen. Nichts anfassen."),
    ("M-TASTE", "M-Taste 3-4x kurz ANTIPPEN. NICHT halten - haelt man sie, "
                "schaltet sich der Gimbal aus!"),
    ("RUHE-5", "Loslassen. Nichts anfassen."),
    ("TRIGGER", "Trigger auf der Rueckseite 3-4x kurz ANTIPPEN."),
    ("RUHE-6", "Loslassen. Nichts anfassen."),
    ("JOY-HOCH", "Joystick nach OBEN druecken und halten."),
    ("JOY-RUNTER", "Joystick nach UNTEN druecken und halten."),
    ("JOY-LINKS", "Joystick nach LINKS druecken und halten."),
    ("JOY-RECHTS", "Joystick nach RECHTS druecken und halten."),
    ("RUHE-7", "Loslassen. Nichts anfassen."),
]
STEP_LABELS = [label for label, _ in STEPS]


def hx(b) -> str:
    return " ".join(f"{x:02X}" for x in b)


def split_frames(buf: bytes):
    out, i = [], 0
    while i < len(buf):
        if buf[i] != 0x55 or len(buf) - i < 11:
            break
        length = int.from_bytes(buf[i + 1 : i + 3], "little") & 0x3FF
        if length < 11 or i + length > len(buf):
            break
        out.append(buf[i : i + length])
        i += length
    return out


# --------------------------------------------------------------------------
# Auswertung - arbeitet ausschliesslich auf der TSV-Datei
# --------------------------------------------------------------------------

def analyze(path: str, emit=print) -> None:
    buckets: dict[str, list] = defaultdict(list)
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 3:
                continue
            ts, label, hexstr = parts
            try:
                frame = bytes.fromhex(hexstr)
            except ValueError:
                continue
            buckets[label].append((float(ts), frame))

    emit("")
    emit("=" * 70)
    emit("AUSWERTUNG  (nur 0x04/0x57 - der Eingabe-Kanal)")
    emit("=" * 70)

    summary = []
    for label in STEP_LABELS:
        items = [(ts, f) for ts, f in buckets.get(label, [])
                 if f[9] == 0x04 and f[10] == 0x57]
        emit("")
        emit(f"--- {label}  ({len(items)} Frames 0x04/0x57) ---")
        if not items:
            emit("    KEINE Frames - Schritt nicht verwertbar")
            summary.append((label, 0, None, None, {}))
            continue

        axes_a, axes_b, flags = [], [], Counter()
        for _, f in items:
            p = f[11:-2]
            axes_a.append(int.from_bytes(p[0:2], "little", signed=True))
            axes_b.append(int.from_bytes(p[2:4], "little", signed=True))
            flags[p[4]] += 1

        a_rng = (min(axes_a), max(axes_a))
        b_rng = (min(axes_b), max(axes_b))
        emit(f"    Achse A: {a_rng[0]:6d} .. {a_rng[1]:6d}")
        emit(f"    Achse B: {b_rng[0]:6d} .. {b_rng[1]:6d}")
        emit("    Flag-Byte: " + ", ".join(
            f"0x{v:02X} ({n}x)" for v, n in sorted(flags.items())))

        nonrest = [(ts, f) for ts, f in items if f[11:-2][:5] != REST5]
        emit(f"    {len(nonrest)} von {len(items)} Frames weichen vom Ruhewert ab")
        for ts, f in nonrest[:3]:
            emit(f"      [{ts:7.3f}s] {hx(f[11:-2])}")
        summary.append((label, len(items), a_rng, b_rng, dict(flags)))

    # Kompakte Gegenueberstellung
    emit("")
    emit("=" * 70)
    emit("GEGENUEBERSTELLUNG")
    emit("=" * 70)
    emit(f"{'Schritt':<13}{'Frames':>7}{'Achse A':>18}{'Achse B':>18}  Flags")
    emit("-" * 70)
    for label, n, a_rng, b_rng, flags in summary:
        if n == 0:
            emit(f"{label:<13}{0:>7}{'-':>18}{'-':>18}  -")
            continue
        fl = ", ".join(f"0x{v:02X}" for v in sorted(flags))
        emit(f"{label:<13}{n:>7}"
             f"{f'{a_rng[0]} .. {a_rng[1]}':>18}"
             f"{f'{b_rng[0]} .. {b_rng[1]}':>18}  {fl}")

    # Andere Frame-Typen je Schritt
    emit("")
    emit("=" * 70)
    emit("ANDERE FRAME-TYPEN je Schritt (ohne 0x04/0x57)")
    emit("=" * 70)
    for label in STEP_LABELS:
        other = Counter(
            (f[9], f[10]) for _, f in buckets.get(label, [])
            if not (f[9] == 0x04 and f[10] == 0x57)
        )
        line = ", ".join(f"0x{cs:02X}/0x{cmd:02X}:{n}"
                         for (cs, cmd), n in sorted(other.items()))
        emit(f"  {label:<13} {line or '-'}")

    # Was lief ausserhalb der Messfenster?
    prep = sum(len(v) for k, v in buckets.items() if k.startswith("_"))
    emit("")
    emit(f"({prep} Frames fielen ausserhalb der Messfenster an und bleiben "
         f"unberuecksichtigt.)")


# --------------------------------------------------------------------------
# Mitschnitt
# --------------------------------------------------------------------------

async def capture(address: str, step_secs: float) -> None:
    from bleak import BleakClient, BleakScanner

    log = open(LOGFILE, "w", encoding="utf-8", newline="\n")
    raw = open(RAWFILE, "w", encoding="utf-8", newline="\n")

    def emit(line: str = "") -> None:
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    state = {"label": "_vorlauf", "frames": 0, "disconnected_at": None}
    t0 = time.time()

    def on_disconnect(_client) -> None:
        state["disconnected_at"] = time.time() - t0
        emit("")
        emit(f"!!! VERBINDUNG ABGERISSEN bei {state['disconnected_at']:.1f}s !!!")

    try:
        emit(f"Suche Geraet {address} ...")
        device = await BleakScanner.find_device_by_address(address, timeout=25.0)
        if device is None:
            emit("Geraet nicht gefunden. Gimbal aufklappen und erneut starten.")
            return
        emit(f"Gefunden: {device.address}  ({device.name or 'kein Name'})")

        def handler(_char, data: bytearray) -> None:
            ts = time.time() - t0
            for frame in split_frames(bytes(data)):
                # sofort auf Platte - ueberlebt Abbruch und Absturz
                raw.write(f"{ts:.3f}\t{state['label']}\t{frame.hex().upper()}\n")
                state["frames"] += 1
            raw.flush()

        async with BleakClient(
            device, services=[FFF0], timeout=30.0,
            disconnected_callback=on_disconnect,
        ) as client:
            emit(f"Verbunden. MTU = {client.mtu_size}")
            await client.start_notify(FFF4, handler)
            emit("Abonniert: FFF4")
            emit("")
            emit(f"{len(STEPS)} Schritte a {step_secs:.0f} s Messung.")
            emit("Jeder Schritt startet erst auf ENTER - du bestimmst das Tempo.")
            emit(f"Jeder Frame geht sofort nach {RAWFILE}.")
            emit("")
            emit("WICHTIG: Tasten (Shutter, M, Trigger) nur ANTIPPEN, nicht")
            emit("halten. Eine gehaltene M-Taste schaltet den Gimbal aus.")
            emit("Joystick und Zoomrad dagegen ruhig halten.")
            emit("=" * 70)

            for idx, (label, instruction) in enumerate(STEPS, 1):
                if state["disconnected_at"] is not None:
                    emit("")
                    emit(f"Abbruch bei Schritt {idx}/{len(STEPS)} - "
                         f"keine Verbindung mehr.")
                    break

                state["label"] = f"_prep_{label}"
                emit("")
                emit("=" * 70)
                emit(f">>> Schritt {idx}/{len(STEPS)}  [{label}]")
                emit(f"    {instruction}")
                emit("")

                await asyncio.to_thread(
                    input,
                    f"    Bereit? ENTER druecken, dann {step_secs:.0f} s messen > ",
                )
                log.write(f"    [ENTER bei {time.time() - t0:.1f}s]\n")

                before = state["frames"]
                state["label"] = label
                emit(f"    >>> MESSUNG LAEUFT ({step_secs:.0f} s) <<<")
                await asyncio.sleep(step_secs)
                got = state["frames"] - before
                emit(f"    --- Schritt beendet, {got} Frames ---")
                if got == 0:
                    emit("        ACHTUNG: nichts empfangen - Verbindung pruefen")

            # Teardown abgesichert: ein Fehler hier darf die Auswertung
            # nicht mehr verhindern
            try:
                await client.stop_notify(FFF4)
            except Exception as exc:  # noqa: BLE001
                emit(f"(stop_notify: {type(exc).__name__}: {exc} - unkritisch)")

    except Exception as exc:  # noqa: BLE001
        emit("")
        emit(f"Mitschnitt abgebrochen: {type(exc).__name__}: {exc}")
    finally:
        raw.close()
        emit("")
        emit(f"{state['frames']} Frames gesichert in {RAWFILE}")
        if state["disconnected_at"] is not None:
            emit(f"Verbindung riss bei {state['disconnected_at']:.1f}s ab.")
        try:
            analyze(RAWFILE, emit)
        except Exception as exc:  # noqa: BLE001
            emit(f"Auswertung fehlgeschlagen: {type(exc).__name__}: {exc}")
            emit(f"Daten sind sicher. Nachtraeglich auswerten mit:")
            emit(f"    python guided.py --analyze {RAWFILE}")
        emit("")
        emit("Es wurden keine Kommandos gesendet.")
        log.close()


def main() -> None:
    argv = sys.argv[1:]
    if argv and argv[0] == "--analyze":
        analyze(argv[1] if len(argv) > 1 else RAWFILE)
        return

    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print("Aufruf: python guided.py <BLE-Adresse> [messsekunden]")
        print("        python guided.py --analyze [guided_raw.tsv]")
        sys.exit(1)

    step_secs = float(args[1]) if len(args) > 1 else 10.0
    asyncio.run(capture(args[0], step_secs))


if __name__ == "__main__":
    main()
