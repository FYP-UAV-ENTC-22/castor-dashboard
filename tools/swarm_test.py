#!/usr/bin/env python3
"""Multipoint swarm bench test: base broadcasts GPS_RTCM_DATA (uplink) while every drone sends
telemetry-like MAVLink (downlink, own sysid). Reports delivery per drone in both directions.
Usage: swarm_test.py BASE_PORT DRONE_PORT[,DRONE_PORT...] [up_Bps=800] [down_Bps_per_drone=200] [secs=20]"""
import sys, time, threading
from pymavlink import mavutil
base_p = sys.argv[1]; drone_ps = sys.argv[2].split(",")
up = int(sys.argv[3]) if len(sys.argv) > 3 else 800
down = int(sys.argv[4]) if len(sys.argv) > 4 else 200
secs = int(sys.argv[5]) if len(sys.argv) > 5 else 20
B = mavutil.mavlink_connection(base_p, baud=57600, source_system=255)
D = [mavutil.mavlink_connection(p, baud=57600, source_system=i + 1) for i, p in enumerate(drone_ps)]
sent = {}; got_up = {i: 0 for i in range(len(D))}; got_down = {i + 1: 0 for i in range(len(D))}
seen_up = {i: set() for i in range(len(D))}; seen_down = {i + 1: set() for i in range(len(D))}
def sender(conn, rate, key, per):
    n = 0; t0 = time.time(); iv = per / rate
    while time.time() - t0 < secs:
        if key == "up": conn.mav.gps_rtcm_data_send(0, 180, bytes([n & 0xFF, n >> 8]) + bytes(178))
        else: conn.mav.gps_raw_int_send(n, 6, 0, 0, 0, 0, 0, 0, 0, 12)   # ~38 B on air
        n += 1
        time.sleep(max(0, t0 + n * iv - time.time()))
    sent[key] = n
def rx_drone(i):
    t_end = time.time() + secs + 3
    while time.time() < t_end:
        m = D[i].recv_match(type="GPS_RTCM_DATA", blocking=True, timeout=0.5)
        if m and m.get_srcSystem() == 255: got_up[i] += 1; seen_up[i].add(m.data[0] | m.data[1] << 8)
def rx_base():
    t_end = time.time() + secs + 3
    while time.time() < t_end:
        m = B.recv_match(type="GPS_RAW_INT", blocking=True, timeout=0.5)
        if m and m.get_srcSystem() in got_down: got_down[m.get_srcSystem()] += 1; seen_down[m.get_srcSystem()].add(m.time_usec)
th = [threading.Thread(target=sender, args=(B, up, "up", 180)), threading.Thread(target=rx_base)]
for i, d in enumerate(D):
    th += [threading.Thread(target=sender, args=(d, down, f"d{i+1}", 38)), threading.Thread(target=rx_drone, args=(i,))]
[t.start() for t in th]; [t.join() for t in th]
print(f"uplink RTCM {up} B/s broadcast, downlink {down} B/s per drone, {secs}s")
for i in range(len(D)):
    print(f"  drone {i+1}: RTCM received {got_up[i]}/{sent['up']} = {100*got_up[i]/sent['up']:5.1f}%   "
          f"telemetry at base {got_down[i+1]}/{sent[f'd{i+1}']} = {100*got_down[i+1]/sent[f'd{i+1}']:5.1f}%")

iv_up = 180 / up; iv_dn = 38 / down
for i in range(len(D)):
    lu = sorted(set(range(sent["up"])) - seen_up[i]); ld = sorted(set(range(sent[f"d{i+1}"])) - seen_down[i+1])
    print(f"  drone {i+1} lost RTCM at t(s): {[round(k*iv_up,1) for k in lu]}")
    print(f"  drone {i+1} lost telem at t(s): {[round(k*iv_dn,1) for k in ld]}")
