import os, sys, time, multiprocessing as mp, statistics
R = os.path.join(os.path.dirname(__file__), ".."); sys.path[:0] = [R, os.path.join(R, "tools")]
import pytest
from sim import Base, Radio
from swarmgcs import config, rtcm
from swarmgcs.link import link_main


class H:
    def __init__(self, tmp, **kw):
        self.base, self.radio = Base(), Radio(**kw)
        self.cfg = dict(config.DEFAULTS, base_host="127.0.0.1", base_port=self.base.port, radio_port=self.radio.path, log_dir=str(tmp), mirror=False)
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


def test_filter_keeps_base_position(h):
    h.cfg["rtcm_drop"] = [1107, 1117, 1006]; h.c.send(("config", h.cfg)); h.wait(lambda s: len(h.radio.rx) > 8, 15)
    h.radio.rx.clear(); h.wait(lambda s: len(h.radio.rx) > 25, 20)
    ids = {rtcm.msg_id(f) for _, _, d, _ in h.radio.rx for f in rtcm.Framer().feed(d)}
    assert not ids & {1107, 1117} and 1006 in ids and 1002 in ids


def test_link_loss_and_logs(tmp_path):
    h = H(tmp_path, loss=.2)
    h.wait(lambda s: s["drones"][1]["loss"] and s["drones"][1]["loss"] > 5, 12)
    h.close(); d = next(tmp_path.iterdir()); names = {p.name for p in d.iterdir()}
    assert {"telemetry.tlog", "base.rtcm3", "drones.csv", "events.csv"} <= names
    from pymavlink import mavutil
    m = mavutil.mavlink_connection(str(d / "telemetry.tlog")); assert m.recv_match(type="GPS_RAW_INT") is not None
    assert len(rtcm.Framer().feed((d / "base.rtcm3").read_bytes())) > 5
    # replay of that log
    import threading
    a, b = mp.Pipe(); from swarmgcs.link import Link
    L = Link(dict(h.cfg, radio_port=f"replay:{d/'telemetry.tlog'}", log_dir=str(tmp_path / "r")), b)
    threading.Thread(target=L.run, daemon=True).start(); L.command(("connect", L.cfg, ["radio"])); time.sleep(3)
    assert L.drones[1]["t"] and L.drones[1]["fix"] == 6; L.quit.set()
