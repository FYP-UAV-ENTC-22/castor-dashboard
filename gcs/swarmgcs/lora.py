"""The LoRa link to the payload, for the control panel.

The payload's ESP32-S3 (the castor-wifi access point, which streams the payload's pose to every
drone) sends once a second, over LoRa, how each drone's pose link is doing. A second ESP32-S3 +
Wio-SX1262 on this laptop's USB (firmware/lora_ground) receives it and passes every packet on as a
text line; this module finds that receiver, reads it in a thread and decodes the frames.

Receiver lines:  "ALIVE castor-lora-ground rx=.. crc=.. tx=.."  every 2 s (how the port is found)
                 "PKT <rssi dBm> <snr dB> <hex>"                 every packet with a good CRC

Status frame, little endian (payload ESP: main/lora_link.cpp), v1 and v2:
  0 u8 0xCA, 1 u8 version, 2 u16 seq, 4 u8 flags, 5 u8 n,
  flags: bit0 poses going out, bit1 ESP time real (laptop/GPS), bit2 flight controller heard,
         bit3 test pose instead of the FC, bit4 stream switched on, bit5 FC armed, bit6 time from GPS
  v2 only: 6 u8 RAPTOR switches the ESP passes on (bit 0 = drone 1), 7 u8 bit0 our switch frames are
         fresh at the ESP, 8 u8 sequence number of the last switch frame it heard
  then n drones, 12 bytes (v1) / 16 bytes (v2): u8 drone number, u8 flags (bit0 on castor-wifi,
  bit1 stream session open, bit2 drone's report fresh, bit3 delay valid, bit4 RAPTOR report fresh),
  i8 Wi-Fi RSSI [dBm], u8 poses in the last second, u16 delay median, u16 p99, u16 max [0.1 ms,
  0xFFFF none], u16 time since the newest pose [ms]; v2: u8 RAPTOR state, u8 reason, u8 laps, u8 0.
v3, from the payload firmware of the removed flight tests (castor-payload feat/flight-tests): v2 with a
  12-byte head and 24 bytes a drone. Only the v2 fields are read, so the panel keeps working until the
  payload ESP is flashed from castor-payload main again.

RAPTOR switch: right after every status frame (when the payload ESP is listening) this side sends
"TX CB01<seq><mask>" to the receiver: every drone's switch (bit 0 = drone 1), always, also when all
are off, so the drones see the switch go off. The ESP passes it on to the drones (/team/raptor), where
castor-main's raptor8 flies the 8. The switches start off every time the app starts.
"""

import collections
import os
import struct
import threading
import time

import serial
from serial.tools import list_ports

from . import port as port_mod

MAGIC, VERSIONS = 0xCA, (1, 2, 3)
SWITCH_MAGIC = 0xCB
TEAM_MAGIC = 0xCC               # a team command up to the payload; simulator only, see team_frame()
TEAM_CMDS = {"preflight": 1, "abort": 2, "reset": 3, "takeoff": 4, "land": 5, "goal": 6}
TEAM_REPEAT = 3                 # how many listening windows one command is put into, against loss
ESPRESSIF = 0x303A
ALIVE = "ALIVE castor-lora-ground"
STALE = 5.0             # s without a frame: the payload is not heard
PROBE = 5.0             # s to wait for the ALIVE line on a port before leaving it alone
RATE_LOW = 50           # poses/s under which a drone's link is shown as poor (the policy runs at 50 Hz)
P99_WARN, MAX_WARN = 20.0, 100.0    # ms


def decode(data: bytes):
    """A status frame (v1, v2 or v3) as a dict, or None if it is not one."""
    if len(data) < 6 or data[0] != MAGIC or data[1] not in VERSIONS:
        return None
    v2 = data[1] >= 2
    seq, flags, n = struct.unpack_from("<HBB", data, 2)
    head, size = (12, 24) if data[1] == 3 else (9, 16) if v2 else (6, 12)
    if len(data) < head + size * n:
        return None
    drones = []
    for i in range(n):
        o = head + size * i
        num, f, rssi, rate, p50, p99, mx, since = struct.unpack_from("<BBbBHHHH", data, o)
        ms = lambda v: None if v == 0xFFFF else v / 10
        d = {"num": num, "wifi": bool(f & 1), "session": bool(f & 2), "report": bool(f & 4),
             "rssi": rssi if f & 1 else None, "rate": rate if f & 4 else None,
             "p50": ms(p50) if f & 8 else None, "p99": ms(p99) if f & 8 else None,
             "max": ms(mx) if f & 8 else None, "since": None if since == 0xFFFF else since, "raptor": None,
             "behind": bool(f & 32)}
        if v2 and f & 16:
            st, why, laps = struct.unpack_from("<BBB", data, o + 12)
            d["raptor"] = {"state": st, "reason": why, "laps": laps}
        drones.append(d)
    out = {"seq": seq, "stream": bool(flags & 1), "time_real": bool(flags & 2), "fc": bool(flags & 4),
           "test": bool(flags & 8), "enabled": bool(flags & 16), "armed": bool(flags & 32), "gps_time": bool(flags & 64),
           "drones": drones, "version": data[1], "switch_mask": None, "switch_fresh": False, "switch_seq": None}
    if v2:
        out.update(switch_mask=data[6], switch_fresh=bool(data[7] & 1), switch_seq=data[8])
    return out


def mask_of(on):
    """Drone numbers as the frames carry them: bit 0 is drone 1."""
    mask = 0
    for n in on:
        if 1 <= n <= 8:
            mask |= 1 << (n - 1)
    return mask


def switch_frame(seq, on):
    """The RAPTOR switch frame for the drones numbered in `on`."""
    return bytes([SWITCH_MAGIC, 1, seq & 0xFF, mask_of(on)])


def team_frame(seq, cmd, on=(), x=0.0, y=0.0, z=0.0, yaw_deg=0.0):
    """A team command frame: take off, land, a goal, or one of the three state commands.

    13 bytes, little endian: 0xCC, version 1, seq, command (TEAM_CMDS), the drones it is for (0 =
    every drone), then x, y, z in cm and yaw in tenths of a degree, all int16, used by "goal"
    alone. Sent only when somebody presses a button, so it costs no steady airtime.

    **The real payload ESP32-S3 does not carry this frame yet** (castor-payload reads 0xCB only),
    so the dashboard offers the panel for a simulator alone; `stack_sim/payload_esp.py` answers
    it. Whether the real firmware should relay it is an open question in dev-docs."""
    i16 = lambda v: max(-32768, min(32767, int(round(v))))
    return struct.pack("<BBBBBhhhh", TEAM_MAGIC, 1, seq & 0xFF, TEAM_CMDS[cmd], mask_of(on),
                       i16(x * 100), i16(y * 100), i16(z * 100), i16(yaw_deg * 10))


# castor_interfaces/RaptorState
R_OFF, R_REFUSED, R_ENGAGING, R_FLYING, R_RETURNING, R_LEAVING, R_ABORTED = range(7)
R_STATES = ["Off", "Refused", "Engaging RAPTOR", "Flying the 8", "Returning to the centre", "Leaving RAPTOR", "Aborted"]
R_REASONS = ["", "fc.control is off on the Pi", "no link to PX4", "no position from PX4", "not armed", "landed",
             "too low (under 1.5 m)", "not in Position or Hold", "PX4 failsafe", "PX4 did not switch to RAPTOR",
             "PX4 left RAPTOR", "lost the switch command", "PX4 took neither Position nor Hold"]


def raptor_row(d, want, reaching):
    """The RAPTOR column for one drone: (state colour, words). want: its switch here; reaching: our
    switch frames are getting to the payload ESP."""
    r = d.get("raptor")
    if r is None:
        return ("warn" if want else "off"), ("No RAPTOR report (older release?)" if want or d["wifi"] else "--")
    st = r["state"]
    text = R_STATES[st] if st < len(R_STATES) else f"State {st}"
    why = R_REASONS[r["reason"]] if r["reason"] < len(R_REASONS) else f"reason {r['reason']}"
    if r["reason"]:
        text += ": " + why
    if st in (R_FLYING, R_RETURNING):
        text += f", lap {min(r['laps'], 254) + 1}"
    if st in (R_REFUSED, R_ABORTED):
        return "bad", text + " (switch off to clear)"
    if st == R_OFF and want:
        return "warn", "Switch on, waiting for the drone" if reaching else "Switch on, not reaching the payload"
    if st in (R_ENGAGING, R_RETURNING, R_LEAVING):
        return "warn", text
    return ("good" if st == R_FLYING else "off"), text


def stream_text(f):
    """What the pose stream is doing, in a few words."""
    if not f["enabled"]:
        return "Off"
    if f["stream"]:
        return "On, test pose" if f["test"] else "On"
    if not f["test"] and not f["fc"]:
        return "No flight controller"
    if not f["test"]:
        return "Waiting for the flight controller's position (GPS)"
    return "Not sending"


def parse_line(line: str):
    """("alive", None) / ("pkt", (rssi, snr, bytes)) / (None, None)."""
    if line.startswith(ALIVE):
        return "alive", None
    if line.startswith("PKT "):
        try:
            _, rssi, snr, hx = line.split()
            return "pkt", (float(rssi), float(snr), bytes.fromhex(hx))
        except ValueError:
            pass
    return None, None


def drone_row(d, stream, names, idle="Stream off"):
    """What the panel shows for one drone."""
    name = names[d["num"] - 1] if 1 <= d["num"] <= len(names) else f"Drone {d['num']}"
    fmt = lambda v, u: "--" if v is None else (f"{v:.1f} {u}" if v < 100 else f"{v:.0f} {u}")
    if not d["wifi"]:
        state, link = "bad", "Not on castor-wifi"
    elif not stream:
        state, link = "off", idle
    elif not d["session"]:
        state, link = "warn", "No stream session"
    elif not d["report"]:
        state, link = "warn", "No report from the drone"
    elif (d["rate"] or 0) < RATE_LOW:
        state, link = "warn", "Few poses"
    elif d.get("behind"):
        # the drone measured negative delays: its clock is behind the ESP's (usually for a minute
        # after the ESP's clock stepped); its delays mean nothing until it has caught up
        state, link = "warn", "Clock behind the ESP"
    else:
        state, link = "good", "Connected"
    unsynced = state == "warn" and link.startswith("Clock")
    return {"num": d["num"], "name": name, "state": state, "link": link,
            "wifi": "" if d["rssi"] is None else f"{d['rssi']} dBm",
            "rate": "--" if d["rate"] is None else f"{d['rate']} Hz",
            "rateS": "warn" if d["rate"] is not None and stream and d["rate"] < RATE_LOW else "",
            "p50": fmt(d["p50"], "ms"), "p99": "clock?" if unsynced else fmt(d["p99"], "ms"), "max": fmt(d["max"], "ms"),
            "p99S": "warn" if unsynced or (d["p99"] or 0) > P99_WARN else "", "maxS": "warn" if (d["max"] or 0) > MAX_WARN else "",
            "last": "--" if d["since"] is None else f"{d['since']} ms"}


class LoraLink(threading.Thread):
    """Finds the ground receiver (or uses the configured port) and keeps the newest frame."""

    def __init__(self, port_of=lambda: "auto", log_dir=lambda: ""):
        super().__init__(name="lora", daemon=True)
        self.port_of = port_of          # "auto" or a device path, read again on every search
        self.log_dir = log_dir          # every status frame goes to <log_dir>/payload_link_<start>.csv ("" = none)
        self.log_file, self.log_path = None, ""
        self.lock = threading.Lock()
        self.quit = threading.Event()
        self.on = threading.Event()     # Connect/Disconnect: nothing is opened or searched for while clear
        self.note = ""                  # why it is not connected, for the window
        self.s = None                   # the open port, so Disconnect can close it from the window's thread
        self.port, self.alive_t, self.frame, self.frame_t, self.rssi, self.snr = "", 0.0, None, 0.0, None, None
        self.ignored = set()            # (device, serial number) that did not answer as a receiver
        self.raptor_on = set()          # drone numbers whose RAPTOR switch is on (never saved)
        self.switch_seq = 0
        self.switch_sent_t = 0.0
        self.team_seq, self.team_sent = 0, 0
        self.team_q = collections.deque()       # team command lines, one per listening window

    def set_raptor(self, num, on):
        with self.lock:
            (self.raptor_on.add if on else self.raptor_on.discard)(num)

    def switch_line(self):
        """The receiver command for the next switch frame (called right after a status frame)."""
        with self.lock:
            self.switch_seq = (self.switch_seq + 1) & 0xFF
            self.switch_sent_t = time.time()
            return "TX " + switch_frame(self.switch_seq, self.raptor_on).hex() + "\n"

    def team(self, cmd, on=(), x=0.0, y=0.0, z=0.0, yaw_deg=0.0):
        """Queue a team command. True when it was queued, False when `cmd` is not one.

        It goes out in the next TEAM_REPEAT listening windows, one copy each, so a single lost
        frame does not lose the command. The other side ignores a sequence number it has already
        acted on, so the repeats are safe."""
        if cmd not in TEAM_CMDS:
            return False
        with self.lock:
            self.team_seq = (self.team_seq + 1) & 0xFF
            line = "TX " + team_frame(self.team_seq, cmd, on, x, y, z, yaw_deg).hex() + "\n"
            for _ in range(TEAM_REPEAT):
                self.team_q.append(line)
        return True

    def team_line(self):
        """The next queued team command, or "" when none waits. One per listening window."""
        with self.lock:
            if not self.team_q:
                return ""
            self.team_sent += 1
            return self.team_q.popleft()

    def stop(self):
        self.quit.set()

    def connect(self):
        """Connect (top bar, with the base and the radio). Opening and searching happen in the thread."""
        with self.lock:
            self.note = ""
        self.on.set()

    def disconnect(self):
        """Disconnect: close the port, forget the last frame, and search for nothing until Connect."""
        self.on.clear()
        s = self.s
        if s is not None:
            try:
                s.close()               # the read in the thread returns at once
            except OSError:
                pass
        with self.lock:
            self.port, self.alive_t, self.frame, self.frame_t, self.rssi, self.snr = "", 0.0, None, 0.0, None, None
            self.ignored.clear()        # a new Connect searches every port again
            self.note = ""

    def candidates(self):
        want = self.port_of() or "auto"
        if want != "auto":
            return [want]
        out = []
        for p in list_ports.comports():
            key = (p.device, p.serial_number)
            if p.vid == ESPRESSIF and "ttyACM" in p.device and key not in self.ignored:
                out.append(p.device)
        present = {(p.device, p.serial_number) for p in list_ports.comports()}
        self.ignored &= present         # unplugged: try it again when it comes back
        return sorted(out)

    def run(self):
        from .link import port_holder
        while not self.quit.is_set():
            if not self.on.wait(0.2):           # Disconnected: open nothing, search for nothing
                continue
            devs = self.candidates()
            if not devs:
                with self.lock:
                    self.note = "No LoRa receiver found on this computer"
            for dev in devs:
                if self.quit.is_set():
                    return
                if not self.on.is_set():
                    break
                if not port_mod.is_tcp(dev) and self.port_of() in ("", "auto") and port_holder(dev):
                    continue            # someone else's (a console on the payload ESP, ...)
                self.read(dev)
            self.quit.wait(2)

    def open(self, dev):
        """The receiver: a serial port, or TCP to a simulator's mock receiver (port.py)."""
        if port_mod.is_tcp(dev):
            return port_mod.Tcp(dev, timeout=0.5)
        s = serial.Serial()
        s.port, s.baudrate, s.timeout = dev, 115200, 0.5
        s.dtr = s.rts = False           # opening must not reset an ESP32
        s.open()
        return s

    def read(self, dev):
        try:
            s = self.open(dev)
        except (serial.SerialException, OSError, ValueError) as e:
            with self.lock:
                self.note = f"{port_mod.text(dev)}: {e}" if port_mod.is_tcp(dev) else self.note
            return
        self.s = s
        opened, buf, known = time.time(), b"", False
        try:
            while not self.quit.is_set() and self.on.is_set():
                try:
                    chunk = s.read(512)
                except (serial.SerialException, OSError):
                    break
                buf += chunk
                *lines, buf = buf.split(b"\n")
                for raw in lines:
                    kind, val = parse_line(raw.decode(errors="replace").strip())
                    if kind is None:
                        continue
                    known = True
                    with self.lock:
                        self.port = dev
                        self.alive_t = time.time()
                        self.note = ""
                        f = decode(val[2]) if kind == "pkt" else None
                        if f is not None:
                            self.frame, self.frame_t, self.rssi, self.snr = f, time.time(), val[0], val[1]
                    if f is not None:
                        self.log(f, val[0], val[1])
                    if f is not None and f["version"] >= 2:
                        try:            # answer at once: the payload listens until its next frame
                            s.write(self.switch_line().encode())
                            team = self.team_line()
                            if team:
                                s.write(team.encode())
                        except (serial.SerialException, OSError):
                            break
                if not known and time.time() - opened > PROBE:
                    if self.port_of() in ("", "auto"):
                        self.ignored.add((dev, next((p.serial_number for p in list_ports.comports() if p.device == dev), None)))
                    return
                if known and time.time() - self.alive_t > PROBE:
                    break               # receiver went quiet: look for it again
        finally:
            s.close()
            self.s = None
            with self.lock:
                if self.port == dev:
                    self.port = ""
                if port_mod.is_tcp(dev) and self.on.is_set() and not known:
                    self.note = f"{port_mod.text(dev)} answered, but it is not a LoRa receiver"

    LOG_COLS = ("time,seq,lora_rssi_dbm,lora_snr_db,stream,fc_heard,fc_armed,esp_time,drone,on_wifi,wifi_rssi_dbm,"
                "session,report,poses_hz,delay_p50_ms,delay_p99_ms,delay_max_ms,since_last_ms,raptor_state,raptor_reason,raptor_laps,clock_behind")

    def log(self, f, rssi, snr):
        """One line per drone for every status frame (the payload sends one a second). The file is
        made on the first frame of each app start, in the app's log folder; a failure only stops the log."""
        try:
            if self.log_file is None:
                d = self.log_dir()
                if not d:
                    return
                os.makedirs(d, exist_ok=True)
                self.log_path = os.path.join(d, time.strftime("payload_link_%Y%m%d_%H%M%S.csv"))
                self.log_file = open(self.log_path, "a", buffering=1)
                self.log_file.write(self.LOG_COLS + "\n")
            t = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()) + f".{int(time.time() % 1 * 1000):03d}"
            esp = "gps" if f["gps_time"] else "real" if f["time_real"] else "own"
            v = lambda x: "" if x is None else str(x)
            for d in f["drones"] or [None]:
                head = f"{t},{f['seq']},{rssi:.1f},{snr:.1f},{int(f['stream'])},{int(f['fc'])},{int(f['armed'])},{esp}"
                if d is None:
                    self.log_file.write(head + "," * 14 + "\n")
                    continue
                r = d.get("raptor") or {}
                self.log_file.write(",".join([head, str(d["num"]), str(int(d["wifi"])), v(d["rssi"]), str(int(d["session"])),
                                              str(int(d["report"])), v(d["rate"]), v(d["p50"]), v(d["p99"]), v(d["max"]),
                                              v(d["since"]), v(r.get("state")), v(r.get("reason")), v(r.get("laps")),
                                              str(int(d.get("behind", False)))]) + "\n")
        except OSError:
            self.log_file = None
            self.log_dir = lambda: ""

    def view(self, names, now=None):
        """The control panel's status: receiver, payload, and one row per drone."""
        now = time.time() if now is None else now
        with self.lock:
            port, alive_t, f, ft, rssi, snr = self.port, self.alive_t, self.frame, self.frame_t, self.rssi, self.snr
            note = self.note
        linked = self.on.is_set()           # not `on`: that name is the RAPTOR switches, below
        rx = port and now - alive_t < PROBE
        age = now - ft if f else None
        heard = age is not None and age < STALE
        if not linked:
            state, text = "off", "Not connected"
        elif f is not None and not heard:       # before "looking": a payload that stopped is the news,
            state, text = "bad", f"Payload not heard for {age:.0f} s"   # even if the receiver went quiet too
        elif not rx:
            state, text = "warn", note or "Looking for the LoRa receiver"
        elif f is None:
            state, text = "warn", "Receiver ready, payload not heard yet"
        else:
            state, text = "good", "Payload heard"
        st = stream_text(f) if f else ""
        idle = "No poses: " + st[0].lower() + st[1:] if st not in ("Off", "") else "Stream off"
        rows = [drone_row(d, f["stream"], names, idle) for d in f["drones"]] if f else []
        if f and not heard:
            for r in rows:
                r["state"] = "off"      # old values, shown greyed
        with self.lock:
            on, sent_seq = set(self.raptor_on), self.switch_seq
        # our switch frames reach the ESP if it reports one of the last few we sent
        reaching = bool(f and heard and f["switch_fresh"] and f["switch_seq"] is not None
                        and (sent_seq - f["switch_seq"]) & 0xFF <= 3)
        for r, d in zip(rows, f["drones"] if f else []):
            r["raptorOn"] = d["num"] in on
            r["raptorS"], r["raptor"] = raptor_row(d, d["num"] in on, reaching)
            if f and not heard:
                r["raptorS"] = "off"
        if not f or not heard:
            rap = "Payload not heard: switches cannot reach the drones"
        elif f["version"] < 2:
            rap = "The payload ESP's firmware is too old for the RAPTOR switch"
        elif not reaching:
            rap = "Switch frames are not reaching the payload yet"
        else:
            rap = ""
        return {"state": state, "text": text, "on": linked, "port": port_mod.text(port) if rx else "",
                "log": self.log_path,
                "raptorNote": rap, "raptorReady": bool(f and heard and f["version"] >= 2),
                "age": "" if age is None else (f"{age:.1f} s ago" if age < 60 else f"{age / 60:.0f} min ago"),
                "signal": "" if rssi is None else f"{rssi:.0f} dBm, SNR {snr:.1f} dB",
                "stream": st,
                "fc": "" if f is None else ("Armed" if f["armed"] else "Disarmed") if f["fc"] else "Not heard",
                "time": "" if f is None else ("GPS" if f["gps_time"] else "Real" if f["time_real"] else "ESP's own clock"),
                "teamQueued": len(self.team_q), "teamSent": self.team_sent,
                "drones": rows}
