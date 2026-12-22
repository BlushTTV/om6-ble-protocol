"""
Liest die HID-Input-Reports des gekoppelten Gimbals mit.

Der Gimbal meldet Zoomrad und Shutter als Consumer-Control-Tasten, nicht
ueber DUML. Dieses Skript oeffnet die HID-Collections und protokolliert
jeden eingehenden Report mit Zeitstempel und aufgeloester Tastenbelegung.

ACHTUNG, Nebenwirkung: Windows verarbeitet diese Tasten selbst. Volume
Increment/Decrement veraendert die Systemlautstaerke, AC Zoom In/Out kann
die Anzeige der Vordergrund-App zoomen. Das passiert, weil der Gimbal als
Fernbedienung gekoppelt ist - nicht wegen dieses Skripts.

Rein lesend. Es wird nichts an das Geraet geschrieben.

Aufruf:  python hidlisten.py [sekunden]
"""

import ctypes as ct
import sys
import threading
import time
from ctypes import wintypes

import hidwin

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

GENERIC_READ = 0x80000000
FILE_SHARE_READ = 1
FILE_SHARE_WRITE = 2
OPEN_EXISTING = 3
INVALID = ct.c_void_p(-1).value

kernel32 = hidwin.kernel32
hid = hidwin.hid

kernel32.ReadFile.restype = wintypes.BOOL
kernel32.ReadFile.argtypes = [wintypes.HANDLE, ct.c_void_p, wintypes.DWORD,
                              ct.POINTER(wintypes.DWORD), ct.c_void_p]

LOGFILE = "hid_capture.log"
_lock = threading.Lock()
_log = None


def emit(line: str = "") -> None:
    with _lock:
        print(line, flush=True)
        if _log:
            _log.write(line + "\n")
            _log.flush()


def button_list(path: str):
    """Liefert (ReportID, [Usage-Namen in Descriptor-Reihenfolge])."""
    handle = kernel32.CreateFileW(path, 0, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                  None, OPEN_EXISTING, 0, None)
    if handle in (INVALID, -1, None):
        return None, [], 0
    try:
        pp = ct.c_void_p()
        if not hid.HidD_GetPreparsedData(wintypes.HANDLE(handle), ct.byref(pp)):
            return None, [], 0
        try:
            caps = hidwin.HIDP_CAPS()
            if hid.HidP_GetCaps(pp, ct.byref(caps)) != hidwin.HIDP_STATUS_SUCCESS:
                return None, [], 0
            n = caps.NumberInputButtonCaps
            arr = (hidwin.HIDP_BUTTON_CAPS * n)()
            ln = ct.c_ushort(n)
            names, rid = [], None
            if hid.HidP_GetButtonCaps(0, arr, ct.byref(ln),
                                      pp) == hidwin.HIDP_STATUS_SUCCESS:
                for b in arr[: ln.value]:
                    rid = b.ReportID
                    if b.IsRange:
                        for u in range(b.u.Range.UsageMin,
                                       b.u.Range.UsageMax + 1):
                            names.append(hidwin.uname(b.UsagePage, u))
                    else:
                        names.append(hidwin.uname(b.UsagePage,
                                                  b.u.NotRange.Usage))
            return rid, names, caps.InputReportByteLength
        finally:
            hid.HidD_FreePreparsedData(pp)
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


def reader(path: str, tag: str, names, size: int, t0: float) -> None:
    handle = kernel32.CreateFileW(
        path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, None,
        OPEN_EXISTING, 0, None)
    if handle in (INVALID, -1, None):
        emit(f"[{tag}] kann nicht zum Lesen geoeffnet werden "
             f"(Fehler {ct.get_last_error()}) - Windows haelt das Geraet "
             f"moeglicherweise exklusiv.")
        return
    emit(f"[{tag}] geoeffnet, Reportlaenge {size} B")
    buf = ct.create_string_buffer(size)
    got = wintypes.DWORD(0)
    last = None
    try:
        while True:
            if not kernel32.ReadFile(wintypes.HANDLE(handle), buf, size,
                                     ct.byref(got), None):
                emit(f"[{tag}] ReadFile-Fehler {ct.get_last_error()} - Ende")
                return
            data = buf.raw[: got.value]
            if data == last:
                continue
            last = data
            ts = time.time() - t0
            hexs = " ".join(f"{b:02X}" for b in data)
            # Byte 0 = ReportID, danach Bitmaske
            pressed = []
            if len(data) >= 2:
                mask = int.from_bytes(data[1:], "little")
                for i, nm in enumerate(names):
                    if mask & (1 << i):
                        pressed.append(f"Bit{i}={nm}")
            label = ", ".join(pressed) if pressed else "(losgelassen)"
            emit(f"[{ts:7.3f}s] {tag}  {hexs}   {label}")
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


def main() -> None:
    global _log
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
    _log = open(LOGFILE, "w", encoding="utf-8", newline="\n")

    paths = [p for p in hidwin.device_paths() if "1812" in p]
    if not paths:
        emit("Keine HID-Collection des Gimbals gefunden.")
        emit("Ist er gekoppelt und eingeschaltet?  python pair.py <adresse>")
        return

    emit(f"{len(paths)} HID-Collection(s) gefunden.")
    t0 = time.time()
    threads = []
    for path in paths:
        tag = "col01" if "col01" in path else ("col02" if "col02" in path
                                               else path[-12:])
        rid, names, size = button_list(path)
        emit("")
        emit(f"[{tag}] ReportID {rid}, {len(names)} Tasten:")
        for i, nm in enumerate(names):
            emit(f"    Bit {i}: {nm}")
        if size < 2:
            emit(f"[{tag}] unbrauchbare Reportlaenge, uebersprungen")
            continue
        th = threading.Thread(target=reader,
                              args=(path, tag, names, size, t0), daemon=True)
        th.start()
        threads.append(th)

    emit("")
    emit("=" * 70)
    emit("  JETZT BEDIENEN - kein Zeitlimit, lass dir Zeit")
    emit("")
    emit("   1. Zoomrad nach OBEN")
    emit("   2. Zoomrad nach UNTEN")
    emit("   3. Rote Taste (Shutter) antippen")
    emit("   4. Trigger hinten antippen")
    emit("   5. M-Taste antippen")
    emit("")
    emit("  Jeder Report erscheint sofort hier und geht nach "
         f"{LOGFILE}.")
    emit("  Hinweis: Lautstaerke oder Zoom von Windows koennen sich dabei")
    emit("  aendern - der Gimbal ist als Fernbedienung gekoppelt.")
    emit("")
    emit("  Wenn du durch bist: ENTER druecken (oder Ctrl-C).")
    emit("=" * 70)
    emit("")

    try:
        # Ein ENTER, das vom Kommandostart durchrutscht, wuerde sofort
        # beenden - die ersten Sekunden deshalb ignorieren.
        started = time.time()
        while True:
            input()
            if time.time() - started >= 4.0:
                break
            emit("  (zu frueh - laeuft weiter, ENTER nochmal wenn du fertig bist)")
    except (EOFError, KeyboardInterrupt):
        # kein Terminal oder abgebrochen -> auf das Zeitlimit zurueckfallen
        emit(f"(kein ENTER moeglich, warte {duration:.0f} s)")
        try:
            time.sleep(duration)
        except KeyboardInterrupt:
            pass

    emit("")
    emit(f"Fertig. Protokoll: {LOGFILE}")
    _log.close()


if __name__ == "__main__":
    main()
