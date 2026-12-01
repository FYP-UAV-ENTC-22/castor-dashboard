import time, sys
from pymavlink import mavutil
def shell(m, cmds, wait=4):
    DEV = mavutil.mavlink.SERIAL_CONTROL_DEV_SHELL
    FL = mavutil.mavlink.SERIAL_CONTROL_FLAG_EXCLUSIVE | mavutil.mavlink.SERIAL_CONTROL_FLAG_RESPOND | mavutil.mavlink.SERIAL_CONTROL_FLAG_MULTI
    out=b''
    def send(s):
        b=s.encode()
        for i in range(0,len(b),70):
            c=b[i:i+70]; m.mav.serial_control_send(DEV, FL, 0, 0, len(c), list(c)+[0]*(70-len(c)))
    send("\n"); time.sleep(0.3)
    for c in cmds:
        send(c+"\n"); t=time.time()
        while time.time()-t<wait:
            r=m.recv_match(type='SERIAL_CONTROL', blocking=True, timeout=0.3)
            if r and r.count: out+=bytes(r.data[:r.count])
            m.mav.serial_control_send(DEV, FL, 0, 0, 0, [0]*70)
    return out.decode(errors='replace')
