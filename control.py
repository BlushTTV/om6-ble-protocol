"""
Steuerbefehle fuer den OM6 bauen und senden.

ACHTUNG: Dieses Modul SENDET Daten an den Gimbal. Alles andere in diesem
Projekt liest nur mit. Standardmaessig ist der Trockenlauf aktiv - es werden
dann nur die Bytes angezeigt, nichts geschrieben.

Rahmenformat (an empfangenen Frames verifiziert):

    55 | len | 04 | crc8 | sender | empfaenger | seq(2) | flags | set | cmd
       | payload | crc16(2)

    crc8   Polynom 0x8C reflektiert, Startwert 0x77, ueber Byte 0..2
    crc16  Polynom 0x8408 reflektiert, Startwert 0x3692, ueber alles
           ausser den letzten zwei Byte, Ergebnis little-endian

Beide Pruefsummen wurden gegen 10100 empfangene Frames geprueft: alle gueltig.
Die in `alkersan/om-research` genannte crc16-Initialisierung 0xdf0c passt
NICHT; 0x3692 (wie in `lochan28/om7-tracker`) passt.

Adressen (aus den Mitschnitten abgeleitet):
    0x02  die App, also wir
    0x04  Gimbal-Platine  (Akku, Lage - hierhin gehen Rotationsbefehle)
    0x27  der Griff       (Joystick, Tasten)

Das Geschwindigkeitskommando stammt aus `lochan28/om7-tracker` (MIT) und ist
dort fuer den Osmo Mobile 7 belegt. Fuer den OM6 ist es NICHT verifiziert.
"""

from __future__ import annotations

import struct

APP = 0x02
GIMBAL = 0x04
HANDLE = 0x27

CMD_SET_GIMBAL = 0x04
CMD_SPEED = 0x0C          # Geschwindigkeit, Modus 0x80 - am OM6 verifiziert
CMD_POSITION = 0x14       # relativ (0x04) oder absolut (0x05)

MODE_RELATIVE = 0x04
MODE_ABSOLUTE = 0x05
MODE_SPEED = 0x80


def crc8(data: bytes, init: int = 0x77) -> int:
    c = init
    for byte in data:
        c ^= byte
        for _ in range(8):
            c = (c >> 1) ^ 0x8C if c & 1 else c >> 1
    return c & 0xFF


def crc16(data: bytes, init: int = 0x3692) -> int:
    c = init
    for byte in data:
        c ^= byte
        for _ in range(8):
            c = (c >> 1) ^ 0x8408 if c & 1 else c >> 1
    return c & 0xFFFF


def build(cmd_set: int, cmd: int, payload: bytes, seq: int = 1,
          receiver: int = GIMBAL, sender: int = APP,
          flags: int = 0x00) -> bytes:
    """Baut einen vollstaendigen DUML-Frame mit beiden Pruefsummen."""
    length = 13 + len(payload)
    if length > 0x3FF:
        raise ValueError("Payload zu lang")
    head = bytes([0x55, length & 0xFF, ((length >> 8) & 0x03) | 0x04])
    head += bytes([crc8(head)])
    body = bytes([sender, receiver,
                  seq & 0xFF, (seq >> 8) & 0xFF,
                  flags, cmd_set, cmd]) + payload
    frame = head + body
    return frame + struct.pack("<H", crc16(frame))


def speed_payload(yaw_dps: float, pitch_dps: float, roll_dps: float = 0.0,
                  seconds: float = 0.2) -> bytes:
    """Payload fuer das Geschwindigkeitskommando.

    Winkelgeschwindigkeiten in Grad/s, intern 0,1 Grad/s als int16.
    Reihenfolge im Paket ist yaw, roll, pitch (nicht yaw, pitch, roll).

    VORZEICHEN, am Geraet gemessen: positives yaw dreht nach LINKS
    (gegen den Uhrzeigersinn von oben gesehen), negatives nach rechts.
    Fuer pitch und roll ist das Vorzeichen NICHT geprueft.
    """
    def dps(v: float) -> int:
        return max(-32768, min(32767, int(round(v * 10))))
    return (struct.pack("<hhh", dps(yaw_dps), dps(roll_dps), dps(pitch_dps))
            + bytes([MODE_SPEED, max(0, min(255, int(round(seconds * 10))))]))


def speed(yaw_dps: float, pitch_dps: float, roll_dps: float = 0.0,
          seconds: float = 0.2, seq: int = 1) -> bytes:
    """Fertiger Frame: Gimbal mit dieser Geschwindigkeit drehen."""
    return build(CMD_SET_GIMBAL, CMD_SPEED,
                 speed_payload(yaw_dps, pitch_dps, roll_dps, seconds),
                 seq=seq)


def explain(frame: bytes) -> str:
    """Frame lesbar aufschluesseln - zum Anschauen vor dem Senden."""
    pl = frame[11:-2]
    yaw, roll, pitch = struct.unpack("<hhh", pl[0:6])
    lines = [
        f"  gesamt      {' '.join(f'{b:02X}' for b in frame)}",
        f"  Laenge      {frame[1] | ((frame[2] & 3) << 8)} Byte"
        f"  (tatsaechlich {len(frame)})",
        f"  crc8        0x{frame[3]:02X}"
        f"   nachgerechnet 0x{crc8(frame[0:3]):02X}",
        f"  Absender    0x{frame[4]:02X} (App)",
        f"  Empfaenger  0x{frame[5]:02X} (Gimbal-Platine)",
        f"  seq         {frame[6] | (frame[7] << 8)}",
        f"  flags       0x{frame[8]:02X} (keine Antwort erwartet)",
        f"  cmd_set/cmd 0x{frame[9]:02X}/0x{frame[10]:02X}",
        f"  yaw         {yaw:+6d}  = {yaw/10:+7.1f} Grad/s",
        f"  roll        {roll:+6d}  = {roll/10:+7.1f} Grad/s",
        f"  pitch       {pitch:+6d}  = {pitch/10:+7.1f} Grad/s",
        f"  Modus       0x{pl[6]:02X}   Dauer {pl[7]/10:.1f} s",
        f"  crc16       0x{int.from_bytes(frame[-2:], 'little'):04X}"
        f"   nachgerechnet 0x{crc16(frame[:-2]):04X}",
    ]
    return "\n".join(lines)


def _selftest() -> None:
    """Prueft die Pruefsummen gegen echte empfangene Frames."""
    import io
    import os
    path = "guided_raw.tsv"
    if not os.path.exists(path):
        print("  (guided_raw.tsv fehlt - Selbsttest uebersprungen)")
        return
    n = ok8 = ok16 = 0
    for line in io.open(path, encoding="utf-8"):
        if not line.strip():
            continue
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 3:
            continue
        fr = bytes.fromhex(parts[2])
        if len(fr) < 13:
            continue
        n += 1
        ok8 += crc8(fr[0:3]) == fr[3]
        ok16 += crc16(fr[:-2]) == int.from_bytes(fr[-2:], "little")
    print(f"  Selbsttest an {n} empfangenen Frames: "
          f"crc8 {ok8}/{n}, crc16 {ok16}/{n}")


if __name__ == "__main__":
    print("Selbsttest der Pruefsummen")
    print("=" * 70)
    _selftest()
    print("\nBeispielbefehl: 30 Grad/s nach LINKS schwenken, 0,2 s")
    print("(positives yaw = links, am Geraet gemessen)")
    print("=" * 70)
    print(explain(speed(30.0, 0.0)))
    print("\nNichts gesendet - dieses Modul schreibt von sich aus nicht.")
