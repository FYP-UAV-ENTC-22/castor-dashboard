#!/usr/bin/env python3
"""Configure an MP SiK node. Usage: mp_config.py PORT NODEID NODECOUNT DEST [NETID=50]"""
import sys, time, serial
port, nid, cnt, dest = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
netid = int(sys.argv[5]) if len(sys.argv) > 5 else 50
s = serial.Serial(port, 57600, timeout=1); time.sleep(1.5); s.reset_input_buffer()
def at(c, w=0.8):
    s.reset_input_buffer(); s.write((c + "\r\n").encode()); time.sleep(w)
    return s.read(4000).decode(errors="replace").strip()
def enter():
    s.write(b"\r\n"); time.sleep(0.3)
    if "OK" in at("AT"): return          # already in command mode
    for _ in range(4):
        s.reset_input_buffer(); s.write(b"\r\n"); time.sleep(1.2); s.write(b"+++"); time.sleep(1.5); s.read(200)
        if "OK" in at("AT"): return
    sys.exit(f"{port}: cannot enter command mode")
enter()
cmds = [f"ATS18={cnt}", f"ATS15={nid}", f"ATS16={dest}", f"ATS3={netid}", "ATS6=1",
        "ATS4=20", "ATS2=64", "ATS1=57", "ATS14=0"]
for c in cmds:
    r = at(c)
    if "OK" not in r: at("ATO"); sys.exit(f"{port}: {c} -> {r!r}")
print(at("AT&W")); at("ATZ", 0.3); time.sleep(3)
enter()
print(at("ATI")); print(at("ATI5", 1.5)); at("ATO")
