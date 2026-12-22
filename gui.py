"""
Kleine GUI fuer die Eingaben des DJI Osmo Mobile 6.

Zeigt live: Joystick-Stellung, Tastendruecke, Zoom-Impulse, Akku.
Nutzt om6.py als Bibliothek - die bleibt ohne GUI verwendbar.

Tkinter ist bei Python dabei, es muss nichts installiert werden.

Aufruf:  python gui.py [AA:BB:CC:DD:EE:FF]

Rein lesend. Es werden keine Kommandos an den Gimbal gesendet.
"""

from __future__ import annotations

import asyncio
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont

from om6 import OM6

# Keine feste Adresse mehr: ohne Argument wird der Gimbal gesucht.
# Eine Adresse als Argument geht weiterhin.
DEFAULT_ADDRESS = None

# Steuerung: Senden ist standardmaessig AUS und muss im Fenster eingeschaltet
# werden. Mit --steuern startet die Steuerflaeche freigeschaltet.
MAX_DPS = 60.0          # maximale Schwenkgeschwindigkeit in Grad/s
SEND_HZ = 25            # Wiederholrate der Geschwindigkeitskommandos

BG = "#1c1f24"
PANEL = "#262b32"
PANEL_HI = "#2f3540"
TEXT = "#e8eaed"
DIM = "#8b939e"
ACCENT = "#4da3ff"
ACTIVE = "#5ac37a"
DANGER = "#d06060"
WARN = "#e0a33e"
STICK = "#4da3ff"

FLASH_MS = 220          # wie lange ein Tastendruck aufleuchtet
PAD = 12


class App:
    def __init__(self, root: tk.Tk, address: str | None = None,
                 demo_mode: bool = False) -> None:
        # Demo: spielt einen Mitschnitt ab, ohne Geraet. Senden ist dann
        # ausgeschlossen, es gibt ja nichts zu senden.
        self.demo_mode = demo_mode
        self.root = root
        self.address = address
        self.queue: queue.Queue = queue.Queue()

        self.axes = (0.0, 0.0)
        self.flash: dict[str, float] = {}      # name -> Ablaufzeitpunkt
        self.counts: dict[str, int] = {}
        self.zoom_dir = 0                       # -1 raus, 0 still, +1 rein
        self.zoom_since = 0.0
        self.zoom_total = 0.0                   # Sekunden insgesamt gedreht
        self.zoom_moves = 0
        self.ctl = (0.0, 0.0)       # gewuenschte Geschwindigkeit, -1..+1
        self.ctl_keys: set[str] = set()
        self.send_on = False
        self.sent = 0
        self.om6 = None             # wird vom Worker gesetzt
        self._last_nonzero = False
        self._next_send = 0.0
        self.battery = None
        self.orientation = None
        self.hid_ok = False
        self.state_text = "Suche Gimbal ..."
        self.last_status = ""          # letzte echte Ursache, nicht ueberschreiben
        self.attempts = 0
        self.connected = False
        try:
            self.logfile = open("gui.log", "a", encoding="utf-8", newline="\n")
            self.logfile.write(f"\n=== Start {time.strftime('%Y-%m-%d %H:%M:%S')}"
                               f"  {address or 'Geraetesuche'} ===\n")
            self.logfile.flush()
        except Exception:
            self.logfile = None

        root.title("Osmo Mobile 6 — Eingaben")
        root.configure(bg=BG)
        root.minsize(560, 620)

        self.f_big = tkfont.Font(family="Segoe UI", size=11)
        self.f_small = tkfont.Font(family="Segoe UI", size=9)
        self.f_mono = tkfont.Font(family="Consolas", size=9)
        self.f_val = tkfont.Font(family="Consolas", size=14, weight="bold")

        self._build()
        self._start_worker()
        self._tick()

    # ------------------------------------------------------------ Aufbau

    def _panel(self, parent, title: str) -> tk.Frame:
        outer = tk.Frame(parent, bg=PANEL, bd=0, highlightthickness=0)
        tk.Label(outer, text=title, bg=PANEL, fg=DIM, font=self.f_small,
                 anchor="w").pack(fill="x", padx=PAD, pady=(8, 0))
        inner = tk.Frame(outer, bg=PANEL)
        inner.pack(fill="both", expand=True, padx=PAD, pady=(2, 10))
        outer._inner = inner  # type: ignore[attr-defined]
        return outer

    def _build(self) -> None:
        # Kopfzeile
        head = tk.Frame(self.root, bg=BG)
        head.pack(fill="x", padx=PAD, pady=(PAD, 6))
        self.lbl_state = tk.Label(head, text=self.state_text, bg=BG, fg=WARN,
                                  font=self.f_big, anchor="w")
        self.lbl_state.pack(side="left")
        self.lbl_addr = tk.Label(head,
                                 text="DEMO — aufgezeichnete Daten"
                                 if self.demo_mode
                                 else (self.address or "suche ..."),
                                 bg=BG, fg=DIM,
                                 font=self.f_mono, anchor="e")
        self.lbl_addr.pack(side="right")

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=PAD)

        # --- Joystick
        p_stick = self._panel(body, "JOYSTICK  ·  DUML 0x04/0x57")
        p_stick.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=6)
        inner = p_stick._inner  # type: ignore[attr-defined]
        self.canvas = tk.Canvas(inner, width=210, height=210, bg=PANEL_HI,
                                highlightthickness=0)
        self.canvas.pack()
        self.lbl_xy = tk.Label(inner, text="x +0.000   y +0.000", bg=PANEL,
                               fg=TEXT, font=self.f_val)
        self.lbl_xy.pack(pady=(8, 0))
        self._draw_stick_base()

        # --- Tasten
        p_btn = self._panel(body, "TASTEN")
        p_btn.grid(row=0, column=1, sticky="nsew", padx=(6, 0), pady=6)
        inner = p_btn._inner  # type: ignore[attr-defined]
        self.btn_widgets: dict[str, tuple[tk.Frame, tk.Label, tk.Label]] = {}
        for name, label, src in (
            ("m", "M-Taste", "DUML Bit 1"),
            ("trigger", "Trigger", "DUML Bit 4"),
            ("shutter", "Shutter (rot)", "HID Bit 5"),
            ("wheel_push", "Zoomrad druecken", "DUML 0x04/0x69"),
        ):
            row = tk.Frame(inner, bg=PANEL_HI, height=54)
            row.pack(fill="x", pady=3)
            row.pack_propagate(False)
            l1 = tk.Label(row, text=label, bg=PANEL_HI, fg=TEXT,
                          font=self.f_big, anchor="w")
            l1.place(x=10, y=8)
            tk.Label(row, text=src, bg=PANEL_HI, fg=DIM,
                     font=self.f_small, anchor="w").place(x=10, y=30)
            l2 = tk.Label(row, text="0", bg=PANEL_HI, fg=DIM,
                          font=self.f_val, anchor="e")
            l2.place(relx=1.0, x=-10, y=14, anchor="ne")
            self.btn_widgets[name] = (row, l1, l2)

        # --- Zoom
        p_zoom = self._panel(body, "ZOOMRAD  ·  HID Consumer Control")
        p_zoom.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=6)
        inner = p_zoom._inner  # type: ignore[attr-defined]
        self.zoom_canvas = tk.Canvas(inner, height=62, bg=PANEL_HI,
                                     highlightthickness=0)
        self.zoom_canvas.pack(fill="x")
        self.lbl_rate = tk.Label(inner, text="still", bg=PANEL, fg=DIM,
                                 font=self.f_small, anchor="w")
        self.lbl_rate.pack(fill="x", pady=(6, 0))

        # --- Akku + Log
        p_or = self._panel(body, "AUSRICHTUNG  ·  DUML 0x04/0x27 Byte 2")
        p_or.grid(row=2, column=0, sticky="nsew", padx=(0, 6), pady=6)
        inner = p_or._inner  # type: ignore[attr-defined]
        self.or_canvas = tk.Canvas(inner, height=56, bg=PANEL_HI,
                                   highlightthickness=0)
        self.or_canvas.pack(fill="x")
        self.lbl_or = tk.Label(inner, text="— noch kein Wert", bg=PANEL,
                               fg=DIM, font=self.f_small, anchor="w")
        self.lbl_or.pack(fill="x", pady=(4, 0))

        p_bat = self._panel(body, "AKKU  ·  DUML 0x05/0x06")
        p_bat.grid(row=2, column=1, sticky="nsew", padx=(6, 0), pady=6)
        inner = p_bat._inner  # type: ignore[attr-defined]
        self.bat_canvas = tk.Canvas(inner, height=22, bg=PANEL_HI,
                                    highlightthickness=0)
        self.bat_canvas.pack(fill="x")
        self.lbl_bat = tk.Label(inner, text="—", bg=PANEL, fg=DIM,
                                font=self.f_small, anchor="w")
        self.lbl_bat.pack(fill="x", pady=(4, 0))

        p_ctl = self._panel(body, "STEUERUNG  ·  schreibt an FFF5")
        p_ctl.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=6)
        inner = p_ctl._inner  # type: ignore[attr-defined]
        top = tk.Frame(inner, bg=PANEL)
        top.pack(fill="x")
        self.btn_send = tk.Button(
            top, text="Senden: AUS", font=self.f_big, bd=0,
            bg=PANEL_HI, fg=TEXT, activebackground=PANEL_HI,
            activeforeground=TEXT, padx=14, pady=6,
            command=self._toggle_send)
        self.btn_send.pack(side="left")
        self.lbl_ctl = tk.Label(top, text="aus — es wird nichts gesendet",
                                bg=PANEL, fg=DIM, font=self.f_small,
                                anchor="w")
        self.lbl_ctl.pack(side="left", padx=12)
        self.ctl_canvas = tk.Canvas(inner, width=150, height=150, bg=PANEL_HI,
                                    highlightthickness=0, cursor="crosshair")
        self.ctl_canvas.pack(pady=(8, 0))
        self.ctl_canvas.bind("<B1-Motion>", self._ctl_drag)
        self.ctl_canvas.bind("<Button-1>", self._ctl_drag)
        self.ctl_canvas.bind("<ButtonRelease-1>", self._ctl_release)
        tk.Label(inner, text="Ziehen mit der Maus, oder Pfeiltasten — "
                 "loslassen stoppt.", bg=PANEL, fg=DIM,
                 font=self.f_small).pack(pady=(4, 0))

        self.root.bind("<KeyPress>", self._ctl_key_down)
        self.root.bind("<KeyRelease>", self._ctl_key_up)

        p_log = self._panel(body, "EREIGNISSE")
        p_log.grid(row=4, column=0, columnspan=2, sticky="nsew", pady=6)
        inner = p_log._inner  # type: ignore[attr-defined]
        self.log = tk.Text(inner, height=8, bg=PANEL_HI, fg=TEXT,
                           font=self.f_mono, bd=0, highlightthickness=0,
                           wrap="none", state="disabled")
        self.log.pack(fill="both", expand=True)

        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(4, weight=1)

        tk.Label(self.root, text="Nur lesend — es werden keine Kommandos "
                 "an den Gimbal gesendet.", bg=BG, fg=DIM,
                 font=self.f_small).pack(pady=(0, 8))

    def _toggle_send(self) -> None:
        if self.demo_mode:
            self.lbl_ctl.configure(text="Demo-Modus — kein Geraet zum Senden",
                                   fg=WARN)
            return
        if not self.send_on and (self.om6 is None or not self.connected):
            self.lbl_ctl.configure(text="nicht verbunden", fg=WARN)
            return
        self.send_on = not self.send_on
        if self.om6 is not None:
            self.om6.allow_send = self.send_on
        if not self.send_on:
            self.ctl = (0.0, 0.0)
            self.ctl_keys.clear()
        self.btn_send.configure(
            text="Senden: AN" if self.send_on else "Senden: AUS",
            bg=DANGER if self.send_on else PANEL_HI,
            fg="#2a0f0f" if self.send_on else TEXT)
        self._append_log("--- Senden " + ("EIN" if self.send_on else "AUS")
                         + "geschaltet ---")

    def _ctl_drag(self, ev) -> None:
        w = max(2, self.ctl_canvas.winfo_width())
        h = max(2, self.ctl_canvas.winfo_height())
        x = max(-1.0, min(1.0, (ev.x - w / 2) / (w / 2 - 12)))
        y = max(-1.0, min(1.0, -(ev.y - h / 2) / (h / 2 - 12)))
        self.ctl = (x, y)

    def _ctl_release(self, _ev) -> None:
        self.ctl = (0.0, 0.0)

    def _ctl_key_down(self, ev) -> None:
        if ev.keysym in ("Left", "Right", "Up", "Down"):
            self.ctl_keys.add(ev.keysym)
            self._ctl_from_keys()

    def _ctl_key_up(self, ev) -> None:
        self.ctl_keys.discard(ev.keysym)
        self._ctl_from_keys()

    def _ctl_from_keys(self) -> None:
        x = (("Right" in self.ctl_keys) - ("Left" in self.ctl_keys))
        y = (("Up" in self.ctl_keys) - ("Down" in self.ctl_keys))
        if x or y:
            self.ctl = (float(x), float(y))
        elif not self.ctl_keys:
            self.ctl = (0.0, 0.0)

    def _send_tick(self) -> None:
        """Schickt die gewuenschte Geschwindigkeit, 25x pro Sekunde."""
        if not self.send_on or self.om6 is None:
            return
        x, y = self.ctl
        if x == 0.0 and y == 0.0:
            if self._last_nonzero:
                self._last_nonzero = False
                self.om6.send_speed(0.0, 0.0)      # einmal anhalten
            return
        self._last_nonzero = True
        # Am Geraet gemessen: positives yaw dreht nach LINKS. Damit Ziehen
        # nach rechts auch nach rechts schwenkt, wird yaw negiert.
        if self.om6.send_speed(-x * MAX_DPS, y * MAX_DPS):
            self.sent += 1

    def _draw_stick_base(self) -> None:
        c = self.canvas
        c.delete("base")
        w = h = 210
        cx, cy, r = w / 2, h / 2, 88
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#3b434f",
                      width=1, tags="base")
        c.create_oval(cx - r / 2, cy - r / 2, cx + r / 2, cy + r / 2,
                      outline="#333b46", width=1, tags="base")
        c.create_line(cx - r, cy, cx + r, cy, fill="#333b46", tags="base")
        c.create_line(cx, cy - r, cx, cy + r, fill="#333b46", tags="base")
        self._stick_geom = (cx, cy, r)

    # --------------------------------------------------- Hintergrund-Thread

    def _start_worker(self) -> None:
        def run() -> None:
            async def pump() -> None:
                if self.demo_mode:
                    import demo
                    # Die Demo speist HID-Ereignisse ein, also gilt der
                    # HID-Kanal als vorhanden - sonst zeigt der
                    # Shutter-Zaehler einen Strich.
                    self.hid_ok = True
                    async for ev in demo.events():
                        self.queue.put(ev)
                    return
                while True:
                    dev = OM6(self.address, allow_send=self.send_on)
                    self.om6 = dev
                    async for ev in dev.events():
                        self.queue.put(ev)
                    # Verbindung weg -> nach kurzer Pause neu versuchen
                    self.queue.put(("retry",))
                    await asyncio.sleep(3.0)

            try:
                asyncio.run(pump())
            except Exception as exc:  # noqa: BLE001
                import traceback
                self.queue.put(("error", f"{type(exc).__name__}: {exc}"))
                self.queue.put(("trace", traceback.format_exc()))

        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------- Updates

    def _append_log(self, line: str) -> None:
        if self.logfile:
            try:
                self.logfile.write(line + "\n")
                self.logfile.flush()
            except Exception:
                pass
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        # auf die letzten 200 Zeilen begrenzen
        if int(self.log.index("end-1c").split(".")[0]) > 200:
            self.log.delete("1.0", "2.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _handle(self, ev) -> None:
        if isinstance(ev, tuple):
            if ev[0] == "retry":
                self.attempts += 1
                if self.last_status == "not_found":
                    # haeufigster Fall: Gimbal schlaeft. Nicht als
                    # "Verbindung verloren" ausgeben, das waere irrefuehrend.
                    self.state_text = (f"Gimbal nicht gefunden — aufklappen "
                                       f"(Versuch {self.attempts})")
                elif self.connected:
                    self.state_text = (f"Verbindung verloren — neuer Versuch "
                                       f"({self.attempts})")
                else:
                    self.state_text = f"Kein Kontakt (Versuch {self.attempts})"
                self.connected = False
                self.hid_ok = False
                self.lbl_state.configure(fg=WARN)
                self._append_log(f"--- Versuch {self.attempts} ---")
            elif ev[0] == "trace":
                for line in str(ev[1]).rstrip().splitlines():
                    self._append_log("    " + line)
            else:
                self.state_text = ev[1]
                self.lbl_state.configure(fg=WARN)
                self._append_log(f"FEHLER {ev[1]}")
            return

        if ev.kind == "status":
            self.last_status = ev.name
            if ev.name == "ready":
                self.state_text = "Verbunden"
                self.connected = True
                self.attempts = 0
                self.lbl_state.configure(fg=ACTIVE)
            elif ev.name == "searching":
                self.state_text = "Suche Gimbal ..."
                self.lbl_state.configure(fg=DIM)
            elif ev.name == "not_found":
                self.state_text = "Gimbal nicht gefunden — aufklappen"
                self.lbl_state.configure(fg=WARN)
            elif ev.name == "disconnected":
                self.state_text = "Verbindung verloren"
                self.lbl_state.configure(fg=WARN)
            elif ev.name == "step":
                # Demo: Name des gerade abgespielten Messschritts
                self.state_text = str(ev.value).replace("Schritt: ", "")
                self.lbl_state.configure(fg=ACCENT)
            elif ev.name == "hid":
                self.hid_ok = "offen" in str(ev.value)
            # Bei Geraetesuche steht die Adresse erst nach dem Fund fest.
            if (not self.demo_mode and self.om6 is not None
                    and getattr(self.om6, "address", None)):
                if self.address != self.om6.address:
                    self.address = self.om6.address
                    self.lbl_addr.configure(text=self.address)
            self._append_log(f"* {ev.value}")
            return

        if ev.kind == "joystick":
            self.axes = ev.value
            return

        if ev.kind == "button":
            self.flash[ev.name] = time.time() + FLASH_MS / 1000
            self.counts[ev.name] = self.counts.get(ev.name, 0) + 1
            self._append_log(f"[{ev.ts:8.3f}] {ev.source:4s} {ev.name}")
            return

        if ev.kind == "zoom":
            if ev.name == "stop":
                self.zoom_dir = 0
                if ev.value:
                    self.zoom_total += ev.value
                    self.zoom_moves += 1
                    self._append_log(f"[{ev.ts:8.3f}] {ev.source:4s} zoom stop "
                                     f"nach {ev.value:.2f} s")
            else:
                self.zoom_dir = 1 if ev.name == "in" else -1
                self.zoom_since = time.time()
                self._append_log(f"[{ev.ts:8.3f}] {ev.source:4s} zoom "
                                 f"{ev.name} beginnt")
            return

        if ev.kind == "orientation":
            self.orientation = ev.name
            self._append_log(f"[{ev.ts:8.3f}] {ev.source:4s} ausrichtung "
                             f"{ev.name} (0x{ev.value:02X})")
            return

        if ev.kind == "battery":
            self.battery = ev.value
            pct, charging = ev.value
            self._append_log(f"[{ev.ts:8.3f}] {ev.source:4s} battery {pct} %"
                             + (" (lädt)" if charging else ""))

    def _redraw(self) -> None:
        now = time.time()

        # Joystick
        cx, cy, r = self._stick_geom
        x, y = self.axes
        px, py = cx + x * r, cy - y * r      # y invertiert: oben = positiv
        self.canvas.delete("dot")
        self.canvas.create_line(cx, cy, px, py, fill="#3f6f9f", width=2,
                                tags="dot")
        col = STICK if (x or y) else "#56606e"
        self.canvas.create_oval(px - 11, py - 11, px + 11, py + 11,
                                fill=col, outline="", tags="dot")
        self.lbl_xy.configure(text=f"x {x:+.3f}   y {y:+.3f}",
                              fg=TEXT if (x or y) else DIM)

        # Tasten
        for name, (row, l1, l2) in self.btn_widgets.items():
            lit = self.flash.get(name, 0) > now
            bg = ACTIVE if lit else PANEL_HI
            fg = "#10240f" if lit else TEXT
            row.configure(bg=bg)
            l1.configure(bg=bg, fg=fg)
            l2.configure(bg=bg, fg=fg if lit else DIM,
                         text=str(self.counts.get(name, 0)))
            for child in row.winfo_children():
                if child not in (l1, l2):
                    child.configure(bg=bg, fg=fg if lit else DIM)
            if name == "shutter" and not self.hid_ok:
                l2.configure(text="—")

        # Zoomrad: Balken, der waehrend des Drehens aus der Mitte waechst
        c = self.zoom_canvas
        c.delete("all")
        w = max(2, c.winfo_width())
        cx, cy = w / 2, 31
        c.create_line(cx, 6, cx, 56, fill="#3b434f")
        c.create_text(14, cy, text="◀ RAUS", anchor="w", fill=DIM,
                      font=self.f_small)
        c.create_text(w - 14, cy, text="REIN ▶", anchor="e", fill=DIM,
                      font=self.f_small)
        if self.zoom_dir:
            held = now - self.zoom_since
            # bis 2 s auf die halbe Breite abgebildet, danach Anschlag
            frac = min(1.0, held / 2.0)
            span = (cx - 70) * frac
            x2 = cx + span * self.zoom_dir
            c.create_rectangle(min(cx, x2), 16, max(cx, x2), 46,
                               fill=ACCENT, outline="")
            richtung = "REIN" if self.zoom_dir > 0 else "RAUS"
            self.lbl_rate.configure(
                text=f"dreht {richtung} seit {held:.2f} s"
                     f"   ·   insgesamt {self.zoom_total:.1f} s "
                     f"in {self.zoom_moves} Bewegungen", fg=TEXT)
        else:
            extra = "" if self.hid_ok else "   (HID nicht verbunden)"
            self.lbl_rate.configure(
                text=f"still   ·   insgesamt {self.zoom_total:.1f} s "
                     f"in {self.zoom_moves} Bewegungen{extra}", fg=DIM)

        # Ausrichtung: Rechteck quer oder hoch
        c = self.or_canvas
        c.delete("all")
        w = max(1, c.winfo_width())
        cx, cy = w / 2, 28
        if self.orientation == "horizontal":
            c.create_rectangle(cx - 30, cy - 18, cx + 30, cy + 18,
                               outline=ACCENT, width=3)
            self.lbl_or.configure(text="QUERFORMAT (horizontal)", fg=TEXT)
        elif self.orientation == "vertikal":
            c.create_rectangle(cx - 18, cy - 24, cx + 18, cy + 24,
                               outline=ACCENT, width=3)
            self.lbl_or.configure(text="HOCHFORMAT (vertikal)", fg=TEXT)
        else:
            c.create_rectangle(cx - 30, cy - 18, cx + 30, cy + 18,
                               outline="#3b434f", width=2, dash=(4, 3))
            self.lbl_or.configure(text=self.orientation or "— noch kein Wert",
                                  fg=DIM)

        # Steuerflaeche
        c = self.ctl_canvas
        c.delete("all")
        w = max(2, c.winfo_width()); h = max(2, c.winfo_height())
        cx, cy, r = w / 2, h / 2, min(w, h) / 2 - 12
        ring = DANGER if self.send_on else "#3b434f"
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=ring, width=1)
        c.create_line(cx - r, cy, cx + r, cy, fill="#333b46")
        c.create_line(cx, cy - r, cx, cy + r, fill="#333b46")
        x, y = self.ctl
        px, py = cx + x * r, cy - y * r
        col = DANGER if (self.send_on and (x or y)) else "#56606e"
        c.create_oval(px - 9, py - 9, px + 9, py + 9, fill=col, outline="")
        if self.send_on:
            self.lbl_ctl.configure(
                text=f"AN — {'rechts' if x > 0 else 'links' if x < 0 else '—'}"
                     f" {abs(x) * MAX_DPS:.0f}°/s  ·  "
                     f"pitch {y * MAX_DPS:+.0f}°/s  ·  "
                     f"{self.sent} Kommandos gesendet", fg=DANGER)
        else:
            self.lbl_ctl.configure(text="aus — es wird nichts gesendet",
                                   fg=DIM)

        # Akku
        c = self.bat_canvas
        c.delete("all")
        w = max(1, c.winfo_width())
        if self.battery:
            pct, charging = self.battery
            c.create_rectangle(0, 0, w * pct / 100, 22,
                               fill=ACTIVE if not charging else WARN,
                               outline="")
            self.lbl_bat.configure(
                text=f"{pct} %" + (" · lädt" if charging else " · lädt nicht"),
                fg=TEXT)
        else:
            self.lbl_bat.configure(text="— noch kein Wert empfangen", fg=DIM)

        self.lbl_state.configure(text=self.state_text)

    def _tick(self) -> None:
        try:
            while True:
                self._handle(self.queue.get_nowait())
        except queue.Empty:
            pass
        self._redraw()
        now = time.time()
        if now >= self._next_send:
            self._next_send = now + 1.0 / SEND_HZ
            self._send_tick()
        self.root.after(33, self._tick)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    address = args[0] if args else DEFAULT_ADDRESS
    demo_mode = "--demo" in sys.argv
    root = tk.Tk()
    app = App(root, address, demo_mode=demo_mode)
    if "--steuern" in sys.argv and not demo_mode:
        app._toggle_send()
    root.mainloop()


if __name__ == "__main__":
    main()
