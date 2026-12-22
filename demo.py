"""
Demo-Modus: spielt einen aufgezeichneten Mitschnitt ab, ohne Gimbal.

Gedacht zum Anschauen, wenn man kein Osmo Mobile 6 hat. `gui.py --demo`
benutzt dieses Modul.

Was echt ist und was nicht - das ist hier wichtig:

* Der **DUML-Teil** stammt Frame fuer Frame aus `guided_raw.tsv`, einem
  echten Mitschnitt von 10100 Frames ueber 305 s. Joystick, M-Taste,
  Trigger, Akku und die Schrittbeschriftungen sind damit gemessene Daten,
  dekodiert vom selben Code wie am echten Geraet.

* Der **HID-Teil** (Zoomrad drehen, rote Taste) ist **nachgestellt**.
  Er steht nicht in dieser Datei, und zwar aus dem zentralen Grund dieses
  Projekts: Auf `FFF4` kommt davon nichts an. Waehrend der Schritte
  ZOOM-HOCH, ZOOM-RUNTER und SHUTTER bleibt das Flag-Byte auf `0x01` -
  genau das war der Befund, der zum HID-Kanal gefuehrt hat. Damit die
  Demo trotzdem alle Anzeigen zeigt, werden in diesen Schritten
  Zoom- und Shutter-Ereignisse eingespeist, deren Form aus der separaten
  HID-Messung stammt (siehe findings.md, Abschnitt 7).

  Die Demo sagt das im Protokoll an der Stelle auch an, damit niemand
  nachgestellte fuer gemessene Daten haelt.
"""

from __future__ import annotations

import asyncio
import io
import time
from pathlib import Path

import om6
from om6 import Event

CAPTURE = Path(__file__).with_name("guided_raw.tsv")

# Nachgestellte HID-Ereignisse je Schritt, abgeleitet aus der HID-Messung:
# Raddrehungen von 0,2 bis 1,3 s, Shutter als kurze Tastendruecke.
#   (Sekunden nach Schrittbeginn, Art, Name, Wert)
NACHGESTELLT: dict[str, list[tuple[float, str, str, object]]] = {
    "ZOOM-HOCH": [
        (1.0, "zoom", "in", None), (1.9, "zoom", "stop", 0.9),
        (3.2, "zoom", "in", None), (4.5, "zoom", "stop", 1.3),
        (6.0, "zoom", "in", None), (6.4, "zoom", "stop", 0.4),
    ],
    "ZOOM-RUNTER": [
        (1.2, "zoom", "out", None), (2.3, "zoom", "stop", 1.1),
        (3.6, "zoom", "out", None), (4.1, "zoom", "stop", 0.5),
        (5.4, "zoom", "out", None), (6.6, "zoom", "stop", 1.2),
    ],
    "SHUTTER": [
        (1.1, "button", "shutter", None), (2.6, "button", "shutter", None),
        (4.0, "button", "shutter", None), (5.3, "button", "shutter", None),
    ],
}

ANSAGE = {
    "ZOOM-HOCH": "ZOOM-HOCH: auf FFF4 passiert nichts - genau deshalb HID. "
                 "Die folgenden Zoom-Ereignisse sind nachgestellt.",
    "ZOOM-RUNTER": "ZOOM-RUNTER: ebenfalls nichts auf FFF4. "
                   "Zoom-Ereignisse nachgestellt.",
    "SHUTTER": "SHUTTER: nichts auf FFF4. Tastendruecke nachgestellt.",
}


def _laden() -> list[tuple[float, str, bytes]]:
    rows: list[tuple[float, str, bytes]] = []
    if not CAPTURE.exists():
        return rows
    for line in io.open(CAPTURE, encoding="utf-8"):
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 3:
            continue
        try:
            ts = float(parts[0])
            frame = bytes.fromhex(parts[2])
        except ValueError:
            continue
        if len(frame) >= 13:
            rows.append((ts, parts[1], frame))
    return rows


async def events(speed: float = 4.0, max_idle: float = 1.5,
                 ruhe_kuerzen: float = 2.5):
    """Spielt den Mitschnitt ab und liefert dieselben Events wie om6.OM6.

    speed     Beschleunigung; 4.0 macht aus 305 s etwa 75 s.
    max_idle  Laengere Pausen zwischen Frames werden hierauf gekuerzt.
    ruhe_kuerzen  Die Ruhephasen dauern im Mitschnitt je 10 s. Davon werden
              nur so viele Sekunden gezeigt - sonst wartet man ueber eine
              Minute, bis der Joystick drankommt, und der ist das
              Sehenswerteste.
    """
    rows = _laden()
    if not rows:
        yield Event(0.0, "status", "not_found",
                    f"Demo brauchte {CAPTURE.name}, die Datei fehlt")
        return

    # Derselbe Dekoder wie am echten Geraet - nur die Quelle ist anders.
    dec = om6.OM6()
    dec.t0 = time.time()
    begonnen = time.time()

    yield Event(0.0, "status", "found",
                f"DEMO: {len(rows)} aufgezeichnete Frames, "
                f"{speed:.0f}-fache Geschwindigkeit")
    yield Event(0.0, "status", "ready",
                "DEMO - kein Geraet verbunden, DUML aus Mitschnitt")

    schritt = None
    geplant: list[tuple[float, str, str, object]] = []
    vorige_ts = rows[0][0]

    phase_start: dict[str, float] = {}
    for ts, phase, frame in rows:
        # Totzeiten kuerzen. Zwei Sorten:
        #   RUHE-*   Ruhephasen, 10 s, zeigen nach ein paar Sekunden nichts
        #   _prep_*  Warten darauf, dass der Messende ENTER drueckt -
        #            _prep_SHUTTER allein sind 46 s Leerlauf
        phase_start.setdefault(phase, ts)
        verstrichen = ts - phase_start[phase]
        if phase.startswith("RUHE") and verstrichen > ruhe_kuerzen:
            continue
        if phase.startswith("_prep") and verstrichen > 0.8:
            continue

        pause = min(max(ts - vorige_ts, 0.0), max_idle) / speed
        vorige_ts = ts
        if pause > 0.002:
            await asyncio.sleep(pause)

        now = time.time() - begonnen

        # Schrittwechsel anzeigen; Vorbereitungsphasen auslassen
        if phase != schritt and not phase.startswith("_prep"):
            schritt = phase
            yield Event(now, "status", "step", f"Schritt: {phase}")
            if phase in ANSAGE:
                yield Event(now, "status", "step", ANSAGE[phase])
            # An der MITSCHNITT-Zeit festmachen, nicht an der Wanduhr:
            # sonst sind sie bei beschleunigter Wiedergabe nie faellig,
            # weil der Schritt schon vorbei ist.
            geplant = [(ts + t, k, n, v)
                       for t, k, n, v in NACHGESTELLT.get(phase, [])]

        # faellige nachgestellte HID-Ereignisse
        while geplant and geplant[0][0] <= ts:
            _, kind, name, value = geplant.pop(0)
            yield Event(now, kind, name, value, "hid")

        # echte DUML-Frames durch den echten Dekoder
        dec._on_duml(frame)
        while not dec.queue.empty():
            ev = dec.queue.get_nowait()
            yield Event(now, ev.kind, ev.name, ev.value, ev.source)

    yield Event(time.time() - begonnen, "status", "disconnected",
                "DEMO zu Ende")


async def _main() -> None:
    import sys
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    print("Demo-Abspielung, ohne Gimbal. Ctrl-C beendet.")
    print("=" * 70)
    async for ev in events():
        print(ev)


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        print("\nBeendet.")
