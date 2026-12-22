"""
Zeitachse aller Abweichungen vom Ruhezustand.

Fuer jeden Frame-Typ wird der haeufigste Payload als "Ruhewert" genommen.
Jeder abweichende Frame wird mit Zeitstempel ausgegeben - das zeigt, wann
am Geraet etwas passiert ist.

Zusaetzlich: Detailauswertung von 0x04/0x57 (22 Hz, 8 Byte) als zwei
int16-LE-Achsen plus Flag-Byte.

Aufruf:  python timeline.py [capture.log]
"""

import sys
from collections import Counter, defaultdict

from analyze import load, hx

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PATH = sys.argv[1] if len(sys.argv) > 1 else "capture.log"


def main() -> None:
    records = load(PATH)
    groups = defaultdict(list)
    for ts, chan, frame in records:
        groups[(frame[9], frame[10])].append((ts, frame))

    print("=" * 78)
    print("ABWEICHUNGEN VOM RUHEZUSTAND (Zeitachse)")
    print("=" * 78)

    events = []
    for key, items in sorted(groups.items()):
        payloads = [bytes(f[11:-2]) for _, f in items]
        rest = Counter(payloads).most_common(1)[0][0]
        odd = [(ts, p) for (ts, _), p in zip(items, payloads) if p != rest]
        cs, cmd = key
        print(f"\n--- 0x{cs:02X}/0x{cmd:02X} ---  Ruhewert: {hx(rest) or '-'}")
        if not odd:
            print("    keine Abweichung")
            continue
        print(f"    {len(odd)} abweichende Frames von {len(items)}:")
        for ts, p in odd[:60]:
            print(f"      [{ts:7.3f}s]  {hx(p)}")
            events.append((ts, f"0x{cs:02X}/0x{cmd:02X}"))
        if len(odd) > 60:
            print(f"      ... und {len(odd) - 60} weitere")

    print()
    print("=" * 78)
    print("0x04/0x57 IM DETAIL  (2x int16 LE + Flag-Byte)")
    print("=" * 78)
    items = groups.get((0x04, 0x57), [])
    if items:
        active = []
        for ts, f in items:
            p = f[11:-2]
            a = int.from_bytes(p[0:2], "little", signed=True)
            b = int.from_bytes(p[2:4], "little", signed=True)
            flag = p[4]
            if a or b or flag != 0x01:
                active.append((ts, a, b, flag, hx(p)))
        print(f"{len(active)} von {len(items)} Frames weichen vom Ruhezustand "
              f"(0, 0, flag=0x01) ab\n")
        # in Bloecke gruppieren (Luecke > 0.5 s = neuer Block)
        blocks = []
        for row in active:
            if blocks and row[0] - blocks[-1][-1][0] <= 0.5:
                blocks[-1].append(row)
            else:
                blocks.append([row])
        print(f"{len(blocks)} zusammenhaengende Aktivitaetsbloecke:\n")
        for i, blk in enumerate(blocks, 1):
            t_start, t_end = blk[0][0], blk[-1][0]
            axis_a = [r[1] for r in blk]
            axis_b = [r[2] for r in blk]
            flags = sorted({r[3] for r in blk})
            print(
                f"  Block {i:2d}: {t_start:7.3f}s - {t_end:7.3f}s "
                f"({t_end - t_start:5.2f}s, {len(blk):4d} Frames)"
            )
            print(
                f"            Achse A: {min(axis_a):6d} .. {max(axis_a):6d}   "
                f"Achse B: {min(axis_b):6d} .. {max(axis_b):6d}   "
                f"Flags: {[f'0x{f:02X}' for f in flags]}"
            )
            for r in blk[:4]:
                print(f"              [{r[0]:7.3f}s] A={r[1]:6d} B={r[2]:6d} "
                      f"flag=0x{r[3]:02X}  {r[4]}")
            if len(blk) > 4:
                print(f"              ... ({len(blk) - 4} weitere)")

    print()
    print("=" * 78)
    print("GESAMTE EREIGNIS-ZEITACHSE (alle Typen zusammen)")
    print("=" * 78)
    for ts, what in sorted(events):
        print(f"  [{ts:7.3f}s]  {what}")


if __name__ == "__main__":
    main()
