#!/usr/bin/env python3
"""Wait for a radio to be (re)plugged on a hub port, spam '!' during its boot escape window, log output."""
import glob, os, sys, time, serial
hub = sys.argv[1] if len(sys.argv) > 1 else "3-2.3"
def find():
    for p in glob.glob("/dev/ttyUSB*"):
        if hub + ":" in os.path.realpath(f"/sys/class/tty/{os.path.basename(p)}/device"): return p
def mtime(p):
    try: return os.stat(p).st_mtime
    except Exception: return 0
start = time.time(); p0 = find(); t0 = mtime(p0) if p0 else 0
print(f"waiting for replug on hub port {hub} (current {p0})", flush=True)
while time.time() - start < 600:
    p = find()
    if p and mtime(p) > t0 + 0.5:
        break
    time.sleep(0.05)
else:
    sys.exit("timeout: no replug seen")
for _ in range(40):
    try: s = serial.Serial(p, 57600, timeout=0.02); break
    except Exception: time.sleep(0.05)
print("replug seen on", p, "- sending '!'", flush=True)
buf = b""; t = time.time()
while time.time() - t < 3.0:
    s.write(b"!"); buf += s.read(200)
while time.time() - t < 8.0:
    buf += s.read(500)
print("OUTPUT:", buf)
open(__import__("pathlib").Path(__file__).resolve().parent.parent / "backups/escape_watch.log", "ab").write(buf + b"\n----\n")
