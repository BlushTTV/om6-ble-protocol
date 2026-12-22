"""
Erster Sendeversuch: bewegt sich der Gimbal auf 0x04/0x0C?

Ablauf: Ruhephase, dann 1 s nach rechts schwenken, settlen, 1 s nach links
(zurueck), settlen. Danach steht, welche Frames sich waehrend der Befehle
anders verhalten haben als in Ruhe.

SENDET an FFF5. Gimbal festhalten oder sicher hinstellen.
"""
from __future__ import annotations

import asyncio
import collections
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import bleutil
import control
import om6

DPS = 30.0
HZ = 25


def split(buf: bytes) -> list[bytes]:
    out, i = [], 0
    while i < len(buf):
        if buf[i] != 0x55:
            i += 1
            continue
        if i + 3 > len(buf):
            break
        ln = int.from_bytes(buf[i + 1:i + 3], "little") & 0x3FF
        if ln < 13 or i + ln > len(buf):
            break
        out.append(buf[i:i + ln])
        i += ln
    return out


async def main() -> None:
    from bleak import BleakClient

    addr = sys.argv[1] if len(sys.argv) > 1 else None
    dev, how = await bleutil.resolve(addr, 10.0, lambda m: print("  *", m))
    if dev is None:
        print("  !", how)
        return
    print("  *", how)

    rows: list[tuple[float, str, bytes]] = []
    phase = {"p": "RUHE"}
    t0 = time.time()

    async with BleakClient(dev, services=[om6.FFF0], timeout=30.0) as c:
        print(f"  * verbunden, MTU {c.mtu_size}\n")

        def cb(_h, d):
            ts = time.time() - t0
            for fr in split(bytes(d)):
                rows.append((ts, phase["p"], fr))

        await c.start_notify(om6.FFF4, cb)

        async def drive(label: str, yaw: float, secs: float) -> int:
            phase["p"] = label
            n = 0
            seq = 1
            end = time.time() + secs
            while time.time() < end:
                seq += 1
                frame = control.speed(yaw, 0.0, seconds=0.2, seq=seq)
                await c.write_gatt_char(om6.FFF5, frame, response=False)
                n += 1
                await asyncio.sleep(1.0 / HZ)
            phase["p"] = "SETTLE-" + label
            await c.write_gatt_char(
                om6.FFF5, control.speed(0.0, 0.0, seconds=0.2, seq=seq + 1),
                response=False)
            return n

        print("  Ruhephase 3 s ...")
        await asyncio.sleep(3.0)

        print(f"  >>> SENDE {DPS:+.0f} Grad/s yaw, 1 s ...")
        n1 = await drive("RECHTS", DPS, 1.0)
        print(f"      {n1} Kommandos gesendet")
        await asyncio.sleep(2.0)

        print(f"  >>> SENDE {-DPS:+.0f} Grad/s yaw, 1 s (zurueck) ...")
        n2 = await drive("LINKS", -DPS, 1.0)
        print(f"      {n2} Kommandos gesendet")
        await asyncio.sleep(2.0)

        phase["p"] = "ENDE"
        await asyncio.sleep(1.0)
        try:
            await c.stop_notify(om6.FFF4)
        except Exception:
            pass

    with open("sendtest_raw.tsv", "w", encoding="utf-8", newline="\n") as f:
        f.write("ts\tphase\thex\n")
        for ts, ph, fr in rows:
            f.write(f"{ts:.3f}\t{ph}\t{fr.hex().upper()}\n")
    print("\n  Rohdaten: sendtest_raw.tsv")

    # ---- Auswertung
    print("\n" + "=" * 70)
    print("AUSWERTUNG")
    print("=" * 70)
    per = collections.defaultdict(lambda: collections.defaultdict(set))
    cnt = collections.Counter()
    for ts, ph, fr in rows:
        key = (fr[9], fr[10])
        cnt[(ph, key)] += 1
        for i, v in enumerate(fr[11:-2]):
            per[key][i].add((ph, v))

    print(f"\n{len(rows)} Frames empfangen\n")
    print("Bytes, die sich WAEHREND der Befehle anders verhalten als in Ruhe:")
    found = False
    for key in sorted(per):
        for i, vals in sorted(per[key].items()):
            ruhe = {v for ph, v in vals if ph == "RUHE"}
            cmdv = {v for ph, v in vals if ph in ("RECHTS", "LINKS")}
            neu = cmdv - ruhe
            if neu and len(ruhe) <= 2:
                found = True
                print(f"  0x{key[0]:02X}/0x{key[1]:02X} Byte {i}: "
                      f"Ruhe {sorted(f'0x{v:02X}' for v in ruhe)} -> "
                      f"waehrend Befehl zusaetzlich "
                      f"{sorted(f'0x{v:02X}' for v in neu)[:6]}")
    if not found:
        print("  KEINE - der Gimbal hat auf die Befehle nicht reagiert")

    print("\nRichtungsprobe: int16-Felder, die bei RECHTS und LINKS "
          "GEGENLAEUFIG wandern")
    import struct
    seq05 = [(ts, ph, fr[11:-2]) for ts, ph, fr in rows
             if (fr[9], fr[10]) == (0x04, 0x05)]
    if seq05:
        n = len(seq05[0][2])
        for i in range(n - 1):
            def span(label):
                vs = [struct.unpack_from("<h", pl, i)[0]
                      for _t, ph, pl in seq05 if ph == label
                      and len(pl) >= i + 2]
                return (vs[-1] - vs[0]) if len(vs) >= 2 else None
            r, l = span("RECHTS"), span("LINKS")
            if r is None or l is None:
                continue
            if abs(r) > 150 and abs(l) > 150 and (r > 0) != (l > 0):
                print(f"  Byte {i}-{i+1}:  RECHTS {r:+6d}   LINKS {l:+6d}"
                      f"   <- gegenlaeufig")

    print("\nFrames je Phase:")
    phases = ["RUHE", "RECHTS", "SETTLE-RECHTS", "LINKS", "SETTLE-LINKS",
              "ENDE"]
    for ph in phases:
        tot = sum(v for (p, _k), v in cnt.items() if p == ph)
        if tot:
            print(f"  {ph:15s} {tot:5d}")


if __name__ == "__main__":
    asyncio.run(main())
