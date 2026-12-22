"""
Gezielter Mitschnitt: welche Frames meldet der Gimbal beim Umschalten
zwischen Hoch- und Querformat?

Ablauf: erst eine Ruhephase als Vergleich, dann druecken Sie die
Umschalttaste beliebig oft. Am Ende steht, welcher Frametyp sich geaendert
hat und welches Byte.

Rein lesend. Es werden keine Kommandos an den Gimbal gesendet.

Aufruf:  python orient.py [AA:BB:CC:DD:EE:FF]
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

FFF0 = "0000fff0-0000-1000-8000-00805f9b34fb"
FFF4 = "0000fff4-0000-1000-8000-00805f9b34fb"
DEFAULT = None      # None = Geraetesuche (siehe bleutil.discover)
RAW = "orient_raw.tsv"

# Diese Typen rauschen dauernd (Joystick 22 Hz, Akku, Lage) - sie werden
# aufgezeichnet, aber nicht live gemeldet, sonst sieht man nichts.
NOISY = {(0x04, 0x57), (0x04, 0x05), (0x05, 0x06)}

# Die acht HID-Tasten laut Report-Deskriptor. Bits 0-4 haben wir bisher nie
# feuern sehen - eine davon koennte der Umschalter sein.
HID_BITS = {
    0: "Bit0 Play/Pause", 1: "Bit1 0xB200 (Record?)", 2: "Bit2 0x00A0",
    3: "Bit3 0x0082", 4: "Bit4 Volume-", 5: "Bit5 SHUTTER (rot)",
    6: "Bit6 Zoom In", 7: "Bit7 Zoom Out",
}

BASELINE_SECS = 8.0


def split_frames(buf: bytes) -> list[bytes]:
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


def parts(frame: bytes):
    return (frame[9], frame[10]), frame[11:-2]


def analyse(rows: list[tuple[float, str, bytes]]) -> None:
    print("\n" + "=" * 70)
    print("AUSWERTUNG")
    print("=" * 70)

    seen: dict[str, dict[tuple, collections.Counter]] = {
        "WARTEN": collections.defaultdict(collections.Counter),
        "RUHE": collections.defaultdict(collections.Counter),
        "UMSCHALTEN": collections.defaultdict(collections.Counter),
    }
    for _ts, phase, frame in rows:
        key, pl = parts(frame)
        seen[phase][key][pl.hex().upper()] += 1

    ruhe, um = seen["RUHE"], seen["UMSCHALTEN"]
    print(f"\nFrames: {sum(sum(c.values()) for c in ruhe.values())} in Ruhe, "
          f"{sum(sum(c.values()) for c in um.values())} beim Umschalten")

    # Kandidaten: in der Umschaltphase mehrere Werte, in Ruhe hoechstens einer
    print("\nFrametypen, die NUR beim Umschalten variieren:")
    found = False
    for key in sorted(um):
        if key in NOISY:
            continue
        n_um, n_ruhe = len(um[key]), len(ruhe.get(key, {}))
        if n_um >= 2 and n_ruhe <= 1:
            found = True
            print(f"\n  cmd_set 0x{key[0]:02X} cmd 0x{key[1]:02X}"
                  f"   {n_um} Varianten, {sum(um[key].values())} Frames")
            vals = [bytes.fromhex(v) for v in um[key]]
            for v, n in um[key].most_common():
                print(f"      {n:4d}x  {' '.join(v[i:i+2] for i in range(0, len(v), 2))}")
            if len({len(v) for v in vals}) == 1:
                diff = [i for i in range(len(vals[0]))
                        if len({v[i] for v in vals}) > 1]
                if diff:
                    print(f"      -> unterschiedliche Bytes: "
                          f"{', '.join(f'Byte {i}' for i in diff)}")
                    for i in diff:
                        werte = sorted({v[i] for v in vals})
                        print(f"         Byte {i}: "
                              f"{' / '.join(f'0x{w:02X}' for w in werte)}")
        elif key not in ruhe:
            found = True
            print(f"\n  cmd_set 0x{key[0]:02X} cmd 0x{key[1]:02X}"
                  f"   NUR beim Umschalten, {sum(um[key].values())} Frames")
            for v, n in um[key].most_common():
                print(f"      {n:4d}x  {' '.join(v[i:i+2] for i in range(0, len(v), 2))}")
    if not found:
        print("  keine - der Umschalter meldet sich offenbar nicht ueber FFF4")

    print(f"\nRohdaten: {RAW}")


def start_hid(t0: float, state: dict, raw) -> list:
    """Liest die HID-Collections roh mit. Gibt die Threads zurueck."""
    import ctypes as ct
    import threading
    from ctypes import wintypes

    import hidwin

    GENERIC_READ = 0x80000000
    FILE_SHARE = 1 | 2
    OPEN_EXISTING = 3

    k32 = ct.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                wintypes.DWORD, ct.c_void_p, wintypes.DWORD,
                                wintypes.DWORD, wintypes.HANDLE]
    k32.ReadFile.restype = wintypes.BOOL
    k32.ReadFile.argtypes = [wintypes.HANDLE, ct.c_void_p, wintypes.DWORD,
                             ct.POINTER(wintypes.DWORD), ct.c_void_p]

    paths = [p for p in hidwin.device_paths() if "1812" in p]
    if not paths:
        print("  * HID: keine Collection - Shutter und Zoomrad fehlen im Mitschnitt")
        return []
    print(f"  * HID: {len(paths)} Collection(s) werden mitgeschnitten")

    threads = []

    def worker(path: str, tag: str) -> None:
        h = k32.CreateFileW(path, GENERIC_READ, FILE_SHARE, None,
                            OPEN_EXISTING, 0, None)
        if h == wintypes.HANDLE(-1).value:
            print(f"  * HID {tag}: oeffnen fehlgeschlagen "
                  f"(Fehler {ct.get_last_error()})")
            return
        # Die Laenge MUSS exakt stimmen, sonst ReadFile-Fehler 1784.
        size = hidwin.input_report_length(path) or 2
        buf = ct.create_string_buffer(size)
        got = wintypes.DWORD(0)
        prev = 0
        while True:
            if not k32.ReadFile(wintypes.HANDLE(h), buf, size,
                                ct.byref(got), None):
                print(f"  * HID {tag}: ReadFile-Fehler {ct.get_last_error()}")
                return
            data = buf.raw[:got.value]
            if len(data) < 2:
                continue
            ts = time.time() - t0
            mask = data[1]
            raw.write(f"{ts:.3f}\t{state['phase']}\tHID\t{data.hex().upper()}\n")
            raw.flush()
            rising = mask & ~prev
            falling = prev & ~mask
            prev = mask
            if state["phase"] == "WARTEN":
                continue
            if rising:
                names = [HID_BITS.get(b, f"Bit{b} UNBEKANNT") for b in range(8)
                         if rising & (1 << b)]
                print(f"  [{ts:7.3f}] HID {tag} {data.hex().upper()} DRUCK  "
                      f"{' + '.join(names)}")
            elif falling and mask == 0:
                print(f"  [{ts:7.3f}] HID {tag} {data.hex().upper()} los")

    for i, path in enumerate(paths):
        th = threading.Thread(target=worker, args=(path, f"col{i+1:02d}"),
                              daemon=True)
        th.start()
        threads.append(th)
    return threads


async def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    address = args[0] if args else DEFAULT

    from bleak import BleakClient

    device, how = await bleutil.resolve(address, 10.0,
                                        lambda m: print("  *", m))
    if device is None:
        print("  !", how)
        return
    print("  *", how)

    rows: list[tuple[float, str, bytes]] = []
    raw = open(RAW, "w", encoding="utf-8", newline="\n")
    raw.write("ts\tphase\tsrc\thex\n")

    t0 = time.time()
    state = {"phase": "WARTEN"}
    last: dict[tuple, str] = {}

    def handler(_c, data: bytearray) -> None:
        ts = time.time() - t0
        for frame in split_frames(bytes(data)):
            rows.append((ts, state["phase"], frame))
            raw.write(f"{ts:.3f}\t{state['phase']}\tDUML\t{frame.hex().upper()}\n")
            key, pl = parts(frame)
            if key in NOISY:
                continue
            if state["phase"] == "WARTEN":
                # vor dem Start nichts auf den Bildschirm, nur aufzeichnen
                last[key] = pl.hex().upper()
                continue
            h = pl.hex().upper()
            prev = last.get(key)
            last[key] = h
            if prev is not None and prev != h:
                print(f"  [{ts:7.3f}] 0x{key[0]:02X}/0x{key[1]:02X} AENDERUNG  "
                      f"{' '.join(prev[i:i+2] for i in range(0, len(prev), 2))}"
                      f"  ->  "
                      f"{' '.join(h[i:i+2] for i in range(0, len(h), 2))}")
            elif prev is None:
                print(f"  [{ts:7.3f}] 0x{key[0]:02X}/0x{key[1]:02X} neu        "
                      f"{' '.join(h[i:i+2] for i in range(0, len(h), 2))}")
        raw.flush()

    client = BleakClient(device, services=[FFF0], timeout=30.0)
    await client.__aenter__()
    try:
        await client.start_notify(FFF4, handler)
        print(f"  * verbunden, MTU {client.mtu_size}")
        start_hid(t0, state, raw)
        print()

        print("=" * 70)
        print("BEREIT. Die Messung startet erst, wenn Sie ENTER druecken.")
        print("Danach: 8 s Ruhe, dann die Umschalttaste druecken.")
        print("=" * 70)
        state["phase"] = "WARTEN"
        await asyncio.to_thread(input, "  ENTER zum Starten > ")

        state["phase"] = "RUHE"
        print("\n" + "=" * 70)
        print(f"PHASE 1 - RUHE ({BASELINE_SECS:.0f} s): bitte NICHTS anfassen.")
        print("=" * 70)
        await asyncio.sleep(BASELINE_SECS)

        state["phase"] = "UMSCHALTEN"
        print("\n" + "=" * 70)
        print("PHASE 2 - Das ZOOMRAD, vier Dinge, je mit kurzer Pause:")
        print("  (a) LANGSAM eine Umdrehung in eine Richtung.")
        print("  (b) SCHNELL mehrmals in dieselbe Richtung.")
        print("  (c) Dann dasselbe in die ANDERE Richtung.")
        print("  (d) Zum Schluss das Rad 2-3x REINDRUECKEN.")
        print("          Fertig? ENTER druecken.")
        print("=" * 70)
        await asyncio.to_thread(input, "")
    finally:
        try:
            await client.stop_notify(FFF4)
        except Exception:
            pass
        try:
            await client.__aexit__(None, None, None)
        except Exception:
            pass
        raw.close()
        analyse(rows)


if __name__ == "__main__":
    asyncio.run(main())
