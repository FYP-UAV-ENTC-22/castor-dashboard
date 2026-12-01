#!/usr/bin/env python3
"""Assign NODEID 1..N to drone radios in the order they are plugged in (new ttyUSB devices after start)."""
import glob, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
from mpat import Radio
N = int(sys.argv[1]) if len(sys.argv) > 1 else 3
start = time.time(); nxt = 1; done = set()
print(f"[{time.strftime('%H:%M:%S')}] waiting for drone radios to be plugged in, in order 1..{N}", flush=True)
while nxt <= N and time.time() - start < 1800:
    for p in sorted(glob.glob("/dev/ttyUSB*")):
        try: ct = os.stat(p).st_mtime
        except FileNotFoundError: continue
        key = (p, ct)
        if ct < start or key in done: continue
        done.add(key); time.sleep(3)
        try:
            r = Radio(p); r.drain(1)
            if not r.cmd_mode(): print(f"  {p}: no answer, skipped", flush=True); continue
            ati = r.at("ATI", 4).strip()
            if ati.startswith("[0]"): print(f"  {p}: this is the BASE ({ati}) - left alone", flush=True); r.online(); continue
            for c in ["ATS18=5", f"ATS15={nxt}", "ATS16=0", "ATS3=37", "ATS6=1"]:
                if "OK" not in r.at(c, 4): print(f"  {p}: {c} not confirmed", flush=True)
            r.at("AT&W", 4); r.s.write(b"ATZ\r"); r.drain(4); r.cmd_mode()
            got = r.at("ATI", 4).strip(); r.online()
            ok = got.startswith(f"[{nxt}]")
            print(f"[{time.strftime('%H:%M:%S')}] {p}: was {ati.split()[0]} -> now {got.split()[0] if got else '?'}  {'OK = drone ' + str(nxt) if ok else 'CHECK'}", flush=True)
            if ok: nxt += 1
        except Exception as e:
            print(f"  {p}: error {e}", flush=True)
    time.sleep(0.5)
print(f"[{time.strftime('%H:%M:%S')}] finished: assigned up to node {nxt-1}", flush=True)
