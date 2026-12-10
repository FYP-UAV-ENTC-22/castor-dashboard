"""What QGroundControl may send through the dashboard's radio (qgc.py and the link process)."""
import os, socket, struct, sys, threading, time
R = os.path.join(os.path.dirname(__file__), ".."); sys.path[:0] = [R, os.path.join(R, "tools")]
import pytest
from swarmgcs import params, qgc
from swarmgcs.px4 import mav
from test_link import H, burst_delays

DR = {1: {"armed": False, "t": 100}, 2: {"armed": True, "t": 100}, 3: {"armed": None, "t": 0}, 4: {"armed": False, "t": 50}}


def sent(m, v1=False):
    """A message as it arrives from QGroundControl."""
    return mav.MAVLink(None).parse_buffer(m.pack(mav.MAVLink(None, 255, 190), force_mavlink1=v1))[0]


def cmd(n, target=1, p1=0, *more):
    return sent(mav.MAVLink_command_long_message(target, 1, n, 0, p1, *more, *[0] * (6 - len(more))))


def pset(name, v=1.0, target=1):
    return sent(mav.MAVLink_param_set_message(target, 1, name.encode(), v, 9))


def test_what_passes():
    ok = lambda m, level: qgc.judge(m, level, DR, 102)[0]
    read = sent(mav.MAVLink_param_request_read_message(1, 1, b"MPC_XY_CRUISE", -1))
    ask = cmd(mav.MAV_CMD_REQUEST_MESSAGE, p1=148)
    for m in (read, ask, sent(mav.MAVLink_mission_request_list_message(1, 1, 1))):
        assert not ok(m, qgc.LOOK) and ok(m, qgc.ASK) and ok(m, qgc.PARAMS), m
    for m in (sent(mav.MAVLink_param_request_list_message(2, 1)), sent(mav.MAVLink_param_request_read_message(1, 1, b"", 5)),
              sent(mav.MAVLink_param_request_read_message(1, 1, b"_HASH_CHECK", -1)), pset("_HASH_CHECK")):
        assert qgc.about_all(m) and not ok(m, qgc.PARAMS), m            # answered from the copy, never by radio
    assert not qgc.about_all(read) and not qgc.about_all(pset("MPC_XY_CRUISE"))
    assert not ok(pset("MPC_XY_CRUISE"), qgc.ASK) and ok(pset("MPC_XY_CRUISE"), qgc.PARAMS)
    for target in (2, 3, 4, 0, 9):              # armed, never heard, silent for long, all at once, unknown
        assert not ok(pset("MPC_XY_CRUISE", target=target), qgc.PARAMS), target
    assert not ok(cmd(mav.MAV_CMD_REQUEST_MESSAGE, target=0), qgc.PARAMS)


def test_the_value_is_named():
    ints = mav.MAVLink(None).parse_buffer(qgc.pack(mav.MAVLink_param_set_message, struct.pack("<iBB16sB", 102, 1, 1, b"UXRCE_DDS_CFG", 6), 0))[0]
    assert qgc.judge(ints, 2, DR, 102) == (True, "sets UXRCE_DDS_CFG to 102") and qgc.judge(pset("MPC_XY_CRUISE", 2.5), 2, DR, 102)[1] == "sets MPC_XY_CRUISE to 2.5"


def test_nothing_that_moves_a_drone_passes():
    """Every command and every message MAVLink has, except the few on the list."""
    for n in mav.enums["MAV_CMD"]:
        if n in qgc.ASKS or n > 65535:
            continue
        for level in (0, 1, 2, 3):
            for p1 in (0, 1, 2, 3):
                assert not qgc.judge(cmd(n, 1, p1), level, DR, 102)[0] or (level == 3 and (n, p1) in ((241, 0), (241, 1), (246, 1))), n
            assert not qgc.judge(sent(mav.MAVLink_command_int_message(1, 1, 0, n, 0, 0, 0, 0, 0, 0, 0, 0, 0)), level, DR, 102)[0], n
    for n in qgc.ASKS:
        assert not qgc.judge(sent(mav.MAVLink_command_int_message(1, 1, 0, n, 0, 0, 0, 0, 0, 0, 0, 0, 0)), 2, DR, 102)[0]
    passed = set()
    for c in mav.mavlink_map.values():
        m = c.__new__(c)
        mav.MAVLink_message.__init__(m, c.id, c.msgname)
        m.target_system, m.command, m.param_id, m.param_index, m.param_type, m._msgbuf = 1, mav.MAV_CMD_COMPONENT_ARM_DISARM, "X", -1, 9, b"\xfe\x17" + bytes(40)
        for i in range(1, 8):
            setattr(m, f"param{i}", 0)
        if qgc.judge(m, qgc.CARE, DR, 102)[0]:
            passed.add(c.msgname)
    assert passed == qgc.READS | {"PARAM_SET"}


def test_calibration_and_restart():
    """Only at the highest level, only what moves nothing, and only on a drone that says it is disarmed."""
    cal, boot = mav.MAV_CMD_PREFLIGHT_CALIBRATION, mav.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN
    judge = lambda level, *c: qgc.judge(cmd(*c), level, DR, 102)
    for c, says in (((cal, 1, 1), "calibration"), ((cal, 1, 0, 1), "calibration"), ((cal, 1, 0, 0, 0, 0, 1), "calibration"), ((cal, 1, 0, 0, 0, 0, 4), "calibration"),
                    ((cal, 1), "calibration"), ((boot, 1, 1), "restart")):                  # all zeros: stop the calibration
        assert judge(qgc.CARE, *c) == (True, says) and judge(qgc.PARAMS, *c) == (False, says + " refused"), c
        for target in (2, 3, 4):                                                            # armed, never heard, silent for long
            ok, why = judge(qgc.CARE, c[0], target, *c[2:])
            assert not ok and why.startswith(says + " refused, "), why
    # ArduCopter's compassmot, which runs the motors; the motor controllers, with the last field; by temperature; the bootloader; shut down; only the camera or the computer
    for c in ((cal, 1, 0, 0, 0, 0, 0, 1), (cal, 1, 1, 0, 0, 0, 0, 1), (cal, 1, 0, 0, 0, 0, 0, 0, 1), (cal, 1, 1, 0, 0, 0, 0, 0, 1), (cal, 1, 3), (cal, 1, 0, 0, 0, 0, 3), (boot, 1, 3), (boot, 1, 2), (boot, 1, 0), (boot, 1, 1, 1),
              (boot, 1, 1, 0, 0, 0, 0, 20190226)):
        assert not judge(qgc.CARE, *c)[0], c


def test_refusals_are_answered():
    back = lambda m: mav.MAVLink(None).parse_buffer(qgc.refusal(m, 7))[0]
    a = back(cmd(mav.MAV_CMD_COMPONENT_ARM_DISARM, 2))
    assert (a.get_type(), a.get_srcSystem(), a.get_srcComponent(), a.command, a.result, a.target_system) == ("COMMAND_ACK", 2, 1, 400, mav.MAV_RESULT_DENIED, 255)
    a = back(pset("MPC_XY_CRUISE"))
    assert (a.get_type(), a.param_id, a.error) == ("PARAM_ERROR", "MPC_XY_CRUISE", mav.MAV_PARAM_ERROR_PERMISSION_DENIED)
    a = back(sent(mav.MAVLink_mission_count_message(1, 1, 5, 1)))
    assert (a.get_type(), a.type, a.mission_type) == ("MISSION_ACK", mav.MAV_MISSION_DENIED, 1)
    a = back(sent(mav.MAVLink_file_transfer_protocol_message(0, 1, 1, list(struct.pack("<HBBBBBBI", 41, 3, 4, 5, 0, 0, 0, 0)) + [0] * 239)))
    n, session, op, size, req = struct.unpack_from("<HBBBB", bytes(a.payload))
    assert (n, session, op, size, req, a.payload[12]) == (42, 3, 129, 1, 4, 1)
    assert qgc.refusal(sent(mav.MAVLink_heartbeat_message(6, 8, 0, 0, 4, 3)), 0) == b""


def test_frames_for_the_radio():
    rx = mav.MAVLink(None)
    m = rx.parse_buffer(qgc.frame(sent(mav.MAVLink_mission_request_list_message(3, 1, 2)), 300))[0]
    assert m.get_msgbuf()[0] == 0xFE and m.get_seq() == 44 and (m.target_system, m.target_component, m.mission_type) == (3, 1, 2)
    assert (m.get_srcSystem(), m.get_srcComponent()) == (255, 190)
    # an integer parameter travels in a float field; some are no number as a float and must keep their bits
    for v in (-5000000, -1, 0, 1, 102, 0x7F800001):
        raw = struct.pack("<iBB16sB", v if v < 2**31 else v - 2**32, 1, 1, b"UXRCE_DDS_CFG", 6)
        b = bytearray(mav.MAVLink_param_set_message(1, 1, b"UXRCE_DDS_CFG", 0.0, 6).pack(mav.MAVLink(None, 255, 190), force_mavlink1=True))
        b[6:6 + 23] = raw
        c = mav.x25crc(bytes(b[1:-2])); c.accumulate(bytes([168])); b[-2:] = struct.pack("<H", c.crc)
        out = qgc.frame(mav.MAVLink(None).parse_buffer(bytes(b))[0], 0)
        assert out[6:-2] == raw, v
        assert rx.parse_buffer(out)[0].param_id == "UXRCE_DDS_CFG"


class Qgc:
    """Plays QGroundControl: listens on the port, answers to whoever sends telemetry."""

    def __init__(self):
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.s.bind(("127.0.0.1", 0)); self.s.settimeout(.2)
        self.port, self.to, self.got, self.p, self.tx, self.stop = self.s.getsockname()[1], None, [], mav.MAVLink(None), mav.MAVLink(None, 255, 190), False
        self.p.robust_parsing = True
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        while not self.stop:
            try: d, self.to = self.s.recvfrom(65536)
            except OSError: continue
            self.got += self.p.parse_buffer(d) or []

    def send(self, m):
        self.s.sendto(m.pack(self.tx), self.to); self.tx.seq = (self.tx.seq + 1) % 256

    def has(self, ty, t=5):
        end = time.time() + t
        while time.time() < end:
            x = [m for m in self.got if m.get_type() == ty]
            if x: return x[-1]
            time.sleep(.05)
        raise AssertionError(ty)


@pytest.fixture
def q(tmp_path):
    q = Qgc(); h = H(tmp_path, param_dir=str(tmp_path / "params"), mirror=True, mirror_port=q.port, qgc=qgc.PARAMS)
    h.wait(lambda s: s["drones"][2]["armed"] is False and len(h.radio.rx) > 2 and q.to); q.h = h
    yield q
    q.stop = True; h.close()


def test_through_the_link(q):
    h = q.h
    seen = lambda ty: [m for m in h.radio.other if m.get_type() == ty]
    q.send(mav.MAVLink_param_request_read_message(2, 1, b"MPC_THR_HOVER", -1)); q.send(mav.MAVLink_param_set_message(2, 1, b"MPC_XY_CRUISE", 3.0, 9))
    q.send(mav.MAVLink_heartbeat_message(6, 8, 0, 0, 4, 3)); q.send(mav.MAVLink_command_long_message(2, 1, 400, 0, 1, 0, 0, 0, 0, 0, 0))
    q.send(mav.MAVLink_param_set_message(1, 1, b"MPC_XY_CRUISE", 4.0, 9))           # drone 1 is armed
    h.wait(lambda s: s["qgc"]["sent"] == 2 and s["qgc"]["refused"] == 2)
    a = q.has("COMMAND_ACK"); assert a.command == 400 and a.result == mav.MAV_RESULT_DENIED and a.get_srcSystem() == 2
    assert q.has("PARAM_ERROR").get_srcSystem() == 1
    time.sleep(.3)
    assert [m.param_id for m in seen("PARAM_REQUEST_READ")] == ["MPC_THR_HOVER"] and [(m.target_system, m.param_value) for m in seen("PARAM_SET")] == [(2, 3.0)]
    assert not seen("COMMAND_LONG") and all(m.get_msgbuf()[0] == 0xFE for m in h.radio.other)
    h.wait(lambda s: {("D2", "QGroundControl: sets MPC_XY_CRUISE to 3"), ("D2", "QGroundControl: arm or disarm refused"),
                      ("D1", "QGroundControl: change of MPC_XY_CRUISE refused, the drone is armed")} <= {(m[1], m[3]) for m in h.msgs})
    h.cfg["qgc"] = qgc.LOOK; h.c.send(("config", h.cfg)); time.sleep(.3); n = len(h.radio.other)
    q.send(mav.MAVLink_param_request_list_message(2, 1)); q.send(mav.MAVLink_param_request_read_message(2, 1, b"MPC_THR_HOVER", -1))
    time.sleep(.6); assert len(h.radio.other) == n


def test_a_flood_does_not_delay_corrections(q):
    h, stop = q.h, []

    def flood():
        i = 0
        while not stop:
            q.send(mav.MAVLink_param_request_read_message(2, 1, f"P_{i % 1200}".encode(), -1)); i += 1; time.sleep(.002)
    t0 = time.monotonic(); hb, n = h.radio.hb, len(h.base.sent); k = len(h.radio.other)
    threading.Thread(target=flood, daemon=True).start()
    end = time.time() + 10; h.wait(lambda s: time.time() > end, 14); stop.append(1)
    d = burst_delays(h, n); got = [len(m.get_msgbuf()) for m in h.radio.other[k:]]; dt = time.monotonic() - t0
    total = sum(got) + sum(len(x[2]) for x in h.radio.rx if x[0] > t0)
    print("delay ms", sorted(round(x, 1) for x in d), "requests", len(got), f"{sum(got) / dt:.0f} B/s, all {total / dt:.0f} B/s")
    assert len(d) >= 8 and max(d) < 250 and h.radio.hb - hb >= 8 and len(got) > 10 and total / dt < h.cfg["wire_limit"]


def values(n, seed=0):
    """Parameters of a drone: floats, integers with every bit pattern, and some that PX4 leaves out of its hash."""
    p = {f"P_{i:04}": (9, i * .25 + seed) if i % 3 else (6, -5000000 - i) for i in range(n - 2)}
    return dict(p, CAL_MAG0_XOFF=(9, .01), LND_FLIGHT_T_LO=(6, 7))


def test_copy_of_the_parameters(tmp_path):
    """Without a radio: loading, losses, changes, the check, the file."""
    import random
    from sim import hashed
    rnd, p, t = random.Random(1), values(400), 0.0
    pay = lambda n, raw, i: params.VALUE.pack(raw, len(p), i, n.encode(), p[n][0] if n in p else 5)
    raw = lambda n: struct.pack("<i" if p[n][0] == 6 else "<f", p[n][1])
    c, asked = params.Copy(str(tmp_path / "a.json")), [0]

    def run(c, loss=0.0, secs=600):
        nonlocal t
        end, said, late = t + secs, [], []
        while t < end and not (c.hash is not None and not c.check and not c.todo and not c.out and c.new is None):
            t += .05
            q = c.next(t)
            if q:
                asked[0] += 1
                n = q[0] or sorted(p)[q[1]]
                if rnd.random() >= loss:
                    late.append((t + .5, pay(n, struct.pack("<I", hashed(p)) if n == params.HASH else raw(n), 65535 if n == params.HASH else sorted(p).index(n))))
            while late and late[0][0] <= t:
                r = c.heard(late.pop(0)[1], t)
                if r: said.append(r)
            assert len(c.out) <= params.WINDOW
        return said
    assert not c.want(t) and run(c, .3) == ["loaded"] and c.exact and c.want(t)
    assert {n: v[:4] for n, v in c.vals.items()} == {n: raw(n) for n in p} and asked[0] < 750
    P = params.Params(str(tmp_path), []); P.d = {1: c}; P.save(); assert not c.dirty
    # the same drone next time: one question, and what is not in the hash is read again
    p["LND_FLIGHT_T_LO"] = (6, 8); c, asked[0] = params.Copy(c.path), 0
    assert not c.want(t) and run(c) == ["right"] and asked[0] == 3 and c.vals["LND_FLIGHT_T_LO"][:4] == raw("LND_FLIGHT_T_LO")
    # one parameter is changed: the drone says so, and the copy is checked by one question
    p["P_0001"] = (9, 99.0); asked[0] = 0; assert c.heard(pay("P_0001", raw("P_0001"), 3), t) == "" and c.check
    assert run(c) == ["right"] and asked[0] == 1 and c.dirty
    # changed while nobody listened: all again
    p["P_0004"] = (9, 98.0); t += 100; asked[0] = 0; assert not c.want(t) and run(c) == ["loaded"] and asked[0] > 400 and c.vals["P_0004"][:4] == raw("P_0004")
    # a PX4 that leaves something else out of its hash: the copy is still taken, and kept through a change
    p["P_0004"] = (9, 97.0); t += 100; real = globals()["hashed"] = hashed; hashed = lambda q: real({k: v for k, v in q.items() if k != "P_0002"}); c.want(t)
    assert run(c) == ["loaded"] and not c.exact
    p["P_0007"] = (9, 1.5); asked[0] = 0; c.heard(pay("P_0007", raw("P_0007"), 9), t); assert run(c) == ["right"] and asked[0] == 1
    (tmp_path / "b.json").write_text("{broken"); assert params.Copy(str(tmp_path / "b.json")).hash is None


def test_parameters_of_all_drones(q, tmp_path):
    """QGroundControl asks for everything at once; the drones are asked a little at a time, and it gets every value."""
    h = q.h; h.radio.params = {i: values(120, i) for i in (1, 2, 3)}
    for i in (1, 2, 3): q.send(mav.MAVLink_param_request_read_message(i, 1, b"_HASH_CHECK", -1)); q.send(mav.MAVLink_param_request_list_message(i, 1))
    h.wait(lambda s: sorted(s["qgc"]["params"].values()) == [(120, 120, True)] * 3, 60); time.sleep(1)
    got = {(m.get_srcSystem(), m.param_id): qgc.payload(m)[:4] for m in q.got if m.get_type() == "PARAM_VALUE"}
    for i in (1, 2, 3):
        for n, (ty, v) in h.radio.params[i].items(): assert got[i, n] == struct.pack("<i" if ty == 6 else "<f", v)
    assert sum(m[3] == "All 120 parameters loaded" for m in h.msgs) == 3 and not [m for m in h.radio.other if m.get_type() == "PARAM_REQUEST_LIST"]
    # asked again: answered from here
    n = len(h.radio.other); q.got.clear(); q.send(mav.MAVLink_param_request_list_message(2, 1)); time.sleep(1)
    r = [m for m in q.got if m.get_type() == "PARAM_VALUE"]
    assert all(m.get_msgbuf()[0] == 0xFD for m in r)            # QGroundControl ignores MAVLink 1
    assert len(r) == 121 and r[0].param_id == "_HASH_CHECK" and [m.param_index for m in r[1:]] == list(range(120)) and {m.param_count for m in r} == {120} and len(h.radio.other) == n
    # a change: goes to the drone, comes back, and the copy follows
    q.send(mav.MAVLink_param_set_message(2, 1, b"P_0001", 42.0, 9)); h.wait(lambda s: s["qgc"]["sent"] == 1); time.sleep(1.5)
    assert h.radio.params[2]["P_0001"] == (9, 42.0)
    import json
    assert any(params.name_of(bytes.fromhex(x)) == "P_0001" and struct.unpack("<f", bytes.fromhex(x)[:4])[0] == 42.0 for x in json.load(open(tmp_path / "params" / "drone2.json"))["vals"])


def test_setup_page(tmp_path, monkeypatch):
    """What the window says about it, and the switch."""
    from test_term import Win
    from swarmgcs import link
    w = Win(monkeypatch, tmp_path); class_ = type("C", (), {"send": lambda s, x: None})
    L = link.Link(dict(w.g.cfg, param_dir=str(tmp_path)), class_())
    try:
        page = next(i for i in w.items_all() if i.property("cat") is not None and i.metaObject().className().startswith("Setup"))
        w.w.setProperty("page", 7); page.setProperty("cat", 6)        # Setup (last in the rail) -> Program, last in its list
        s = L.snapshot(); s["qgc"] = {"t": time.monotonic(), "sent": 104, "refused": 3, "params": {1: (970, 970, True), 2: (412, 969, False)}}
        w.pipes[0][1].send(s); w.until(lambda: w.g.top["qgc"] == "Connected, only looks")
        assert w.g.saveCfg({"qgc": 2}) == ""; w.pipes[0][1].send(dict(s, msgs=[])); w.until(lambda: w.g.top["qgc"] == "Connected, 104 sent to the drones, 3 refused")
        assert w.g.top["params"] == "Drone 1 all 970,  Drone 2 412 of 969" and w.find("Parameters loaded"); w.spin(.2)
        if os.environ.get("SHOTS"): w.w.grabWindow().save(os.environ["SHOTS"] + "/setup_qgc.png")
        assert not [x for x in w.warnings if ".qml" in x], w.warnings
    finally:
        w.close()


def test_settings_of_the_one_in_the_window(tmp_path):
    """It never takes the dashboard's radio or another serial adapter, whatever its own settings say; the rest is the person's."""
    from PySide6.QtCore import QSettings
    from swarmgcs import qgcwin
    ini = lambda: QSettings(os.path.join(tmp_path, qgcwin.INI), QSettings.IniFormat)
    qgcwin.settings(str(tmp_path), 14550, (1000, 600))
    s = ini()
    assert s.value("AutoConnect/autoConnectSiKRadio", type=bool) is False and s.value("AutoConnect/autoConnectRTKGPS", type=bool) is False
    assert s.value("AutoConnect/autoConnectUDP", type=bool) is True and s.value("AutoConnect/udpListenPort", type=int) == 14550
    assert s.value("AutoConnect/autoConnectPixhawk", type=bool) is True and s.value("MainWindowState/width", type=int) == 1000
    for k, v in (("AutoConnect/autoConnectSiKRadio", True), ("AutoConnect/autoConnectPixhawk", False), ("audioMuted", False), ("mine", "kept")):
        s.setValue(k, v)
    s.sync()
    del s
    qgcwin.settings(str(tmp_path), 14551)
    s = ini()
    assert s.value("AutoConnect/autoConnectSiKRadio", type=bool) is False and s.value("AutoConnect/udpListenPort", type=int) == 14551
    assert s.value("AutoConnect/autoConnectPixhawk", type=bool) is False and s.value("audioMuted", type=bool) is False and s.value("mine") == "kept"
