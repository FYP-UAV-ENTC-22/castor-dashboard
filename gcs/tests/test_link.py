import os, sys, time, multiprocessing as mp, statistics
R = os.path.join(os.path.dirname(__file__), ".."); sys.path[:0] = [R, os.path.join(R, "tools")]
import pytest
from sim import Base, Radio
from swarmgcs import config, rtcm
from swarmgcs.link import link_main


class H:
    def __init__(self, tmp, loss=0.0, **kw):
        self.base, self.radio = Base(), Radio(loss=loss)
        self.cfg = dict(config.DEFAULTS, base_host="127.0.0.1", base_port=self.base.port, radio_port=self.radio.path, log_dir=str(tmp), **dict({"mirror": False}, **kw))
        self.c, ch = mp.get_context("spawn").Pipe()
        self.p = mp.get_context("spawn").Process(target=link_main, args=(self.cfg, ch), daemon=True); self.p.start(); ch.close()
        self.c.send(("connect", self.cfg, ["base", "radio"])); self.msgs = []; self.s = None

    def wait(self, f, t=8):
        end = time.time() + t
        while time.time() < end:
            if self.c.poll(.1):
                self.s = self.c.recv(); self.msgs += self.s["msgs"]
                if f(self.s): return self.s
        raise AssertionError((self.s["base"], self.s["radio"], self.s["rtcm"]))

    def close(self):
        self.base.stop = self.radio.stop = True
        try: self.c.send(("quit",))
        except OSError: pass
        self.p.join(5); assert not self.p.is_alive()


@pytest.fixture
def h(tmp_path):
    x = H(tmp_path); yield x; x.close()


def burst_delays(h, a):
    """delay from base send to the last byte of that burst reaching the radio"""
    rx, out = h.radio.rx, []
    stream = rtcm.Framer()
    got = {}
    for t, fl, d, magic in rx:
        assert magic == 0xFE
        for f in stream.feed(d): got.setdefault(f, t)
    for t, fs in h.base.sent[a:-1]:
        assert all(f in got for f in fs), "lost frames"
        out.append((max(got[f] for f in fs) - t) * 1000)
    return out


def test_all_frames_delivered_fast(h):
    h.wait(lambda s: s["radio"]["state"] == "connected" and s["base"]["state"] == "connected" and len(h.radio.rx) > 2)
    n = len(h.base.sent); end = time.time() + 8
    h.wait(lambda s: time.time() > end, 12)
    d = burst_delays(h, n); print("delay ms", sorted(round(x, 1) for x in d))
    assert len(d) >= 6 and max(d) < 150 and h.radio.hb >= 4
    assert 500 < h.s["rtcm"]["wire"] < 700
    for i in (1, 2, 3): assert h.s["drones"][i]["fix"] == h.radio.fix[i] and h.s["drones"][i]["loss"] == 0
    assert h.s["drones"][2]["mode"] == "Hold" and h.s["drones"][1]["armed"]
    assert any("CPU load too high" in m[3] for m in h.msgs) and any("accuracy low" in m[3] for m in h.msgs)
    assert h.s["drones"][4]["t"] == 0


def test_frozen_ui_does_not_stop_rtcm(h):
    h.wait(lambda s: len(h.radio.rx) > 2)
    n = len(h.base.sent); time.sleep(12)              # nobody reads the pipe
    d = burst_delays(h, n)
    assert len(d) >= 10 and max(d) < 150


def test_base_drop_and_silent_hang(h):
    h.wait(lambda s: len(h.radio.rx) > 2)
    h.base.drop(); h.wait(lambda s: s["base"]["state"] != "connected", 4)
    h.wait(lambda s: s["base"]["state"] == "connected", 5); n = len(h.radio.rx)
    h.wait(lambda s: len(h.radio.rx) > n, 5)
    h.base.mute = True; h.wait(lambda s: s["base"]["state"] == "waiting", 12)
    h.base.mute = False; n = len(h.radio.rx); h.wait(lambda s: len(h.radio.rx) > n + 2, 8)


def test_radio_unplug_replug(h):
    h.wait(lambda s: s["drones"][1]["t"])
    old = h.radio; os.close(old.sl); old.stop = True; time.sleep(.3); os.close(old.m)
    h.wait(lambda s: s["radio"]["state"] == "waiting", 5)
    h.radio = Radio(); h.cfg["radio_port"] = h.radio.path
    h.c.send(("connect", h.cfg, ["radio"])); h.wait(lambda s: len(h.radio.rx) > 2 and s["drones"][2]["t"], 6)


def test_everything_reconnects_by_itself(tmp_path):
    """Connect once; then base and radio come and go with no further command."""
    link = str(tmp_path / "radio")
    h = H(tmp_path); h.cfg["radio_port"] = link; h.c.send(("connect", h.cfg, ["radio"]))
    h.wait(lambda s: s["radio"]["state"] == "waiting", 5)             # radio absent
    os.symlink(h.radio.path, link)
    h.wait(lambda s: s["radio"]["state"] == "connected" and s["drones"][1]["t"], 5)
    for _ in range(3):                                                # unplug and replug
        old = h.radio; old.stop = True; os.close(old.sl); time.sleep(.2); os.close(old.m); os.unlink(link)
        h.wait(lambda s: s["radio"]["state"] == "waiting", 5); time.sleep(1)
        h.radio = Radio(); os.symlink(h.radio.path, link); t = time.monotonic()
        h.wait(lambda s: s["radio"]["state"] == "connected" and s["drones"][2]["t"] > t and len(h.radio.rx) > 2, 6)
    port = h.base.port; h.base.stop = True; h.base.drop(); h.base.s.close()   # base powered off
    h.wait(lambda s: s["base"]["state"] == "waiting", 6); time.sleep(3)
    h.base = Base(port); n = len(h.radio.rx)
    h.wait(lambda s: s["base"]["state"] == "connected" and len(h.radio.rx) > n + 2, 6)
    h.close()


def test_started_before_base(tmp_path):
    h = H(tmp_path); p = h.base.port; h.base.stop = True; h.base.drop(); h.base.s.close()
    h.wait(lambda s: s["base"]["state"] == "waiting", 5); h.base = Base(p)
    h.wait(lambda s: s["base"]["state"] == "connected" and s["rtcm"]["bps"] > 0, 5); h.close()


def test_heading_without_position():
    from swarmgcs.link import Link
    from swarmgcs.px4 import mav
    class C:
        def send(s, x): pass
    L = Link(dict(config.DEFAULTS, mirror=False), C()); tx, rx = mav.MAVLink(None, 2, 1), mav.MAVLink(None)
    for m, want in ((mav.MAVLink_vfr_hud_message(0, 0, 271, 0, 0, 0), 271), (mav.MAVLink_attitude_message(0, 0, 0, -1.5707963, 0, 0, 0), 270)):
        L._on_msg(rx.parse_buffer(m.pack(tx))[0], 0); assert abs(L.drones[2]["hdg"] - want) < .1 and L.drones[2]["t_hdg"] and not L.drones[2]["t_pos"]


def test_messages_pymavlink_does_not_know_are_not_lost():
    """PX4 sends newer ones (its list of flight modes). They are passed on, and count as received."""
    import socket, struct
    from swarmgcs.link import Link
    from swarmgcs.px4 import mav
    class C:
        def send(s, x): pass
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.bind(("127.0.0.1", 0)); u.settimeout(1)
    L = Link(dict(config.DEFAULTS, mirror_port=u.getsockname()[1]), C()); tx, rx = mav.MAVLink(None, 2, 1), mav.MAVLink(None); sent = []
    for n in range(20):
        tx.seq = n; b = mav.MAVLink_heartbeat_message(2, 12, 0, 0, 4, 3).pack(tx)
        if n % 2: b = struct.pack("<BBBBBBB", 0xFD, 5, 0, 0, n, 2, 1) + (435).to_bytes(3, "little") + b"hello" + b"\1\2"
        sent.append(b)
        for m in rx.parse_buffer(b): L._on_msg(m, 0)
    assert L.drones[2]["loss"] == 0 and len(L.drones[2]["hist"]) == 20 and [u.recv(999) for _ in sent] == sent


def test_filter_keeps_base_position(h):
    h.cfg["rtcm_drop"] = [1107, 1117, 1006]; h.c.send(("config", h.cfg)); h.wait(lambda s: len(h.radio.rx) > 8, 15)
    h.radio.rx.clear(); h.wait(lambda s: len(h.radio.rx) > 25, 20)
    ids = {rtcm.msg_id(f) for _, _, d, _ in h.radio.rx for f in rtcm.Framer().feed(d)}
    assert not ids & {1107, 1117} and 1006 in ids and 1002 in ids


def test_link_loss_and_logs(tmp_path):
    h = H(tmp_path, loss=.2)
    end = time.time() + 6
    h.wait(lambda s: time.time() > end and s["drones"][1]["loss"] > 5 and s["drones"][1]["fix"] == 6, 15)
    h.close(); d = next(tmp_path.iterdir()); names = {p.name for p in d.iterdir()}
    assert {"telemetry.tlog", "base.rtcm3", "drones.csv", "events.csv"} <= names
    from pymavlink import mavutil
    m = mavutil.mavlink_connection(str(d / "telemetry.tlog")); assert m.recv_match(type="GPS_RAW_INT") is not None
    assert len(rtcm.Framer().feed((d / "base.rtcm3").read_bytes())) > 5
    # replay of that log
    import threading
    a, b = mp.Pipe(); from swarmgcs.link import Link
    L = Link(dict(h.cfg, radio_port=f"replay:{d/'telemetry.tlog'}", log_dir=str(tmp_path / "r")), b)
    threading.Thread(target=L.run, daemon=True).start(); L.command(("connect", L.cfg, ["radio"])); time.sleep(6)
    assert L.drones[1]["t"] and L.drones[1]["fix"] == 6; L.quit.set()
