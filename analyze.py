"""
Wertet capture.log aus: trennt periodische Telemetrie von Event-Frames
und zeigt pro cmd_set/cmd, welche Payload-Bytes sich veraendern.

Aufruf:  python analyze.py [capture.log]
"""

import re
import statistics
import sys
from collections import defaultdict

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PATH = sys.argv[1] if len(sys.argv) > 1 else "capture.log"

HDR = re.compile(r"^\[\s*([\d.]+)s\]\s+(FFF\d)\s+#(\d+)")
RAW = re.compile(r"^\s+raw:\s+([0-9A-F ]+)$")


def parse_frames(buf: bytes):
    """Zerlegt einen Notification-Puffer in einzelne DUML-Frames."""
    out = []
    i = 0
    while i < len(buf):
        if buf[i] != 0x55 or len(buf) - i < 11:
            break
        length = int.from_bytes(buf[i + 1 : i + 3], "little") & 0x3FF
        if length < 11 or i + length > len(buf):
            break
        out.append(buf[i : i + length])
        i += length
    return out


def load(path):
    records = []
    ts = chan = None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            m = HDR.match(line)
            if m:
                ts, chan = float(m.group(1)), m.group(2)
                continue
            m = RAW.match(line.rstrip("\n"))
            if m and ts is not None:
                buf = bytes.fromhex(m.group(1).replace(" ", ""))
                for frame in parse_frames(buf):
                    records.append((ts, chan, frame))
                ts = chan = None
    return records


def hx(b) -> str:
    return " ".join(f"{x:02X}" for x in b)


def main() -> None:
    records = load(PATH)
    if not records:
        print(f"Keine Frames in {PATH} gefunden.")
        return

    span = records[-1][0] - records[0][0]
    print(f"{len(records)} DUML-Frames ueber {span:.1f} s\n")

    groups = defaultdict(list)
    for ts, chan, frame in records:
        groups[(frame[9], frame[10])].append((ts, chan, frame))

    # Periodizitaet bewerten: gleichmaessige Abstaende = Telemetrie
    rows = []
    for key, items in groups.items():
        times = [t for t, _, _ in items]
        gaps = [b - a for a, b in zip(times, times[1:])]
        if len(gaps) >= 3:
            med = statistics.median(gaps)
            jitter = statistics.pstdev(gaps)
            rel = jitter / med if med > 0 else 99.0
        else:
            med, jitter, rel = (gaps[0] if gaps else 0.0), 0.0, 99.0
        rows.append((key, items, med, rel))

    rows.sort(key=lambda r: len(r[1]), reverse=True)

    print("=" * 78)
    print("UEBERSICHT")
    print("=" * 78)
    print(f"{'cmd_set/cmd':<14}{'Anz':>6}{'Hz':>8}{'Jitter':>9}  Einstufung")
    print("-" * 78)
    for (cs, cmd), items, med, rel in rows:
        hz = 1.0 / med if med > 0 else 0.0
        if rel < 0.25 and len(items) > 20:
            kind = "periodisch (Telemetrie)"
        elif rel > 0.8:
            kind = "BURSTY -> Event-Kandidat"
        else:
            kind = "gemischt -> pruefen"
        print(
            f"0x{cs:02X}/0x{cmd:02X}    {len(items):>6}{hz:>8.1f}{rel:>8.2f}   {kind}"
        )

    print()
    print("=" * 78)
    print("PAYLOAD-ANALYSE  (welche Bytes aendern sich?)")
    print("=" * 78)

    for (cs, cmd), items, med, rel in rows:
        payloads = [f[11:-2] for _, _, f in items]
        lengths = {len(p) for p in payloads}
        uniq = {bytes(p) for p in payloads}

        print(f"\n--- cmd_set=0x{cs:02X} cmd=0x{cmd:02X}  ({len(items)} Frames) ---")
        print(f"    Payload-Laenge: {sorted(lengths)}   verschiedene Werte: {len(uniq)}")

        if len(lengths) == 1:
            n = lengths.pop()
            varying = []
            for pos in range(n):
                vals = {p[pos] for p in payloads}
                if len(vals) > 1:
                    varying.append((pos, vals))
            if not varying:
                print(f"    KONSTANT: {hx(payloads[0])}")
            else:
                print(f"    konstant auf Positionen: "
                      f"{[i for i in range(n) if i not in [v[0] for v in varying]]}")
                for pos, vals in varying:
                    sample = sorted(vals)
                    shown = hx(sample[:12]) + (" ..." if len(sample) > 12 else "")
                    print(f"    Byte {pos:2d}: {len(vals):3d} Werte  [{shown}]")

        # Bei wenigen Frames: alle zeigen
        if len(items) <= 12:
            print("    alle Frames:")
            for ts, chan, f in items:
                print(f"      [{ts:7.3f}s] seq={int.from_bytes(f[6:8],'little'):5d}"
                      f"  payload: {hx(f[11:-2])}")
        elif len(uniq) <= 8:
            print("    alle verschiedenen Payloads mit erstem Auftreten:")
            seen = {}
            for ts, chan, f in items:
                p = bytes(f[11:-2])
                if p not in seen:
                    seen[p] = ts
            for p, ts in sorted(seen.items(), key=lambda kv: kv[1]):
                cnt = sum(1 for _, _, f in items if bytes(f[11:-2]) == p)
                print(f"      [{ts:7.3f}s] {cnt:4d}x  {hx(p)}")

    # Zeitliche Luecken: wann war Aktivitaet?
    print()
    print("=" * 78)
    print("AKTIVITAETSFENSTER der Event-Kandidaten")
    print("=" * 78)
    for (cs, cmd), items, med, rel in rows:
        if len(items) > 200:
            continue
        times = [t for t, _, _ in items]
        print(f"\n0x{cs:02X}/0x{cmd:02X}: {len(items)} Frames bei "
              f"{', '.join(f'{t:.2f}s' for t in times[:40])}"
              + (" ..." if len(times) > 40 else ""))


if __name__ == "__main__":
    main()
