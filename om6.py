"""
OM6 — vereinheitlichte Eingabe-Events des DJI Osmo Mobile 6.

Fuehrt die beiden Transportwege zusammen, die das Reverse Engineering
ergeben hat (siehe findings.md):

  DUML ueber BLE (Service 0xFFF0, Notify 0xFFF4)
      Joystick (2 Achsen), M-Taste, Trigger, Akku      - kein Pairing noetig

  HID ueber die Windows-HID-API (Consumer Control)
      Zoomrad hoch/runter, Shutter                      - Pairing noetig

Beides laeuft parallel und muendet in einen gemeinsamen Event-Strom.

Als Bibliothek:

    async for ev in OM6("AA:BB:CC:DD:EE:FF").events():
        print(ev.kind, ev.name, ev.value)

Als Demo:

    python om6.py AA:BB:CC:DD:EE:FF

Rein lesend. Es werden keine Kommandos an den Gimbal gesendet.
"""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from dataclasses import dataclass, field

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ---------------------------------------------------------------- Konstanten

FFF0 = "0000fff0-0000-1000-8000-00805f9b34fb"
FFF4 = "0000fff4-0000-1000-8000-00805f9b34fb"
FFF5 = "0000fff5-0000-1000-8000-00805f9b34fb"      # Schreiben: Kommandos

AXIS_MAX = 660          # Saettigung der Joystick-Achsen
AXIS_DEADZONE = 12      # darunter als Null behandeln

# Flag-Byte in 0x04/0x57 - Bit 0 ist dauerhaft gesetzt, keine Taste
DUML_BUTTONS = {1: "m", 4: "trigger"}

# Ausrichtung Hoch-/Querformat: DUML 0x04/0x27, Byte 2 des Payloads.
# Bleibender Zustand, kein Tastenereignis - er ueberlebt sogar einen
# Programmneustart. Zuordnung am Geraet bestaetigt (0x10 = Hochformat).
ORIENTATION = {0x00: "horizontal", 0x10: "vertikal"}

# HID-Bitmaske im 2-Byte-Report
HID_BUTTONS = {5: "shutter", 6: "zoom_in", 7: "zoom_out"}

# Das Zoomrad ist KEIN Rastgeber mit Einzelimpulsen. Es sendet, solange man es
# dreht bzw. ausgelenkt haelt, alle ~15 ms erneut denselben Report (~67/s).
# Die Information steckt also in Richtung + Haltedauer, nicht in einer Anzahl.
# Gemessen: 599 Reports in einem Durchgang, Bloecke bis 4,5 s am Stueck.
ZOOM_TICK_HZ = 67.0     # beobachtete Reportrate, nur zur Einordnung

# Reindruecken des Zoomrads: DUML 0x04/0x69, kommt als Burst mehrerer
# identischer Frames - deshalb entprellt.
WHEEL_PUSH = (0x04, 0x69)
PUSH_DEBOUNCE = 0.35


@dataclass
class Event:
    """Ein Eingabe-Ereignis, unabhaengig vom Transportweg."""
    ts: float                    # Sekunden seit Start
    kind: str                    # joystick | button | zoom | battery | status
    name: str                    # z.B. "m", "trigger", "shutter", "in"
    value: object = None         # je nach kind
    source: str = ""             # "duml" oder "hid"

    def __str__(self) -> str:
        src = f"{self.source:4s}" if self.source else "    "
        if self.kind == "joystick":
            x, y = self.value
            return f"[{self.ts:8.3f}] {src} joystick   x={x:+6.3f}  y={y:+6.3f}"
        if self.kind == "button":
            return f"[{self.ts:8.3f}] {src} button     {self.name}"
        if self.kind == "zoom":
            return f"[{self.ts:8.3f}] {src} zoom       {self.name}"
        if self.kind == "battery":
            pct, charging = self.value
            lade = " (laedt)" if charging else ""
            return f"[{self.ts:8.3f}] {src} battery    {pct} %{lade}"
        return f"[{self.ts:8.3f}] {src} {self.kind:10s} {self.name} {self.value or ''}"


# ------------------------------------------------------------- DUML-Zerlegung

def split_frames(buf: bytes) -> list[bytes]:
    """Zerlegt einen Notification-Puffer in einzelne DUML-Frames."""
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


def normalize(raw: int) -> float:
    """Rohwert einer Achse auf -1.0 .. +1.0, mit Totzone."""
    if abs(raw) < AXIS_DEADZONE:
        return 0.0
    v = max(-AXIS_MAX, min(AXIS_MAX, raw)) / AXIS_MAX
    return round(v, 3)


# ------------------------------------------------------------------ HID-Teil

class HidReader:
    """Liest die HID-Consumer-Reports in einem eigenen Thread.

    Faellt still aus, wenn der Gimbal nicht gekoppelt ist - dann fehlen
    nur Zoomrad und Shutter, DUML laeuft weiter.
    """

    def __init__(self, push, owner) -> None:
        self.push = push
        self.owner = owner
        self.threads: list[threading.Thread] = []
        self.stop = threading.Event()
        self.open_paths: set[str] = set()

    @property
    def available(self) -> bool:
        return bool(self.open_paths)

    def poll(self, t0: float) -> list[str]:
        """Sucht HID-Collections und startet Leser fuer alle neuen.

        Muss wiederholt aufgerufen werden: Windows legt die HID-Schnittstelle
        erst an, wenn der Gimbal tatsaechlich verbunden ist. Beim Programm-
        start existiert sie also noch gar nicht.
        """
        try:
            import ctypes as ct
            from ctypes import wintypes

            import hidwin
        except Exception as exc:  # noqa: BLE001
            return [f"HID nicht verfuegbar: {type(exc).__name__}: {exc}"]

        notes: list[str] = []
        paths = [p for p in hidwin.device_paths()
                 if "1812" in p and p not in self.open_paths]
        if not paths:
            return notes

        GENERIC_READ = 0x80000000
        SHARE = 1 | 2
        OPEN_EXISTING = 3
        INVALID = ct.c_void_p(-1).value

        k32 = hidwin.kernel32
        k32.ReadFile.restype = wintypes.BOOL
        k32.ReadFile.argtypes = [wintypes.HANDLE, ct.c_void_p, wintypes.DWORD,
                                 ct.POINTER(wintypes.DWORD), ct.c_void_p]

        def worker(path: str) -> None:
            handle = k32.CreateFileW(path, GENERIC_READ, SHARE, None,
                                     OPEN_EXISTING, 0, None)
            if handle in (INVALID, -1, None):
                return
            buf = ct.create_string_buffer(2)
            got = wintypes.DWORD(0)
            prev = 0
            try:
                while not self.stop.is_set():
                    if not k32.ReadFile(wintypes.HANDLE(handle), buf, 2,
                                        ct.byref(got), None):
                        return
                    if got.value < 2:
                        continue
                    mask = buf.raw[1]
                    rising = mask & ~prev
                    prev = mask
                    ts = time.time() - t0

                    # Shutter bleibt eine Flanke - das ist eine echte Taste.
                    if rising & (1 << 5):
                        self.push(Event(ts, "button", "shutter", source="hid"))

                    # Zoomrad: Richtung aus dem aktuellen Stand, nicht aus der
                    # Flanke. Der Report wiederholt sich beim Drehen staendig,
                    # Flanken wuerden die ganze Bewegung auf einen Impuls
                    # zusammenfallen lassen.
                    if mask & (1 << 6):
                        direction = 1
                    elif mask & (1 << 7):
                        direction = -1
                    else:
                        direction = 0

                    if direction != 0:
                        self.owner._zoom_ticks += 1
                    if direction != self.owner._zoom_dir:
                        if direction != 0:
                            self.owner._zoom_since = time.time()
                            self.owner._zoom_ticks = 1
                            name = "in" if direction > 0 else "out"
                        else:
                            # echte verstrichene Zeit, nicht aus der Tickzahl
                            # geschaetzt - die Reportrate schwankt
                            held = time.time() - self.owner._zoom_since
                            name = "stop"
                        self.owner._zoom_dir = direction
                        self.push(Event(
                            ts, "zoom", name,
                            None if direction else round(held, 3),
                            "hid"))
            finally:
                k32.CloseHandle(wintypes.HANDLE(handle))

        for path in paths:
            th = threading.Thread(target=worker, args=(path,), daemon=True)
            th.start()
            self.threads.append(th)
            self.open_paths.add(path)
        notes.append(f"HID: {len(paths)} Collection(s) offen "
                     f"(Zoomrad, Shutter)")
        return notes

    def close(self) -> None:
        self.stop.set()


# --------------------------------------------------------------------- OM6

class OM6:
    def __init__(self, address: str | None = None,
                 allow_send: bool = False) -> None:
        # Ohne Adresse wird der Gimbal gesucht (Name, Service-UUID,
        # Herstellerdaten). Siehe bleutil.discover.
        self.address = address
        # Senden ist bewusst abschaltbar und standardmaessig AUS. Ohne diesen
        # Schalter schreibt diese Klasse nie etwas an den Gimbal.
        self.allow_send = allow_send
        self.queue: asyncio.Queue[Event] = asyncio.Queue()
        self.t0 = 0.0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._hid: HidReader | None = None
        # letzter Zustand, um nur Aenderungen zu melden
        self._axes = (0.0, 0.0)
        self._flags = 0x01
        self._battery = None
        self._orientation = None
        self._zoom_dir = 0          # -1 raus, 0 still, +1 rein
        self._zoom_since = 0.0
        self._zoom_ticks = 0
        self._last_push = 0.0
        self._client = None         # nur gesetzt, solange verbunden
        self._seq = 0

    @property
    def axes(self) -> tuple[float, float]:
        """Aktuelle Joystick-Stellung (x, y), jeweils -1.0 .. +1.0.

        Der Event-Strom meldet nur Aenderungen. Wer stattdessen pollen will
        (Spiel-Loop, Kamerafahrt), liest hier den letzten Stand.
        """
        return self._axes

    def send_speed(self, yaw_dps: float, pitch_dps: float,
                   seconds: float = 0.2) -> bool:
        """Dreht den Gimbal mit dieser Geschwindigkeit. SCHREIBT an FFF5.

        Aus einem fremden Thread sicher aufrufbar. Liefert False, wenn nicht
        verbunden oder Senden nicht freigeschaltet ist (allow_send=False).

        Das Kommando 0x04/0x0C stammt aus lochan28/om7-tracker und ist dort
        fuer den OM 7 belegt - fuer den OM 6 nicht verifiziert.
        """
        if not self.allow_send:
            return False
        client, loop = self._client, self._loop
        if client is None or loop is None:
            return False
        import control
        self._seq = (self._seq + 1) & 0xFFFF
        frame = control.speed(yaw_dps, pitch_dps, seconds=seconds,
                              seq=self._seq)
        try:
            asyncio.run_coroutine_threadsafe(
                client.write_gatt_char(FFF5, frame, response=False), loop)
        except Exception:
            return False
        return True

    @property
    def zoom(self) -> tuple[int, float]:
        """(Richtung, Sekunden) - Richtung -1/0/+1, Dauer der aktuellen Drehung.

        Solange gedreht wird, waechst die Dauer. Wer eine Zoomgeschwindigkeit
        braucht, nimmt die Richtung; wer eine Strecke braucht, integriert die
        Dauer. Einzelne "Impulse" gibt es nicht - siehe ZOOM_TICK_HZ.
        """
        if self._zoom_dir == 0:
            return (0, 0.0)
        return (self._zoom_dir, time.time() - self._zoom_since)

    @property
    def orientation(self):
        """Ausrichtung: horizontal, vertikal, oder None vor dem ersten Frame."""
        return self._orientation

    @property
    def battery(self):
        """(Prozent, laedt) oder None, solange nichts empfangen wurde."""
        return self._battery

    # --- aus dem HID-Thread aufgerufen
    def _push_threadsafe(self, ev: Event) -> None:
        loop = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(self.queue.put_nowait, ev)

    def _on_duml(self, data: bytes) -> None:
        now = time.time() - self.t0
        for frame in split_frames(data):
            cmd_set, cmd = frame[9], frame[10]
            payload = frame[11:-2]

            if (cmd_set, cmd) == (0x04, 0x57) and len(payload) >= 5:
                x = normalize(int.from_bytes(payload[0:2], "little", signed=True))
                y = normalize(int.from_bytes(payload[2:4], "little", signed=True))
                if (x, y) != self._axes:
                    self._axes = (x, y)
                    self.queue.put_nowait(
                        Event(now, "joystick", "xy", (x, y), "duml"))

                flags = payload[4]
                rising = flags & ~self._flags      # Flanke, kein Haltezustand
                self._flags = flags
                for bit, name in DUML_BUTTONS.items():
                    if rising & (1 << bit):
                        self.queue.put_nowait(
                            Event(now, "button", name, source="duml"))

            elif (cmd_set, cmd) == WHEEL_PUSH:
                # Burst aus mehreren gleichen Frames -> nur den ersten melden
                if now - self._last_push > PUSH_DEBOUNCE:
                    self._last_push = now
                    self.queue.put_nowait(
                        Event(now, "button", "wheel_push", source="duml"))

            elif (cmd_set, cmd) == (0x04, 0x27) and len(payload) >= 3:
                raw = payload[2]
                name = ORIENTATION.get(raw, f"unbekannt(0x{raw:02X})")
                if name != self._orientation:
                    self._orientation = name
                    self.queue.put_nowait(
                        Event(now, "orientation", name, raw, "duml"))

            elif (cmd_set, cmd) == (0x05, 0x06) and len(payload) >= 40:
                state = (payload[0], payload[39] == 1)
                if state != self._battery:
                    self._battery = state
                    self.queue.put_nowait(
                        Event(now, "battery", "level", state, "duml"))

    async def events(self):
        """Async-Generator ueber alle Eingabe-Events."""
        from bleak import BleakClient

        import bleutil

        self._loop = asyncio.get_running_loop()
        self.t0 = time.time()

        yield Event(0.0, "status", "searching",
                    f"Suche {self.address} ..." if self.address
                    else "Suche OM 6 in Reichweite ...")
        notes: list[str] = []
        device, how = await bleutil.resolve(self.address, 10.0, notes.append)
        for n in notes:
            yield Event(time.time() - self.t0, "status", "searching", n)
        if device is None:
            yield Event(time.time() - self.t0, "status", "not_found", how)
            return
        # Gefundene Adresse merken, damit Anzeige und Wiederverbindung sie
        # kennen.
        self.address = device.address
        yield Event(time.time() - self.t0, "status", "found", how)

        disconnected = asyncio.Event()

        def on_disconnect(_c) -> None:
            self._loop.call_soon_threadsafe(disconnected.set)

        self._hid = HidReader(self._push_threadsafe, self)

        try:
            try:
                client_cm = BleakClient(device, services=[FFF0], timeout=30.0,
                                        disconnected_callback=on_disconnect)
                await client_cm.__aenter__()
            except Exception as exc:  # noqa: BLE001
                # Haeufigster Fall: Gimbal aus oder zugeklappt.
                yield Event(time.time() - self.t0, "status", "not_found",
                            f"Verbindung nicht moeglich ({type(exc).__name__}) "
                            f"- Gimbal an und aufgeklappt?")
                return

            client = client_cm
            self._client = client
            try:
                await client.start_notify(
                    FFF4, lambda _c, d: self._on_duml(bytes(d)))
                yield Event(time.time() - self.t0, "status", "ready",
                            f"DUML verbunden, MTU {client.mtu_size}")

                # HID erst JETZT suchen: Windows legt die HID-Schnittstelle
                # erst an, wenn der Gimbal verbunden ist. Danach noch eine
                # Weile nachpollen, das kann ein paar Sekunden dauern.
                next_poll = 0.0
                warned = False

                while not disconnected.is_set():
                    now = time.time() - self.t0
                    if not self._hid.available and now >= next_poll:
                        for note in self._hid.poll(self.t0):
                            yield Event(now, "status", "hid", note)
                        next_poll = now + 2.0
                        if not self._hid.available and now > 15.0 and not warned:
                            warned = True
                            yield Event(
                                now, "status", "hid",
                                "HID: keine Collection gefunden - gekoppelt? "
                                "(python pair.py <adresse>)  "
                                "Zoomrad und Shutter fehlen.")
                    try:
                        ev = await asyncio.wait_for(self.queue.get(), timeout=0.5)
                    except asyncio.TimeoutError:
                        continue
                    yield ev

                yield Event(time.time() - self.t0, "status", "disconnected",
                            "BLE-Verbindung verloren")
            finally:
                self._client = None
                try:
                    await client.stop_notify(FFF4)
                except Exception:
                    pass
                try:
                    await client.__aexit__(None, None, None)
                except Exception:
                    pass
        finally:
            if self._hid:
                self._hid.close()


# --------------------------------------------------------------------- Demo

async def demo(address: str | None = None) -> None:
    print("OM6 - vereinheitlichte Eingabe-Events")
    print("Joystick, M-Taste, Trigger ueber DUML; Zoomrad und Shutter ueber HID.")
    print("Beenden mit Ctrl-C.")
    print("=" * 70)

    counts: dict[str, int] = {}
    async for ev in OM6(address).events():
        if ev.kind == "status":
            print(f"  * {ev.value}")
            continue
        key = f"{ev.kind}/{ev.name}" if ev.kind != "joystick" else "joystick"
        counts[key] = counts.get(key, 0) + 1
        print(ev)

    print("=" * 70)
    print("Zusammenfassung:")
    for key, n in sorted(counts.items()):
        print(f"  {key:<18} {n}")


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    # Ohne Argument wird gesucht; eine Adresse geht weiterhin.
    address = args[0] if args else None
    try:
        asyncio.run(demo(address))
    except KeyboardInterrupt:
        print("\nBeendet.")


if __name__ == "__main__":
    main()
