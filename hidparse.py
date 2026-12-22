"""
Parser fuer HID Report Descriptors (die Report Map aus Characteristic 0x2A4B).

Gibt den Descriptor als lesbaren Baum aus und fasst am Ende zusammen, welche
Report-IDs es gibt und wie die Bits darin belegt sind.

Auch einzeln nutzbar:  python hidparse.py "05 01 09 06 ..."
"""

import sys

USAGE_PAGES = {
    0x01: "Generic Desktop",
    0x02: "Simulation",
    0x03: "VR",
    0x04: "Sport",
    0x05: "Game",
    0x06: "Generic Device",
    0x07: "Keyboard/Keypad",
    0x08: "LED",
    0x09: "Button",
    0x0A: "Ordinal",
    0x0B: "Telephony",
    0x0C: "Consumer",
    0x0D: "Digitizer",
    0x0F: "PID",
    0x10: "Unicode",
    0x12: "Eye/Head Tracker",
    0x14: "Aux Display",
    0x20: "Sensors",
    0x84: "Power Device",
    0x85: "Battery System",
}

GENERIC_DESKTOP = {
    0x01: "Pointer", 0x02: "Mouse", 0x04: "Joystick", 0x05: "Game Pad",
    0x06: "Keyboard", 0x07: "Keypad", 0x08: "Multi-axis Controller",
    0x30: "X", 0x31: "Y", 0x32: "Z", 0x33: "Rx", 0x34: "Ry", 0x35: "Rz",
    0x36: "Slider", 0x37: "Dial", 0x38: "Wheel", 0x39: "Hat switch",
    0x3A: "Counted Buffer", 0x80: "System Control",
    0x81: "System Power Down", 0x82: "System Sleep", 0x83: "System Wake Up",
}

CONSUMER = {
    0x01: "Consumer Control", 0x30: "Power", 0x40: "Menu",
    0xB0: "Play", 0xB1: "Pause", 0xB2: "Record", 0xB3: "Fast Forward",
    0xB4: "Rewind", 0xB5: "Scan Next Track", 0xB6: "Scan Previous Track",
    0xB7: "Stop", 0xCD: "Play/Pause",
    0xE0: "Volume", 0xE2: "Mute", 0xE9: "Volume Increment",
    0xEA: "Volume Decrement",
    0x6F: "Brightness Increment", 0x70: "Brightness Decrement",
    0x21: "Search", 0x22: "Go To", 0x223: "AC Home", 0x224: "AC Back",
    0x225: "AC Forward", 0x226: "AC Stop", 0x227: "AC Refresh",
    0x22D: "AC Zoom In", 0x22E: "AC Zoom Out", 0x22F: "AC Zoom",
    0x232: "AC View Toggle",
}

MAIN_TAGS = {0x8: "Input", 0x9: "Output", 0xA: "Collection",
             0xB: "Feature", 0xC: "End Collection"}
GLOBAL_TAGS = {0x0: "Usage Page", 0x1: "Logical Minimum", 0x2: "Logical Maximum",
               0x3: "Physical Minimum", 0x4: "Physical Maximum",
               0x5: "Unit Exponent", 0x6: "Unit", 0x7: "Report Size",
               0x8: "Report ID", 0x9: "Report Count", 0xA: "Push", 0xB: "Pop"}
LOCAL_TAGS = {0x0: "Usage", 0x1: "Usage Minimum", 0x2: "Usage Maximum",
              0x3: "Designator Index", 0x4: "Designator Minimum",
              0x5: "Designator Maximum", 0x7: "String Index",
              0x8: "String Minimum", 0x9: "String Maximum", 0xA: "Delimiter"}
COLLECTIONS = {0x00: "Physical", 0x01: "Application", 0x02: "Logical",
               0x03: "Report", 0x04: "Named Array", 0x05: "Usage Switch",
               0x06: "Usage Modifier"}


def usage_name(page: int, usage) -> str:
    if isinstance(usage, tuple):  # ("range", lo, hi)
        _, lo, hi = usage
        return (f"{usage_name(page, lo)} .. {usage_name(page, hi)} "
                f"({hi - lo + 1} Usages)")
    if page == 0x01:
        return GENERIC_DESKTOP.get(usage, f"0x{usage:02X}")
    if page == 0x0C:
        return CONSUMER.get(usage, f"0x{usage:02X}")
    if page == 0x09:
        return f"Button {usage}"
    return f"0x{usage:02X}"


def input_flags(v: int) -> str:
    bits = [
        "Constant" if v & 1 else "Data",
        "Variable" if v & 2 else "Array",
        "Relative" if v & 4 else "Absolute",
    ]
    if v & 8:
        bits.append("Wrap")
    if v & 16:
        bits.append("Non-linear")
    if v & 32:
        bits.append("No Preferred")
    if v & 64:
        bits.append("Null State")
    return ", ".join(bits)


def parse(data: bytes, emit=print) -> None:
    i = 0
    depth = 0
    g = {"usage_page": 0, "report_size": 0, "report_count": 0,
         "report_id": None, "logical_min": 0, "logical_max": 0}
    locals_usages: list[int] = []
    reports: dict = {}

    emit(f"Report Map, {len(data)} Byte\n")

    while i < len(data):
        prefix = data[i]
        size = prefix & 0x03
        size = 4 if size == 3 else size
        typ = (prefix >> 2) & 0x03
        tag = (prefix >> 4) & 0x0F
        i += 1
        raw = data[i : i + size]
        i += size
        val = int.from_bytes(raw, "little") if raw else 0
        sval = int.from_bytes(raw, "little", signed=True) if raw else 0

        ind = "  " * depth

        if typ == 0:  # Main
            name = MAIN_TAGS.get(tag, f"Main 0x{tag:X}")
            if tag == 0xA:
                emit(f"{ind}Collection ({COLLECTIONS.get(val, val)})")
                depth += 1
            elif tag == 0xC:
                depth = max(0, depth - 1)
                emit(f"{'  ' * depth}End Collection")
            else:
                names = ", ".join(
                    usage_name(g["usage_page"], u) for u in locals_usages
                ) or "-"
                emit(f"{ind}{name} ({input_flags(val)})")
                emit(f"{ind}  Usages: {names}")
                emit(f"{ind}  {g['report_count']} x {g['report_size']} bit, "
                     f"logical {g['logical_min']}..{g['logical_max']}")
                if name == "Input":
                    rid = g["report_id"]
                    entry = reports.setdefault(rid, {"bits": 0, "fields": []})
                    entry["fields"].append({
                        "offset": entry["bits"],
                        "count": g["report_count"],
                        "size": g["report_size"],
                        "page": g["usage_page"],
                        "usages": list(locals_usages),
                        "lmin": g["logical_min"],
                        "lmax": g["logical_max"],
                        "flags": val,
                    })
                    entry["bits"] += g["report_count"] * g["report_size"]
            locals_usages = []

        elif typ == 1:  # Global
            name = GLOBAL_TAGS.get(tag, f"Global 0x{tag:X}")
            if tag == 0x0:
                g["usage_page"] = val
                emit(f"{ind}Usage Page ({USAGE_PAGES.get(val, f'0x{val:02X}')})")
            elif tag == 0x1:
                g["logical_min"] = sval
                emit(f"{ind}Logical Minimum ({sval})")
            elif tag == 0x2:
                g["logical_max"] = sval
                emit(f"{ind}Logical Maximum ({sval})")
            elif tag == 0x7:
                g["report_size"] = val
                emit(f"{ind}Report Size ({val})")
            elif tag == 0x8:
                g["report_id"] = val
                emit(f"{ind}Report ID ({val})")
            elif tag == 0x9:
                g["report_count"] = val
                emit(f"{ind}Report Count ({val})")
            else:
                emit(f"{ind}{name} ({val})")

        else:  # Local
            name = LOCAL_TAGS.get(tag, f"Local 0x{tag:X}")
            if tag == 0x0:
                locals_usages.append(val)
                emit(f"{ind}Usage ({usage_name(g['usage_page'], val)})")
            elif tag in (0x1, 0x2):
                emit(f"{ind}{name} ({usage_name(g['usage_page'], val)})")
                if tag == 0x1:
                    g["_umin"] = val
                else:
                    lo = g.get("_umin", val)
                    # grosse Bereiche nicht aufzaehlen, sonst ist die
                    # Ausgabe unlesbar
                    if val - lo <= 32:
                        locals_usages.extend(range(lo, val + 1))
                    else:
                        locals_usages.append(("range", lo, val))
            else:
                emit(f"{ind}{name} ({val})")

    # Zusammenfassung
    emit("")
    emit("=" * 70)
    emit("INPUT REPORTS - Bitbelegung")
    emit("=" * 70)
    for rid, entry in sorted(reports.items(), key=lambda kv: (kv[0] is None, kv[0])):
        total = entry["bits"]
        emit("")
        emit(f"Report ID {rid if rid is not None else '(keine)'}  "
             f"- {total} bit = {total / 8:.1f} Byte Nutzdaten")
        for f in entry["fields"]:
            names = ", ".join(
                usage_name(f["page"], u) for u in f["usages"][:6]
            ) or "-"
            if len(f["usages"]) > 6:
                names += f" ... (+{len(f['usages']) - 6})"
            kind = "Konstante/Padding" if f["flags"] & 1 else names
            emit(f"  Bit {f['offset']:3d}..{f['offset'] + f['count'] * f['size'] - 1:3d}  "
                 f"{f['count']:2d} x {f['size']:2d} bit  "
                 f"[{f['lmin']}..{f['lmax']}]  {kind}")


def main() -> None:
    if len(sys.argv) < 2:
        print("Aufruf: python hidparse.py \"05 01 09 06 ...\"")
        sys.exit(1)
    data = bytes.fromhex(sys.argv[1].replace(" ", ""))
    parse(data)


if __name__ == "__main__":
    main()
