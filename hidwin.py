"""
Liest die HID-Capabilities des gekoppelten Gimbals ueber die Windows-HID-API.

Hintergrund: Windows beansprucht HOGP-Geraete (0x1812) fuer seinen eigenen
HID-Stack und reicht sie nicht ueber die GATT-API durch. Ueber SetupAPI und
hid.dll kommt man trotzdem an die Reportstruktur - das ist das Gegenstueck
zur Report Map, nur schon von Windows geparst.

Nur ctypes und Windows-Bordmittel, keine zusaetzlichen Pakete.
Rein lesend: das Geraet wird mit dwDesiredAccess=0 geoeffnet, also ohne
Lese- oder Schreibzugriff auf die Reports.

Aufruf:
    python hidwin.py              # alle HID-Geraete auflisten
    python hidwin.py AABBCCDDEEFF # nur Geraete, deren Pfad das enthaelt
"""

import ctypes as ct
import sys
from ctypes import wintypes

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

setupapi = ct.WinDLL("setupapi")
hid = ct.WinDLL("hid")
kernel32 = ct.WinDLL("kernel32", use_last_error=True)

DIGCF_PRESENT = 0x02
DIGCF_DEVICEINTERFACE = 0x10
INVALID_HANDLE_VALUE = ct.c_void_p(-1).value
FILE_SHARE_READ = 1
FILE_SHARE_WRITE = 2
OPEN_EXISTING = 3
HIDP_STATUS_SUCCESS = 0x00110000
USAGE = wintypes.USHORT

USAGE_PAGES = {
    0x01: "Generic Desktop", 0x02: "Simulation", 0x06: "Generic Device",
    0x07: "Keyboard/Keypad", 0x08: "LED", 0x09: "Button", 0x0B: "Telephony",
    0x0C: "Consumer", 0x0D: "Digitizer", 0x20: "Sensors",
}
GENERIC_DESKTOP = {
    0x01: "Pointer", 0x02: "Mouse", 0x04: "Joystick", 0x05: "Game Pad",
    0x06: "Keyboard", 0x07: "Keypad", 0x30: "X", 0x31: "Y", 0x32: "Z",
    0x33: "Rx", 0x34: "Ry", 0x35: "Rz", 0x36: "Slider", 0x37: "Dial",
    0x38: "Wheel", 0x39: "Hat switch", 0x80: "System Control",
}
CONSUMER = {
    0x01: "Consumer Control", 0x30: "Power", 0x40: "Menu",
    0xB0: "Play", 0xB1: "Pause", 0xB2: "Record", 0xB5: "Scan Next Track",
    0xB6: "Scan Previous Track", 0xB7: "Stop", 0xCD: "Play/Pause",
    0xE0: "Volume", 0xE2: "Mute", 0xE9: "Volume Increment",
    0xEA: "Volume Decrement", 0x6F: "Brightness Increment",
    0x70: "Brightness Decrement", 0x21: "Search",
    0x223: "AC Home", 0x224: "AC Back", 0x22D: "AC Zoom In",
    0x22E: "AC Zoom Out", 0x22F: "AC Zoom", 0x232: "AC View Toggle",
}


def uname(page: int, usage: int) -> str:
    if page == 0x01:
        return GENERIC_DESKTOP.get(usage, f"0x{usage:04X}")
    if page == 0x0C:
        return CONSUMER.get(usage, f"0x{usage:04X}")
    if page == 0x09:
        return f"Button {usage}"
    if page == 0x07:
        return f"Key 0x{usage:02X}"
    return f"0x{usage:04X}"


def pname(page: int) -> str:
    return USAGE_PAGES.get(page, f"0x{page:04X}")


class GUID(ct.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", wintypes.BYTE * 8)]


def _setup_signatures() -> None:
    """Ohne restype kuerzt ctypes 64-Bit-Handles auf int - zwingend noetig."""
    setupapi.SetupDiGetClassDevsW.restype = wintypes.HANDLE
    setupapi.SetupDiGetClassDevsW.argtypes = [
        ct.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
    setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
    setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        wintypes.HANDLE, ct.c_void_p, ct.POINTER(GUID), wintypes.DWORD,
        ct.POINTER(SP_DEVICE_INTERFACE_DATA)]
    setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
    setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        wintypes.HANDLE, ct.POINTER(SP_DEVICE_INTERFACE_DATA), ct.c_void_p,
        wintypes.DWORD, ct.POINTER(wintypes.DWORD), ct.c_void_p]
    setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]

    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    hid.HidD_GetHidGuid.restype = None
    hid.HidD_GetHidGuid.argtypes = [ct.POINTER(GUID)]
    hid.HidD_GetAttributes.restype = wintypes.BOOL
    hid.HidD_GetAttributes.argtypes = [wintypes.HANDLE,
                                       ct.POINTER(HIDD_ATTRIBUTES)]
    for fn in (hid.HidD_GetProductString, hid.HidD_GetManufacturerString):
        fn.restype = wintypes.BOOL
        fn.argtypes = [wintypes.HANDLE, ct.c_void_p, ct.c_ulong]
    hid.HidD_GetPreparsedData.restype = wintypes.BOOL
    hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE,
                                          ct.POINTER(ct.c_void_p)]
    hid.HidD_FreePreparsedData.restype = wintypes.BOOL
    hid.HidD_FreePreparsedData.argtypes = [ct.c_void_p]
    hid.HidP_GetCaps.restype = ct.c_long
    hid.HidP_GetCaps.argtypes = [ct.c_void_p, ct.POINTER(HIDP_CAPS)]
    hid.HidP_GetButtonCaps.restype = ct.c_long
    hid.HidP_GetValueCaps.restype = ct.c_long


class SP_DEVICE_INTERFACE_DATA(ct.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("InterfaceClassGuid", GUID),
                ("Flags", wintypes.DWORD), ("Reserved", ct.POINTER(ct.c_ulong))]


class HIDD_ATTRIBUTES(ct.Structure):
    _fields_ = [("Size", ct.c_ulong), ("VendorID", ct.c_ushort),
                ("ProductID", ct.c_ushort), ("VersionNumber", ct.c_ushort)]


class HIDP_CAPS(ct.Structure):
    _fields_ = [
        ("Usage", USAGE), ("UsagePage", USAGE),
        ("InputReportByteLength", ct.c_ushort),
        ("OutputReportByteLength", ct.c_ushort),
        ("FeatureReportByteLength", ct.c_ushort),
        ("Reserved", ct.c_ushort * 17),
        ("NumberLinkCollectionNodes", ct.c_ushort),
        ("NumberInputButtonCaps", ct.c_ushort),
        ("NumberInputValueCaps", ct.c_ushort),
        ("NumberInputDataIndices", ct.c_ushort),
        ("NumberOutputButtonCaps", ct.c_ushort),
        ("NumberOutputValueCaps", ct.c_ushort),
        ("NumberOutputDataIndices", ct.c_ushort),
        ("NumberFeatureButtonCaps", ct.c_ushort),
        ("NumberFeatureValueCaps", ct.c_ushort),
        ("NumberFeatureDataIndices", ct.c_ushort),
    ]


class _RANGE(ct.Structure):
    _fields_ = [("UsageMin", USAGE), ("UsageMax", USAGE),
                ("StringMin", ct.c_ushort), ("StringMax", ct.c_ushort),
                ("DesignatorMin", ct.c_ushort), ("DesignatorMax", ct.c_ushort),
                ("DataIndexMin", ct.c_ushort), ("DataIndexMax", ct.c_ushort)]


class _NOTRANGE(ct.Structure):
    _fields_ = [("Usage", USAGE), ("Reserved1", USAGE),
                ("StringIndex", ct.c_ushort), ("Reserved2", ct.c_ushort),
                ("DesignatorIndex", ct.c_ushort), ("Reserved3", ct.c_ushort),
                ("DataIndex", ct.c_ushort), ("Reserved4", ct.c_ushort)]


class _U(ct.Union):
    _fields_ = [("Range", _RANGE), ("NotRange", _NOTRANGE)]


class HIDP_BUTTON_CAPS(ct.Structure):
    _fields_ = [
        ("UsagePage", USAGE), ("ReportID", ct.c_ubyte), ("IsAlias", ct.c_ubyte),
        ("BitField", ct.c_ushort), ("LinkCollection", ct.c_ushort),
        ("LinkUsage", USAGE), ("LinkUsagePage", USAGE),
        ("IsRange", ct.c_ubyte), ("IsStringRange", ct.c_ubyte),
        ("IsDesignatorRange", ct.c_ubyte), ("IsAbsolute", ct.c_ubyte),
        ("ReportCount", ct.c_ushort), ("Reserved2", ct.c_ushort),
        ("Reserved", ct.c_ulong * 9), ("u", _U),
    ]


class HIDP_VALUE_CAPS(ct.Structure):
    _fields_ = [
        ("UsagePage", USAGE), ("ReportID", ct.c_ubyte), ("IsAlias", ct.c_ubyte),
        ("BitField", ct.c_ushort), ("LinkCollection", ct.c_ushort),
        ("LinkUsage", USAGE), ("LinkUsagePage", USAGE),
        ("IsRange", ct.c_ubyte), ("IsStringRange", ct.c_ubyte),
        ("IsDesignatorRange", ct.c_ubyte), ("IsAbsolute", ct.c_ubyte),
        ("HasNull", ct.c_ubyte), ("Reserved", ct.c_ubyte),
        ("BitSize", ct.c_ushort), ("ReportCount", ct.c_ushort),
        ("Reserved2", ct.c_ushort * 5),
        ("UnitsExp", ct.c_ulong), ("Units", ct.c_ulong),
        ("LogicalMin", ct.c_long), ("LogicalMax", ct.c_long),
        ("PhysicalMin", ct.c_long), ("PhysicalMax", ct.c_long),
        ("u", _U),
    ]


_setup_signatures()  # erst hier, die Strukturen oben muessen schon stehen


def device_paths():
    guid = GUID()
    hid.HidD_GetHidGuid(ct.byref(guid))
    info = setupapi.SetupDiGetClassDevsW(
        ct.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if info == INVALID_HANDLE_VALUE:
        return
    try:
        idx = 0
        while True:
            iface = SP_DEVICE_INTERFACE_DATA()
            iface.cbSize = ct.sizeof(SP_DEVICE_INTERFACE_DATA)
            if not setupapi.SetupDiEnumDeviceInterfaces(
                    info, None, ct.byref(guid), idx, ct.byref(iface)):
                break
            idx += 1
            need = wintypes.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(
                info, ct.byref(iface), None, 0, ct.byref(need), None)
            if not need.value:
                continue
            buf = ct.create_string_buffer(need.value)
            # cbSize ist 8 auf x64 (DWORD + WCHAR mit Padding)
            ct.cast(buf, ct.POINTER(wintypes.DWORD))[0] = 8
            if setupapi.SetupDiGetDeviceInterfaceDetailW(
                    info, ct.byref(iface), ct.cast(buf, ct.c_void_p),
                    need.value, ct.byref(need), None):
                yield ct.wstring_at(ct.addressof(buf) + 4)
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(info)


def hid_string(fn, handle) -> str:
    buf = ct.create_unicode_buffer(256)
    try:
        if fn(handle, buf, ct.sizeof(buf)):
            return buf.value
    except Exception:
        pass
    return ""


def describe(path: str) -> None:
    # dwDesiredAccess = 0: nur Metadaten, kein Lese-/Schreibzugriff
    handle = kernel32.CreateFileW(
        path, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, None,
        OPEN_EXISTING, 0, None)
    if handle == INVALID_HANDLE_VALUE or handle == -1:
        print(f"  (kann nicht geoeffnet werden, Fehler "
              f"{ct.get_last_error()})")
        return
    try:
        attrs = HIDD_ATTRIBUTES()
        attrs.Size = ct.sizeof(attrs)
        hid.HidD_GetAttributes(wintypes.HANDLE(handle), ct.byref(attrs))
        product = hid_string(hid.HidD_GetProductString, wintypes.HANDLE(handle))
        vendor = hid_string(hid.HidD_GetManufacturerString,
                            wintypes.HANDLE(handle))
        print(f"  VID 0x{attrs.VendorID:04X}  PID 0x{attrs.ProductID:04X}  "
              f"Version 0x{attrs.VersionNumber:04X}")
        if vendor or product:
            print(f"  Hersteller: {vendor or '-'}   Produkt: {product or '-'}")

        pp = ct.c_void_p()
        if not hid.HidD_GetPreparsedData(wintypes.HANDLE(handle),
                                         ct.byref(pp)):
            print("  (keine Preparsed Data)")
            return
        try:
            caps = HIDP_CAPS()
            if hid.HidP_GetCaps(pp, ct.byref(caps)) != HIDP_STATUS_SUCCESS:
                print("  (HidP_GetCaps fehlgeschlagen)")
                return
            print(f"  Top-Level: {pname(caps.UsagePage)} / "
                  f"{uname(caps.UsagePage, caps.Usage)}")
            print(f"  Reportlaengen: Input {caps.InputReportByteLength} B, "
                  f"Output {caps.OutputReportByteLength} B, "
                  f"Feature {caps.FeatureReportByteLength} B")

            n = caps.NumberInputButtonCaps
            if n:
                arr = (HIDP_BUTTON_CAPS * n)()
                ln = ct.c_ushort(n)
                if hid.HidP_GetButtonCaps(0, arr, ct.byref(ln),
                                          pp) == HIDP_STATUS_SUCCESS:
                    print(f"  {ln.value} Button-Caps (Input):")
                    for b in arr[:ln.value]:
                        if b.IsRange:
                            u = (f"{uname(b.UsagePage, b.u.Range.UsageMin)} .. "
                                 f"{uname(b.UsagePage, b.u.Range.UsageMax)} "
                                 f"({b.u.Range.UsageMax - b.u.Range.UsageMin + 1})")
                        else:
                            u = uname(b.UsagePage, b.u.NotRange.Usage)
                        print(f"    ReportID {b.ReportID:3d}  "
                              f"{pname(b.UsagePage):<18} {u}")

            n = caps.NumberInputValueCaps
            if n:
                arr = (HIDP_VALUE_CAPS * n)()
                ln = ct.c_ushort(n)
                if hid.HidP_GetValueCaps(0, arr, ct.byref(ln),
                                         pp) == HIDP_STATUS_SUCCESS:
                    print(f"  {ln.value} Value-Caps (Input):")
                    for v in arr[:ln.value]:
                        if v.IsRange:
                            u = (f"{uname(v.UsagePage, v.u.Range.UsageMin)} .. "
                                 f"{uname(v.UsagePage, v.u.Range.UsageMax)}")
                        else:
                            u = uname(v.UsagePage, v.u.NotRange.Usage)
                        print(f"    ReportID {v.ReportID:3d}  "
                              f"{pname(v.UsagePage):<18} {u}  "
                              f"{v.ReportCount} x {v.BitSize} bit  "
                              f"[{v.LogicalMin}..{v.LogicalMax}]  "
                              f"{'absolut' if v.IsAbsolute else 'relativ'}")
        finally:
            hid.HidD_FreePreparsedData(pp)
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


def main() -> None:
    needle = sys.argv[1].upper() if len(sys.argv) > 1 else None
    found = 0
    for path in device_paths():
        if needle and needle not in path.upper():
            continue
        found += 1
        print("=" * 70)
        print(path)
        describe(path)
        print()
    if not found:
        print("Keine passenden HID-Geraete gefunden."
              if needle else "Keine HID-Geraete gefunden.")


if __name__ == "__main__":
    main()


def input_report_length(path: str) -> int:
    """Laenge eines Input-Reports in Bytes, 0 wenn nicht ermittelbar.

    ReadFile auf ein HID-Geraet muss GENAU diese Zahl anfordern - fragt man
    mehr an, scheitert der Aufruf mit Fehler 1784 (invalid user buffer).
    """
    handle = kernel32.CreateFileW(path, 0, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                  None, OPEN_EXISTING, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        return 0
    try:
        pp = ct.c_void_p()
        if not hid.HidD_GetPreparsedData(wintypes.HANDLE(handle), ct.byref(pp)):
            return 0
        try:
            caps = HIDP_CAPS()
            if hid.HidP_GetCaps(pp, ct.byref(caps)) != HIDP_STATUS_SUCCESS:
                return 0
            return int(caps.InputReportByteLength)
        finally:
            hid.HidD_FreePreparsedData(pp)
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))
