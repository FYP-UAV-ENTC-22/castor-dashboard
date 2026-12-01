#!/usr/bin/env python3
"""Duplex MAVLink test over a SiK pair: GPS_RTCM_DATA A->B (uplink) while
telemetry-sized MAVLink (STATUSTEXT-like via GPS_RTCM_DATA w/ other sysid) B->A.
Usage: duplex_test.py PORT_A PORT_B [up_Bps=800] [down_Bps=600] [secs=15]"""
import sys, time, threading
from pymavlink import mavutil
a, b = sys.argv[1], sys.argv[2]
up = int(sys.argv[3]) if len(sys.argv) > 3 else 800
down = int(sys.argv[4]) if len(sys.argv) > 4 else 600
secs = int(sys.argv[5]) if len(sys.argv) > 5 else 15
A = mavutil.mavlink_connection(a, baud=57600, source_system=255)
B = mavutil.mavlink_connection(b, baud=57600, source_system=1)
res = {}
def sender(conn, rate, tag):
    n = 0; per = 180; interval = per / rate; t0 = time.time()
    while time.time() - t0 < secs:
        conn.mav.gps_rtcm_data_send(0, per, bytes([n & 0xFF]) * per); n += 1
        time.sleep(max(0, t0 + n * interval - time.time()))
    res[tag + "_sent"] = n
def receiver(conn, tag):
    got = 0; t_end = time.time() + secs + 3
    while time.time() < t_end:
        m = conn.recv_match(type="GPS_RTCM_DATA", blocking=True, timeout=0.5)
        if m: got += 1
    res[tag + "_got"] = got
ts = [threading.Thread(target=sender, args=(A, up, "up")), threading.Thread(target=sender, args=(B, down, "down")),
      threading.Thread(target=receiver, args=(B, "up")), threading.Thread(target=receiver, args=(A, "down"))]
[t.start() for t in ts]; [t.join() for t in ts]
for k in ("up", "down"):
    s, g = res[k + "_sent"], res[k + "_got"]
    print(f"{k:5} {up if k=='up' else down:5} B/s: {g}/{s} packets = {100*g/s:.1f}%")
