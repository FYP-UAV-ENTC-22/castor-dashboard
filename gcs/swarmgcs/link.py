"""Link process. Owns the base TCP stream and the radio serial port; no UI code runs here.

threads: rtcm reader | serial writer | serial reader | QGroundControl | logger | publisher (-> UI pipe)
"""
import base64
import json
import collections
import os
import queue
import select
import socket
import struct
import subprocess
import threading
import time

import serial
from serial.tools import list_ports

from . import config, params, qgc, rtcm
from . import port as port_mod
from .px4 import mav, Events, mode_name, FIX, LANDED

LEGACY_SLOTS = (1, 2, 3, 4)       # without a team from app.py (team.py): drones 1-3, the payload FC at 4
now = time.monotonic


def radio_ports():
    """USB serial adapters (not Pixhawk ttyACM)."""
    out = []
    for p in list_ports.comports():
        if p.vid is not None and "ttyUSB" in p.device:
            out.append((p.device, p.product or p.description or ""))
    return sorted(out)


def port_holder(dev):
    """Name of another process holding the port, or ''."""
    real = os.path.realpath(dev)
    for pid in filter(str.isdigit, os.listdir("/proc")):
        if int(pid) == os.getpid():
            continue
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                if os.path.realpath(f"/proc/{pid}/fd/{fd}") == real:
                    return open(f"/proc/{pid}/comm").read().strip()
        except OSError:
            pass
    return ""


def wrong_network(host):
    """Text if this computer is not on the base station's own network, else ''."""
    try:
        r = json.loads(subprocess.run(["ip", "-j", "route", "get", host], capture_output=True, text=True, timeout=1).stdout)[0]
        if "gateway" not in r and r.get("dev"):
            return ""
        n = subprocess.run(["nmcli", "-t", "-f", "NAME,DEVICE", "connection", "show", "--active"], capture_output=True, text=True, timeout=1).stdout
        name = next((x.rsplit(":", 1)[0].replace("\\:", ":") for x in n.splitlines() if x.endswith(":" + r.get("dev", "?"))), "another network")
        return f"not on the base Wi-Fi (now on {name})"
    except (OSError, ValueError, IndexError, KeyError, subprocess.SubprocessError):
        return ""


class Link:
    def __init__(self, cfg, conn):
        self.cfg, self.conn = cfg, conn
        self.lock = threading.Lock()
        self.dirty = threading.Event()
        self.quit = threading.Event()
        self.run_base = threading.Event()
        self.run_radio = threading.Event()
        self.base_gen = self.radio_gen = 0
        self.cv = threading.Condition()
        self.sq = rtcm.SendQueue()
        self.last_push = 0.0
        self.seq = 0
        self.ser = None
        self.ser_dead = threading.Event()
        self.mav = mav.MAVLink(None, srcSystem=255, srcComponent=190)
        self.events = Events()
        self.out_msgs = []
        self.logq = queue.Queue(20000)
        self.slots = tuple(cfg.get("slots") or LEGACY_SLOTS)      # the team's MAVLink IDs (team.py)
        self.drones = {i: self._blank() for i in self.slots}
        self.seqs = {}
        self.base = {"state": "off", "detail": "", "since": now()}
        self.radio = {"state": "off", "detail": "", "port": "", "txbuf": None,
                      "rxerrors": None, "t": 0}
        self.rt = {"ids": {}, "bytes": collections.deque(), "last": 0, "crc": 0, "dropped": 0, "wire": collections.deque(),
                   "lat": collections.deque(maxlen=200), "last_tx": 0, "unsent": 0, "pos": None, "noradio": 0}
        self.mirror = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.mirror.setblocking(False)
        self.ask = collections.deque()                  # messages of QGroundControl that wait for the radio
        self.qgc = {"t": 0, "sent": 0, "refused": 0}
        self.params = params.Params(cfg.get("param_dir") or config.PARAMS, self.slots)
        self.session = ""

    @staticmethod
    def _blank():
        return {"t": 0, "mode": None, "armed": None, "status": None, "fix": None, "sats": None, "hdop": None,
                "hacc": None, "t_gps": 0, "lat": None, "lon": None, "alt": None, "relalt": None, "vh": None,
                "vz": None, "hdg": None, "t_hdg": 0, "t_pos": 0, "volt": None, "amp": None, "pct": None, "t_bat": 0,
                "landed": None, "load": None, "loss": None, "rate": None, "boot": None,
                "hist": collections.deque()}

    # ---- messages to the UI
    def say(self, src, sev, text):
        with self.lock:
            self.out_msgs.append((time.time(), src, sev, text))
        self.log("evt", f"{time.time():.3f},{src},{sev},{text!r}\n")
        self.dirty.set()

    def set_state(self, which, state, detail=""):
        d = self.base if which == "base" else self.radio
        with self.lock:
            changed = d["state"] != state or d["detail"] != detail
            old = d["state"]
            d["state"], d["detail"], d["since"] = state, detail, now()
        if changed:
            self.dirty.set()
            if old != state and state in ("connected", "error", "waiting"):
                self.say(which.upper(), 6 if state == "connected" else 4,
                         f"{state.capitalize()}{': ' + detail if detail else ''}")

    def log(self, kind, data):
        try:
            self.logq.put_nowait((kind, data))
        except queue.Full:
            pass

    # ---- base (TCP / NTRIP) reader
    def base_thread(self):
        while not self.quit.is_set():
            if not self.run_base.wait(0.2):
                continue
            gen, c, s = self.base_gen, dict(self.cfg), None
            try:
                if self.base["state"] != "waiting":          # keep showing the reason while retrying
                    self.set_state("base", "connecting", f"{c['base_host']}:{c['base_port']}")
                s = socket.create_connection((c["base_host"], int(c["base_port"])), timeout=2.5)
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                first = self._ntrip(s, c) if c["mountpoint"] else b""
                self.set_state("base", "connected", f"{c['base_host']}:{c['base_port']}")
                self._base_read(s, gen, first)
                detail = "stream ended"
            except (OSError, ValueError) as e:
                detail = "connection timed out" if isinstance(e, socket.timeout) else (getattr(e, "strerror", None) or str(e))
                if s is None:
                    detail = wrong_network(c["base_host"]) or detail
            finally:
                if s:
                    s.close()
            if self.run_base.is_set() and gen == self.base_gen:
                self.set_state("base", "waiting", detail)
                self.quit.wait(0.7)
        self.run_base.clear()

    @staticmethod
    def _ntrip(s, c):
        auth = base64.b64encode(f"{c['username']}:{c['password']}".encode()).decode()
        s.sendall((f"GET /{c['mountpoint']} HTTP/1.0\r\nUser-Agent: NTRIP swarmgcs\r\n"
                   f"Authorization: Basic {auth}\r\n\r\n").encode())
        buf = b""
        while b"\r\n" not in buf:
            d = s.recv(1024)
            if not d or len(buf) > 8192:
                raise ValueError("no NTRIP response")
            buf += d
        line, rest = buf.split(b"\r\n", 1)
        if b" 200" not in line or line.startswith(b"SOURCETABLE"):
            raise ValueError("NTRIP refused: " + line[:60].decode("ascii", "replace"))
        return rest            # remaining header text holds no 0xD3, the framer skips it

    def _base_read(self, s, gen, first):
        fr = rtcm.Framer()
        s.settimeout(0.5)
        last_valid = now()
        data = first
        while not self.quit.is_set() and self.run_base.is_set() and gen == self.base_gen:
            t = now()
            for f in fr.feed(data):
                last_valid = t
                self._on_frame(t, f)
            with self.lock:
                self.rt["crc"] = fr.crc_errors
            if data:
                self.log("rtcm", data)
            if now() - last_valid > 8:
                raise ValueError("no valid RTCM for 8 s")
            try:
                data = s.recv(4096)
                if not data:
                    raise ValueError("base closed the connection")
            except socket.timeout:
                data = b""

    def _on_frame(self, t, f):
        mid = rtcm.msg_id(f)
        drop = mid in self.cfg["rtcm_drop"] and mid not in rtcm.KEEP_ALWAYS
        if not drop:
            with self.cv:
                if self.ser is not None:
                    self.sq.push(t, mid, f)
                    self.last_push = t
                    self.cv.notify()
                else:
                    self.rt["noradio"] += 1
        with self.lock:
            r = self.rt
            if t - r["last"] > 0.25:
                self.dirty.set()
            r["last"] = t
            r["bytes"].append((t, len(f)))
            e = r["ids"].setdefault(mid, {"n": 0, "size": 0, "t": 0, "times": collections.deque(maxlen=20), "sent": True})
            e["n"] += 1
            e["size"], e["t"], e["sent"] = len(f), t, not drop
            e["times"].append(t)
            p = rtcm.base_position(f)
            if p:
                r["pos"] = rtcm.ecef_to_lla(*p)

    # ---- QGroundControl: what it sends back to the copy of the telemetry
    def qgc_thread(self):
        p, said, out, waits = mav.MAVLink(None), {}, collections.deque(), set()
        p.robust_parsing = True

        def send(b, who):
            try:
                self.mirror.sendto(b, who)
            except OSError:
                pass

        def copy(m, t):
            """Answer from the copy of the parameters, or once it is there."""
            i, ty = m.target_system, m.get_type()
            with self.params.lock:
                c = self.params.d.get(i)
                if ty == "PARAM_SET" or not c:
                    return
                if not c.want(t):
                    if ty == "PARAM_REQUEST_LIST":
                        waits.add(i)
                elif ty == "PARAM_REQUEST_LIST" or m.param_index < 0:
                    out.extend((i, x) for x in [c.answer()] + (c.all() if ty == "PARAM_REQUEST_LIST" else []))
                else:
                    out.extend((i, x) for x in c.all()[m.param_index:m.param_index + 1])
        while not self.quit.is_set():
            me = ("127.0.0.1", int(self.cfg["mirror_port"]))
            with self.params.lock:
                for i in [i for i in waits if self.params.d[i].want(now())]:
                    waits.discard(i)
                    out.extend((i, x) for x in [self.params.d[i].answer()] + self.params.d[i].all())
            try:
                self.params.save()
            except OSError as e:
                self.say("GCS", 4, f"Parameters not saved: {e.strerror}")
            for _ in range(min(len(out), 40)):          # a few at a time: its socket holds only so much
                i, x = out.popleft()
                send(qgc.pack(mav.MAVLink_param_value_message, x, self.seqs.get((i, 1), 0), i, 1, v2=True), me)
            try:
                if not select.select([self.mirror], [], [], 0.01 if out else 0.2)[0]:
                    continue
                data, who = self.mirror.recvfrom(65536)
            except OSError:
                time.sleep(0.05)
                continue
            if who != me or not self.cfg["mirror"]:
                continue
            t, level = now(), self.cfg["qgc"]
            self.qgc["t"] = t
            for m in p.parse_buffer(data) or ():
                if level >= qgc.ASK and qgc.about_all(m):
                    copy(m, t)
                    continue
                with self.lock:
                    ok, text = qgc.judge(m, level, self.drones, t)
                if ok:
                    with self.cv:
                        if self.ser is not None and len(self.ask) < 60 and not any(x.get_msgId() == m.get_msgId() and qgc.payload(x) == qgc.payload(m) for x in self.ask):
                            self.ask.append(m)          # it repeats what is not answered soon, and the radio is slow
                            self.cv.notify()
                elif level >= qgc.ASK:
                    b = qgc.refusal(m, self.seqs.get((getattr(m, "target_system", 0), 1), 0))
                    if b:
                        self.qgc["refused"] += 1
                        send(b, who)
                if text and t - said.get((m.target_system, text), -99) > 10:
                    said[m.target_system, text] = t
                    self.say(f"D{m.target_system}", 5, "QGroundControl: " + text)

    # ---- radio writer: corrections first, heartbeat and QGroundControl in the gap
    def writer_thread(self):
        tokens, t_tok, next_free, last_hb = 0.0, now(), 0.0, 0.0
        while not self.quit.is_set():
            block = None
            with self.cv:
                if not self.sq.q or self.ser is None:
                    self.cv.wait(0.05)
                elif not self.sq.full():
                    # wait only until the burst is over (10 ms quiet) so the last block packs well
                    w = self.last_push + 0.010 - now()
                    if w > 0 and now() - self.sq.q[0][0] < 0.030:
                        self.cv.wait(w)
                        continue
                ser = self.ser
                limit = max(200, float(self.cfg["wire_limit"]))
                cap = 800.0
                t = now()
                tokens = min(cap, tokens + (t - t_tok) * limit)
                t_tok = t
                if ser is not None and self.sq.q and t >= next_free and tokens >= 190:
                    block = self.sq.pop_block()
                self.rt["dropped"], self.rt["unsent"] = self.sq.dropped, len(self.sq.q)
                pending = bool(self.sq.q)
            if ser is None:
                continue
            try:
                if block:
                    t0, ids, data = block
                    pk, self.seq = rtcm.packets(data, self.seq)
                    self.seq &= 31
                    for flags, part in pk:
                        m = mav.MAVLink_gps_rtcm_data_message(flags, len(part), list(part) + [0] * (180 - len(part)))
                        n = self._write(ser, m)
                        tokens -= n
                        next_free = max(next_free, now()) + n * 10 / self.cfg["baud"] * 0.9
                    with self.lock:
                        self.rt["lat"].append((now() - t0) * 1000)
                        self.rt["last_tx"] = now()
                elif pending:
                    time.sleep(0.002)
                else:
                    t = now()
                    quiet = t - max(self.last_push, self.rt["last_tx"])
                    # right after a burst, or on its own if there are no corrections
                    if self.cfg["heartbeat"] and t - last_hb > 0.9 and (0.02 < quiet < 0.5 or quiet > 1.2):
                        self._write(ser, mav.MAVLink_heartbeat_message(6, 8, 0, 0, 4, 3))
                        last_hb = t
                    elif tokens >= (cap * 0.75 if t - self.last_push < 5 else 0) + 60:      # while corrections flow, only what the limit leaves over
                        with self.cv:
                            m = self.ask.popleft() if self.ask else None
                        if m:
                            tokens -= self._write(ser, m, qgc.frame(m, self.mav.seq))
                            self.qgc["sent"] += 1
                        elif self.cfg["qgc"] >= qgc.ASK:
                            q = self.params.next(t, lambda i: t - self.drones[i]["t"] < 10)
                            if q:
                                tokens -= self._write(ser, None, qgc.ask(*q, self.mav.seq))
            except (OSError, serial.SerialException):
                self.ser_dead.set()
                with self.cv:
                    if self.ser is ser:
                        self.ser = None

    def _write(self, ser, m, b=b""):
        mine, b = not b, b or m.pack(self.mav, force_mavlink1=True)     # our radio firmware frames MAVLink 1 only
        self.mav.seq = (self.mav.seq + 1) % 256
        ser.write(b)
        with self.lock:
            if mine:                                    # QGroundControl fills what is left over: not the rate to watch
                self.rt["wire"].append((now(), len(b)))
        self.log("tlog", (time.time(), bytes(b)))
        return len(b)

    # ---- radio reader
    def _open(self, c):
        port = c["radio_port"]
        if port_mod.is_tcp(port):           # a simulator's mock radio (port.py), maybe on another computer
            return port, port_mod.Tcp(port)
        if port == "auto":
            ps = radio_ports()
            if not ps:
                raise ValueError("no USB radio found")
            if len(ps) > 1:
                raise ValueError("several USB radios, choose one in Setup")
            port = ps[0][0]
        if not os.path.exists(port):
            ps = radio_ports()                  # replugged radios often come back under another number
            if len(ps) != 1 or "ttyUSB" not in port:
                raise ValueError(f"{port} not present")
            port = ps[0][0]
        h = "" if os.path.realpath(port).startswith("/dev/pts/") else port_holder(port)   # pts = simulator
        if h:
            raise ValueError(f"{port} is in use by {h}")
        return port, serial.Serial(port, int(c["baud"]), timeout=0, write_timeout=2, exclusive=True)

    def reader_thread(self):
        while not self.quit.is_set():
            if not self.run_radio.wait(0.2):
                continue
            gen, c = self.radio_gen, dict(self.cfg)
            if c["radio_port"].startswith("replay:"):
                self._replay(c["radio_port"][7:], gen)
                continue
            try:
                port, ser = self._open(c)
            except (OSError, ValueError, serial.SerialException) as e:
                self.set_state("radio", "waiting", str(e))
                self.quit.wait(0.5)
                continue
            self.ser_dead.clear()
            with self.cv:
                self.sq.q.clear()
                self.ask.clear()
                self.ser = ser
            with self.lock:
                self.radio["port"] = port
            self.set_state("radio", "connected", port)
            detail = "disconnected"
            p = mav.MAVLink(None)
            p.robust_parsing = True
            try:
                fd = ser.fileno()
                while not self.quit.is_set() and self.run_radio.is_set() and gen == self.radio_gen and not self.ser_dead.is_set():
                    r, _, _ = select.select([fd], [], [], 0.2)
                    if not r:
                        continue
                    d = os.read(fd, 4096)
                    if not d:
                        raise OSError("port removed")
                    for m in p.parse_buffer(d) or ():
                        if m.get_type() != "BAD_DATA":
                            self._on_msg(m, time.time())
            except (OSError, serial.SerialException, TypeError) as e:
                detail = str(e)
            with self.cv:
                self.ser = None
            try:
                ser.close()
            except OSError:
                pass
            if self.run_radio.is_set() and gen == self.radio_gen:
                self.set_state("radio", "waiting", detail)
                self.quit.wait(0.5)

    def _replay(self, path, gen):
        p = mav.MAVLink(None)
        p.robust_parsing = True
        try:
            f = open(path, "rb")
        except OSError as e:
            self.set_state("radio", "error", str(e))
            self.run_radio.clear()
            return
        self.set_state("radio", "connected", "replay " + os.path.basename(path))
        with f:
            t0 = w0 = None
            while not self.quit.is_set() and self.run_radio.is_set() and gen == self.radio_gen:
                h = f.read(10)
                if len(h) < 10:
                    break
                ts = struct.unpack(">Q", h[:8])[0] / 1e6
                n = h[9] + (8 if h[8] == 0xFE else 12)
                rest = f.read(n - 2)
                if h[8] == 0xFD and rest and rest[0] & 1:
                    rest += f.read(13)
                if t0 is None:
                    t0, w0 = ts, now()
                d = (ts - t0) - (now() - w0)
                if d > 5:
                    t0 += d
                elif d > 0:
                    self.quit.wait(d)
                for m in p.parse_buffer(h[8:] + rest) or ():
                    if m.get_type() != "BAD_DATA":
                        self._on_msg(m, time.time(), log=False)
        if gen == self.radio_gen:
            self.run_radio.clear()
            self.set_state("radio", "off", "replay finished")

    def _on_msg(self, m, wall, log=True):
        ty, raw = m.get_type(), bytes(m.get_msgbuf())
        seq, sysid, comp = raw[4:7] if raw[0] == 0xFD else raw[2:5]     # pymavlink leaves them out of messages it does not know
        if log:
            self.log("tlog", (wall, raw))
        if self.cfg["mirror"]:
            try:
                self.mirror.sendto(raw, ("127.0.0.1", int(self.cfg["mirror_port"])))
            except OSError:
                pass
        t = now()
        if ty == "RADIO_STATUS":
            with self.lock:
                self.radio.update(txbuf=m.txbuf, rxerrors=m.rxerrors, t=t)   # our firmware does not fill rssi/noise
            self.dirty.set()
            return
        d = self.drones.get(sysid)
        if d is None or sysid == 255:
            return
        say = None
        with self.lock:
            # delivery from MAVLink sequence numbers, 10 s window
            k = (sysid, comp)
            last = self.seqs.get(k)
            gap = 0 if last is None or t - d["t"] > 5 else (seq - last - 1) % 256       # silence is link loss, shown separately
            self.seqs[k] = seq
            if gap > 100:
                gap = 0                           # restart or long outage, not loss
            h = d["hist"]
            h.append((t, 1, gap, len(raw)))
            while h and t - h[0][0] > 10:
                h.popleft()
            got, lost = len(h), sum(x[2] for x in h)
            d["loss"] = 100.0 * lost / (got + lost)
            d["rate"] = sum(x[3] for x in h) / max(1.0, t - h[0][0])
            d["t"] = t
            if ty == "HEARTBEAT" and comp == 1:
                d["mode"], d["status"] = mode_name(m.custom_mode, m.autopilot), m.system_status
                armed = bool(m.base_mode & 128)
                if d["armed"] is not None and armed != d["armed"]:
                    say = (6, "Armed" if armed else "Disarmed")
                d["armed"] = armed
            elif ty == "GPS_RAW_INT":
                old = d["fix"]
                d.update(fix=m.fix_type, sats=None if m.satellites_visible == 255 else m.satellites_visible,
                         hdop=None if m.eph == 65535 else m.eph / 100, hacc=m.h_acc / 1000 if 0 < m.h_acc < 1e6 else None, t_gps=t)
                if old is not None and old != m.fix_type:
                    say = (4 if m.fix_type < old else 6, f"GPS {FIX.get(old, old)} to {FIX.get(m.fix_type, m.fix_type)}")
                self.log("csv", (wall, sysid, dict(d)))
            elif ty == "GLOBAL_POSITION_INT":
                d.update(lat=m.lat / 1e7, lon=m.lon / 1e7, alt=m.alt / 1000, relalt=m.relative_alt / 1000,
                         vh=(m.vx ** 2 + m.vy ** 2) ** .5 / 100, vz=-m.vz / 100,
                         t_pos=t)
                if m.hdg != 65535:
                    d.update(hdg=m.hdg / 100, t_hdg=t)
            elif ty == "VFR_HUD":                          # heading without a GPS position
                d.update(hdg=m.heading % 360, t_hdg=t)
            elif ty == "ATTITUDE":
                d.update(hdg=m.yaw * 57.29578 % 360, t_hdg=t)
            elif ty == "SYS_STATUS":
                d.update(volt=None if m.voltage_battery in (0, 65535) else m.voltage_battery / 1000,
                         amp=None if m.current_battery < 0 else m.current_battery / 100,
                         pct=None if m.battery_remaining < 0 else m.battery_remaining, load=m.load / 10, t_bat=t)
            elif ty == "EXTENDED_SYS_STATE":
                d["landed"] = LANDED.get(m.landed_state, "--")
            elif ty == "PARAM_VALUE" and comp == 1:
                with self.params.lock:
                    if self.params.d[sysid].heard(qgc.payload(m).ljust(25, b"\0"), t) == "loaded":
                        say = (6, f"All {m.param_count} parameters loaded")
            elif ty == "STATUSTEXT":
                tx = m.text if isinstance(m.text, str) else bytes(m.text).decode("utf-8", "replace")
                say = (m.severity, tx.rstrip("\0"))
            elif ty == "EVENT":
                lvl = m.log_levels & 0xF
                g, tx = self.events.text(m.id_, m.arguments)
                if lvl <= 6 and "Protocol" not in tx:
                    say = (lvl, tx)
        if say:
            self.say(f"D{sysid}", *say)
        self.dirty.set()

    # ---- logger (disk only here)
    def logger_thread(self):
        files = {}
        last = now()
        COLS = ["mode", "armed", "fix", "sats", "hdop", "hacc", "lat", "lon", "alt", "relalt", "vh", "volt", "pct",
                "loss", "rate"]
        while not (self.quit.is_set() and self.logq.empty()):
            try:
                kind, d = self.logq.get(timeout=0.3)
            except queue.Empty:
                kind = None
            try:
                if kind:
                    if not self.session:
                        self.session = os.path.join(self.cfg["log_dir"], time.strftime("%Y%m%d_%H%M%S"))
                        os.makedirs(self.session, exist_ok=True)
                    if kind not in files:
                        name = {"tlog": "telemetry.tlog", "rtcm": "base.rtcm3", "csv": "drones.csv", "evt": "events.csv"}[kind]
                        files[kind] = open(os.path.join(self.session, name), "ab")
                        if kind == "csv":
                            files[kind].write(("time,sysid,rtcm_age," + ",".join(COLS) + "\n").encode())
                    if kind == "tlog":
                        files[kind].write(struct.pack(">Q", int(d[0] * 1e6)) + d[1])
                    elif kind == "csv":
                        age = now() - self.rt["last_tx"] if self.rt["last_tx"] else ""
                        files[kind].write((f"{d[0]:.3f},{d[1]},{age if age == '' else round(age, 2)}," + ",".join(
                            "" if d[2][k] is None else str(round(d[2][k], 7) if isinstance(d[2][k], float) else d[2][k])
                            for k in COLS) + "\n").encode())
                    elif kind == "evt":
                        files[kind].write(d.encode())
                    else:
                        files[kind].write(d)
                if now() - last > 1:
                    for f in files.values():
                        f.flush()
                    last = now()
            except OSError:
                pass
        for f in files.values():
            f.close()

    # ---- UI feed
    def snapshot(self):
        t = now()
        with self.lock:
            r = self.rt
            for k in ("bytes", "wire"):
                while r[k] and t - r[k][0][0] > 5:
                    r[k].popleft()
            ids = {}
            for i, e in r["ids"].items():
                ts = e["times"]
                iv = (ts[-1] - ts[0]) / (len(ts) - 1) if len(ts) > 1 else None
                ids[i] = {"n": e["n"], "size": e["size"], "t": e["t"], "hz": 1 / iv if iv else None,
                          "sent": not (i in self.cfg["rtcm_drop"] and i not in rtcm.KEEP_ALWAYS)}
            lat = sorted(r["lat"])
            msgs, self.out_msgs = self.out_msgs, []
            return {"drones": {i: {k: v for k, v in d.items() if k != "hist"} for i, d in self.drones.items()},
                    "base": dict(self.base), "radio": dict(self.radio), "session": self.session, "msgs": msgs, "qgc": dict(self.qgc, params=self.params.state()),
                    "rtcm": {"ids": ids, "bps": sum(x[1] for x in r["bytes"]) / 5, "wire": sum(x[1] for x in r["wire"]) / 5,
                             "last": r["last"], "last_tx": r["last_tx"], "crc": r["crc"], "dropped": r["dropped"], "unsent": r["unsent"],
                             "lat": lat[len(lat) // 2] if lat else None, "latmax": lat[-1] if lat else None,
                             "pos": r["pos"], "noradio": r["noradio"]}}

    def publisher_thread(self):
        while not self.quit.is_set():
            self.dirty.wait(0.5)
            self.dirty.clear()
            try:
                self.conn.send(self.snapshot())
            except (OSError, ValueError):
                self.quit.set()
                return
            time.sleep(0.05)                      # at most 20 updates/s

    def command(self, c):
        op = c[0]
        if op == "connect":
            self.cfg = c[1]
            for which in c[2]:
                if which == "base":
                    self.base_gen += 1
                    self.run_base.set()
                else:
                    self.radio_gen += 1
                    self.run_radio.set()
        elif op == "disconnect":
            for which in c[1]:
                (self.run_base if which == "base" else self.run_radio).clear()
                if which == "base":
                    self.base_gen += 1
                else:
                    self.radio_gen += 1
                self.set_state(which, "off")
        elif op == "config":
            self.cfg = c[1]
        elif op == "mark":
            self.say("GCS", 5, "Mark: " + c[1])
        elif op == "quit":
            self.quit.set()

    def run(self):
        ts = [threading.Thread(target=f, name=f.__name__, daemon=True) for f in
              (self.base_thread, self.reader_thread, self.writer_thread, self.qgc_thread, self.logger_thread, self.publisher_thread)]
        for t in ts:
            t.start()
        while not self.quit.is_set():
            try:
                if self.conn.poll(0.2):
                    self.command(self.conn.recv())
            except (EOFError, OSError):
                self.quit.set()
        for t in ts:
            t.join(2)


def link_main(cfg, conn):
    import signal
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    Link(cfg, conn).run()
