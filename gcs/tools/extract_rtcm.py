"""Write the GPS_RTCM_DATA bursts of a tlog as [time, hex] lines for the simulated base."""
import sys, json
from pymavlink import mavutil
m = mavutil.mavlink_connection(sys.argv[1]); out = []
while True:
    x = m.recv_match(type="GPS_RTCM_DATA")
    if x is None: break
    d = bytes(x.data[:x.len])
    if out and x._timestamp - out[-1][0] < 0.3: out[-1][1].append(d)
    else: out.append((x._timestamp, [d]))
open(sys.argv[2], "w").writelines(json.dumps([round(t, 3), b"".join(l).hex()]) + "\n" for t, l in out)
print(len(out), "bursts")
