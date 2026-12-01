#!/usr/bin/env python3
"""Back up a SiK radio's identity + parameters before any flashing.
Usage: backup_radio.py /dev/ttyUSB0 [baud=57600] [label]
Writes backups/<label>_<date>.txt. Read-only: never writes params."""
import sys, time, serial, datetime, pathlib

def at(s, cmd, wait=0.6):
    s.reset_input_buffer(); s.write((cmd + "\r\n").encode()); time.sleep(wait)
    return s.read(s.in_waiting or 1).decode(errors="replace").replace(cmd, "", 1).strip()

port = sys.argv[1]; baud = int(sys.argv[2]) if len(sys.argv) > 2 else 57600
label = sys.argv[3] if len(sys.argv) > 3 else port.split("/")[-1]
s = serial.Serial(port, baud, timeout=1)
time.sleep(1.2); s.reset_input_buffer(); s.write(b"+++"); time.sleep(1.5)
if b"OK" not in s.read(s.in_waiting or 1):
    sys.exit(f"{port}: no OK after +++ (wrong baud? QGC holding port?)")
out = []
for cmd, what in [("ATI", "banner"), ("ATI2", "board type"), ("ATI3", "board freq"),
                  ("ATI4", "bootloader ver"), ("ATI5", "params"), ("ATI7", "rssi")]:
    out.append(f"## {cmd} ({what})\n{at(s, cmd, 1.0 if cmd == 'ATI5' else 0.6)}\n")
at(s, "ATO")
s.close()
f = pathlib.Path(__file__).resolve().parent.parent / "backups" / f"{label}_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt"
f.write_text(f"# backup of {port} @ {baud}\n" + "\n".join(out))
print(f.read_text()); print(f"saved -> {f}")
