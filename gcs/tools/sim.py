"""Hardware-free test bench: simulated Reach base (TCP) and base radio + 3 drones (pty)."""
import json, os, pty, random, select, socket, struct, threading, time, tty, math
from swarmgcs.px4 import mav
from swarmgcs import rtcm
from swarmgcs.params import HASH, NOT_HASHED, crc
from swarmgcs.qgc import pack

HERE = os.path.dirname(os.path.abspath(__file__))


class Base:
    def __init__(self, port=0, speed=1.0):
        self.data = [(t, bytes.fromhex(b)) for t, b in map(json.loads, open(os.path.join(HERE, "../tests/oct6_rtcm.jsonl")))]
        self.s = socket.socket(); self.s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.s.bind(("127.0.0.1", port)); self.s.listen(); self.port = self.s.getsockname()[1]
        self.period = 1.0 / speed; self.mute = False; self.clients = []; self.sent = []; self.stop = False
        threading.Thread(target=self.accept, daemon=True).start()
        threading.Thread(target=self.run, daemon=True).start()

    def accept(self):
        while not self.stop:
            try: self.clients.append(self.s.accept()[0])
            except OSError: return

    def drop(self):
        for c in self.clients:
            c.close()
        self.clients = []

    def run(self):
        i = 300
        while not self.stop:
            if not self.mute and self.clients:
                b = self.data[i % len(self.data)][1]; i += 1
                for c in list(self.clients):
                    try: c.sendall(b)
                    except OSError: self.clients.remove(c)
                self.sent.append((time.monotonic(), rtcm.Framer().feed(b)))
            time.sleep(self.period)


def hashed(p):
    """What PX4 states as the hash of its parameters."""
    c = 0
    for n in sorted(p):
        if not NOT_HASHED.fullmatch(n): c = crc(struct.pack("<i" if p[n][0] == 6 else "<f", p[n][1]), crc(n.encode(), c))
    return c


class Radio:
    """pty whose far end plays the base radio and three drones (MAVLink 2 telemetry)."""
    def __init__(self, drones=(1, 2, 3), loss=0.0):
        self.m, sl = pty.openpty(); tty.setraw(sl); tty.setraw(self.m); self.path = os.ttyname(sl); self.sl = sl
        self.rx = []; self.other = []; self.hb = 0; self.raw = 0; self.stop = False; self.loss = loss; self.mute = set(); self.batt = {}
        self.fix = {1: 6, 2: 5, 3: 6, 4: 3}
        threading.Thread(target=self.read, daemon=True).start()
        for d in drones: threading.Thread(target=self.drone, args=(d,), daemon=True).start()

    def read(self):
        p = mav.MAVLink(None); p.robust_parsing = True
        while not self.stop:
            if not select.select([self.m], [], [], .2)[0]: continue
            try: d = os.read(self.m, 4096)
            except OSError: time.sleep(.1); continue
            self.raw += len(d); t = time.monotonic()
            for x in p.parse_buffer(d) or ():
                if x.get_type() == "GPS_RTCM_DATA": self.rx.append((t, x.flags, bytes(x.data[:x.len]), x.get_msgbuf()[0]))
                elif x.get_type() == "HEARTBEAT":
                    self.hb += 1
                    mv = mav.MAVLink(None, 51, 68)
                    self.put(mav.MAVLink_radio_status_message(198, 190, 92, 35, 40, 0, 0).pack(mv, force_mavlink1=True))
                elif x.get_type() != "BAD_DATA": self.other.append(x); self.answer(x)

    params = {}             # drone -> {name: (type, value)}, as PX4 answers for them

    def answer(self, x):
        i, ty = getattr(x, "target_system", 0), x.get_type()
        p = self.params.get(i)
        if not p or random.random() < self.loss or ty not in ("PARAM_REQUEST_READ", "PARAM_SET"): return
        names = sorted(p); n = x.param_id if ty == "PARAM_SET" or x.param_index < 0 else names[x.param_index] if x.param_index < len(names) else None
        if n == HASH: self.value(i, n, (5, hashed(p)), 65535)
        elif n in p:
            if ty == "PARAM_SET": p[n] = (p[n][0], struct.unpack("<i" if p[n][0] == 6 else "<f", bytes(x.get_msgbuf())[6:10])[0])
            self.value(i, n, p[n], names.index(n))

    def value(self, i, n, v, index):
        raw = struct.pack({5: "<I", 6: "<i", 9: "<f"}[v[0]], v[1]); q = len(self.params[i])
        if random.random() >= self.loss and i not in self.mute:
            self.put(pack(mav.MAVLink_param_value_message, struct.pack("<4sHH16sB", raw, q, index, n.encode(), v[0]), 0, i, 1))

    def put(self, b):
        try: os.write(self.m, b)
        except OSError: pass

    no_pos = False

    def drone(self, i):
        mv = mav.MAVLink(None, i, 1); t0 = time.time(); n = 0
        def send(m):
            b = m.pack(mv); mv.seq = (mv.seq + 1) % 256
            if random.random() >= self.loss and i not in self.mute: self.put(b)
        while not self.stop:
            t = time.time() - t0; a = t * .4 + i * 2.1
            lat = 6.7970 + 3e-5 * math.sin(a) + i * 2e-5; lon = 79.9010 + 3e-5 * math.cos(a) + i * 2e-5
            if n % 2 == 0:
                send(mav.MAVLink_heartbeat_message(2, 12, 128 if i == 1 else 0, (3 if i != 2 else 4 | 3 << 8) << 16, 4, 3))
                send(mav.MAVLink_sys_status_message(0, 0, 0, 310, int((self.batt.get(i) or 15.9 - i * .25) * 1000), 1240 if i == 1 else 45, 90 - 9 * i, 0, 0, 0, 0, 0, 0))
                f = self.fix[i]
                send(mav.MAVLink_gps_raw_int_message(0, f, int(lat * 1e7), int(lon * 1e7), 12000, 60 + i * 4, 90, 50, 0, 26 - i * 2, 0, 14 if f == 6 else 210, 20, 30))
            send(mav.MAVLink_global_position_int_message(int(t * 1000), int(lat * 1e7), int(lon * 1e7), 12000 + i * 100, 1500 + i * 300, 40, 30, -5, int(math.degrees(a) % 360 * 100)))
            if n % 4 == 0: send(mav.MAVLink_extended_sys_state_message(0, 2 if i == 1 else 1))
            if n % 6 == 0: send(mav.mavlink_map[411](n, 0))
            if n == 4: send(mav.MAVLink_statustext_message(4, b"Preflight: GPS speed accuracy low"))
            if n == 8: send(mav.mavlink_map[410](0, 0, (1 << 24) | 1058956, 5, 7, 0x44, list(struct.pack("<IBf", 1, 2, 87.25)) + [0] * 31))
            n += 1; time.sleep(.5)

    def unplug(self):
        os.close(self.sl)


if __name__ == "__main__":
    b = Base(9028); r = Radio()
    print("base 127.0.0.1:9028   radio", r.path, flush=True)
    link = "/tmp/swarmsim_radio"
    if os.path.islink(link): os.unlink(link)
    os.symlink(r.path, link); print("radio link", link, flush=True)
    while True: time.sleep(1)
