"""
HID-Eingaben ueber RawInput lesen und Windows' Eigenbedienung unterdruecken.

Problem: Solange der Gimbal gekoppelt ist, verarbeitet Windows die
Consumer-Control-Tasten selbst - das Zoomrad zoomt die Vordergrundanwendung,
die rote Taste verstellt die Systemlautstaerke.

Ansatz: RawInput mit RIDEV_NOLEGACY fuer die Consumer-Control-Seite (Usage
Page 0x0C). Damit soll Windows keine Alttasten-Nachrichten mehr aus diesen
Geraeten erzeugen. Ob das bei Consumer Controls wirklich greift, muss
gemessen werden - die Umsetzung sitzt moeglicherweise tiefer im HID-Stack.

RawInput braucht ein Fenster und eine Nachrichtenschleife, deshalb ein
reines Nachrichtenfenster (HWND_MESSAGE) in einem eigenen Thread.

Aufruf:  python rawinput.py          (Test, zeigt alle Reports)
         python rawinput.py --legacy (ohne NOLEGACY, zum Vergleich)

Rein lesend. Es werden keine Kommandos an den Gimbal gesendet.
"""

from __future__ import annotations

import ctypes as ct
import sys
import threading
import time
from ctypes import wintypes

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

user32 = ct.WinDLL("user32", use_last_error=True)
kernel32 = ct.WinDLL("kernel32", use_last_error=True)

HWND_MESSAGE = wintypes.HWND(-3)
WM_INPUT = 0x00FF
WM_CLOSE = 0x0010
RID_INPUT = 0x10000003
RIM_TYPEHID = 2
RIDI_DEVICENAME = 0x20000007

RIDEV_REMOVE = 0x00000001
RIDEV_EXCLUDE = 0x00000010
RIDEV_PAGEONLY = 0x00000020
RIDEV_NOLEGACY = 0x00000030          # EXCLUDE | PAGEONLY
RIDEV_INPUTSINK = 0x00000100         # auch im Hintergrund empfangen
RIDEV_NOHOTKEYS = 0x00000200

USAGE_PAGE_CONSUMER = 0x0C
USAGE_CONSUMER_CONTROL = 0x01


class RAWINPUTDEVICE(ct.Structure):
    _fields_ = [("usUsagePage", wintypes.USHORT),
                ("usUsage", wintypes.USHORT),
                ("dwFlags", wintypes.DWORD),
                ("hwndTarget", wintypes.HWND)]


class RAWINPUTHEADER(ct.Structure):
    _fields_ = [("dwType", wintypes.DWORD),
                ("dwSize", wintypes.DWORD),
                ("hDevice", wintypes.HANDLE),
                ("wParam", wintypes.WPARAM)]


class RAWHID(ct.Structure):
    _fields_ = [("dwSizeHid", wintypes.DWORD),
                ("dwCount", wintypes.DWORD),
                ("bRawData", ct.c_ubyte * 1)]


WNDPROC = ct.WINFUNCTYPE(ct.c_longlong, wintypes.HWND, wintypes.UINT,
                         wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ct.Structure):
    _fields_ = [("cbSize", wintypes.UINT),
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ct.c_int),
                ("cbWndExtra", ct.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
                ("hIconSm", wintypes.HICON)]


def _signatures() -> None:
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.RegisterClassExW.argtypes = [ct.POINTER(WNDCLASSEXW)]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ct.c_int, ct.c_int, ct.c_int, ct.c_int, wintypes.HWND,
        wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.DefWindowProcW.restype = ct.c_longlong
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                      wintypes.WPARAM, wintypes.LPARAM]
    user32.RegisterRawInputDevices.restype = wintypes.BOOL
    user32.RegisterRawInputDevices.argtypes = [ct.POINTER(RAWINPUTDEVICE),
                                               wintypes.UINT, wintypes.UINT]
    user32.GetRawInputData.restype = wintypes.UINT
    user32.GetRawInputData.argtypes = [wintypes.HANDLE, wintypes.UINT,
                                       wintypes.LPVOID,
                                       ct.POINTER(wintypes.UINT),
                                       wintypes.UINT]
    user32.GetRawInputDeviceInfoW.restype = wintypes.UINT
    user32.GetRawInputDeviceInfoW.argtypes = [wintypes.HANDLE, wintypes.UINT,
                                              wintypes.LPVOID,
                                              ct.POINTER(wintypes.UINT)]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [ct.POINTER(wintypes.MSG), wintypes.HWND,
                                   wintypes.UINT, wintypes.UINT]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                    wintypes.WPARAM, wintypes.LPARAM]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]


_signatures()


def device_name(handle) -> str:
    size = wintypes.UINT(0)
    user32.GetRawInputDeviceInfoW(handle, RIDI_DEVICENAME, None,
                                  ct.byref(size))
    if not size.value:
        return "?"
    buf = ct.create_unicode_buffer(size.value)
    user32.GetRawInputDeviceInfoW(handle, RIDI_DEVICENAME, buf,
                                  ct.byref(size))
    return buf.value


class RawInputReader:
    """Empfaengt HID-Reports der Consumer-Control-Seite per RawInput.

    on_report(name, data) wird aus dem Nachrichten-Thread aufgerufen.
    """

    def __init__(self, on_report, no_legacy: bool = True) -> None:
        self.on_report = on_report
        self.no_legacy = no_legacy
        self.hwnd = None
        self.ready = threading.Event()
        self.error: str | None = None
        self._names: dict[int, str] = {}
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> bool:
        self._thread.start()
        self.ready.wait(5.0)
        return self.error is None and self.hwnd is not None

    def stop(self) -> None:
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    # --- alles ab hier laeuft im eigenen Thread

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_INPUT:
            self._on_wm_input(lparam)
            # Nicht abfangen: DefWindowProc muss RawInput aufraeumen
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _on_wm_input(self, lparam) -> None:
        size = wintypes.UINT(0)
        hdr = ct.sizeof(RAWINPUTHEADER)
        if user32.GetRawInputData(wintypes.HANDLE(lparam), RID_INPUT, None,
                                  ct.byref(size), hdr) != 0 or not size.value:
            return
        buf = ct.create_string_buffer(size.value)
        if user32.GetRawInputData(wintypes.HANDLE(lparam), RID_INPUT, buf,
                                  ct.byref(size), hdr) != size.value:
            return
        header = ct.cast(buf, ct.POINTER(RAWINPUTHEADER)).contents
        if header.dwType != RIM_TYPEHID:
            return
        hid = ct.cast(ct.byref(buf, hdr), ct.POINTER(RAWHID)).contents
        n, count = hid.dwSizeHid, hid.dwCount
        base = hdr + ct.sizeof(wintypes.DWORD) * 2
        key = int(header.hDevice or 0)
        if key not in self._names:
            self._names[key] = device_name(header.hDevice)
        for i in range(count):
            data = bytes(buf.raw[base + i * n: base + (i + 1) * n])
            self.on_report(self._names[key], data)

    def _run(self) -> None:
        try:
            self._proc = WNDPROC(self._wndproc)   # Referenz halten!
            hinst = kernel32.GetModuleHandleW(None)
            cls = WNDCLASSEXW()
            cls.cbSize = ct.sizeof(WNDCLASSEXW)
            cls.lpfnWndProc = self._proc
            cls.hInstance = hinst
            cls.lpszClassName = f"OM6RawInput{id(self)}"
            if not user32.RegisterClassExW(ct.byref(cls)):
                self.error = f"RegisterClassExW: {ct.get_last_error()}"
                return
            self.hwnd = user32.CreateWindowExW(
                0, cls.lpszClassName, None, 0, 0, 0, 0, 0,
                HWND_MESSAGE, None, hinst, None)
            if not self.hwnd:
                self.error = f"CreateWindowExW: {ct.get_last_error()}"
                return

            flags = RIDEV_INPUTSINK
            if self.no_legacy:
                flags |= RIDEV_NOLEGACY | RIDEV_NOHOTKEYS
            rid = RAWINPUTDEVICE(USAGE_PAGE_CONSUMER, USAGE_CONSUMER_CONTROL,
                                 flags, wintypes.HWND(self.hwnd))
            if not user32.RegisterRawInputDevices(ct.byref(rid), 1,
                                                  ct.sizeof(RAWINPUTDEVICE)):
                self.error = (f"RegisterRawInputDevices: "
                              f"{ct.get_last_error()}")
                return
        finally:
            self.ready.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ct.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ct.byref(msg))
            user32.DispatchMessageW(ct.byref(msg))


def main() -> None:
    no_legacy = "--legacy" not in sys.argv
    t0 = time.time()
    seen = {"n": 0}

    def report(name: str, data: bytes) -> None:
        seen["n"] += 1
        short = "gimbal" if "1812" in name else name[:40]
        bits = [b for b in range(8) if len(data) > 1 and data[1] & (1 << b)]
        print(f"  [{time.time() - t0:7.3f}] {short:8s} {data.hex().upper()}"
              + (f"   Bits {bits}" if bits else "   (los)"))

    print(f"RawInput-Test, NOLEGACY {'AN' if no_legacy else 'AUS'}")
    print("=" * 70)
    reader = RawInputReader(report, no_legacy=no_legacy)
    if not reader.start():
        print(f"  FEHLGESCHLAGEN: {reader.error}")
        return
    print("  * registriert fuer Usage Page 0x0C (Consumer Control)")
    print("  * Fenster laeuft, Reports kommen unten an.\n")
    print("Jetzt am Zoomrad drehen und die rote Taste druecken.")
    print("Pruefen Sie dabei, ob Windows noch mitzoomt bzw. die Lautstaerke")
    print("verstellt. ENTER beendet den Test.\n")
    try:
        input()
    finally:
        reader.stop()
        print(f"\n{seen['n']} Reports empfangen.")


if __name__ == "__main__":
    main()
