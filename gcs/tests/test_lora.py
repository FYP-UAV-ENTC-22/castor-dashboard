import os, pty, struct, sys, time, tty, multiprocessing as mp
os.environ["QT_QPA_PLATFORM"] = "offscreen"
R = os.path.abspath(os.path.join(os.path.dirname(__file__), "..")); sys.path[:0] = [R]
from swarmgcs import lora

NAMES = ["Drone 1", "Drone 2", "Drone 3", "Drone 4"]


def frame(drones, stream=True, real=True, seq=7, fc=True, test=False, enabled=True, armed=False, gps=False):
    """The payload ESP's status frame (main/lora_link.cpp)."""
    flags = (1 if stream else 0) | (2 if real else 0) | (4 if fc else 0) | (8 if test else 0) | (16 if enabled else 0) | \
            (32 if armed else 0) | (64 if gps else 0)
    b = struct.pack("<BBHBB", 0xCA, 1, seq, flags, len(drones))
    for d in drones:
        t = lambda v: 0xFFFF if v is None else round(v * 10)
        f = (1 if d.get("wifi", True) else 0) | (2 if d.get("session", True) else 0) | (4 if d.get("report", True) else 0) | \
            (8 if d.get("p50") is not None else 0)
        b += struct.pack("<BBbBHHHH", d["num"], f, d.get("rssi", -52), d.get("rate", 71),
                         t(d.get("p50")), t(d.get("p99")), t(d.get("max")), d.get("since", 5))
    return b


def frame2(drones, switch_mask=0, switch_fresh=True, switch_seq=0, **k):
    """Status frame v2: v1's fields + RAPTOR switch echo + per drone state/reason/laps."""
    v1 = frame(drones, **k)
    b = bytearray(v1[:6]); b[1] = 2
    b += bytes([switch_mask, 1 if switch_fresh else 0, switch_seq])
    for i, d in enumerate(drones):
        rec = bytearray(v1[6 + 12 * i: 18 + 12 * i])
        r = d.get("raptor")
        if r is not None:
            rec[1] |= 16
        rec += bytes([r[0], r[1], r[2], 0]) if r is not None else bytes(4)
        b += rec
    return bytes(b)


GOOD = [{"num": 1, "p50": 1.6, "p99": 9.5, "max": 27.7}, {"num": 2, "rssi": -61, "p50": 2.1, "p99": 25.0, "max": 115.0},
        {"num": 3, "wifi": False, "session": False, "report": False, "rssi": 0, "rate": 0, "since": 0xFFFF}]


def test_decode_and_rows():
    f = lora.decode(frame(GOOD))
    assert f["seq"] == 7 and f["stream"] and f["time_real"] and len(f["drones"]) == 3
    d1, d2, d3 = f["drones"]
    assert d1 == {"num": 1, "wifi": True, "session": True, "report": True, "rssi": -52, "rate": 71,
                  "p50": 1.6, "p99": 9.5, "max": 27.7, "since": 5, "raptor": None, "behind": False, "flight_test": None}
    assert d3["rssi"] is None and d3["since"] is None and d3["p99"] is None
    r1, r2, r3 = (lora.drone_row(d, True, NAMES) for d in f["drones"])
    assert (r1["state"], r1["link"], r1["rate"], r1["p99"], r1["max"], r1["wifi"]) == ("good", "Connected", "71 Hz", "9.5 ms", "27.7 ms", "-52 dBm")
    assert r2["p99S"] == "warn" and r2["maxS"] == "warn" and r2["max"] == "115 ms"
    assert (r3["state"], r3["link"], r3["p99"]) == ("bad", "Not on castor-wifi", "--")
    # a drone on an older release sends no delay: the rest still shows
    old = lora.decode(frame([{"num": 2}]))["drones"][0]
    assert old["p99"] is None and lora.drone_row(old, True, NAMES)["state"] == "good"
    assert lora.drone_row(dict(d1, rate=30), True, NAMES)["link"] == "Few poses"
    assert lora.drone_row(d1, False, NAMES)["state"] == "off"
    assert lora.decode(b"\xca\x04" + bytes(10)) is None and lora.decode(frame(GOOD)[:20]) is None and lora.decode(b"") is None
    st = lambda **k: lora.stream_text(lora.decode(frame([], **k)))
    assert st() == "On" and st(test=True) == "On, test pose" and st(enabled=False, stream=False) == "Off"
    assert st(stream=False, fc=False) == "No flight controller"
    assert st(stream=False) == "Waiting for the flight controller's position (GPS)"
    assert lora.decode(frame([], armed=True, gps=True))["gps_time"]
    assert lora.parse_line("ALIVE castor-lora-ground rx=3 crc=0 tx=0") == ("alive", None)
    assert lora.parse_line("PKT -61.0 9.5 ca01") == ("pkt", (-61.0, 9.5, b"\xca\x01"))
    assert lora.parse_line("PKT junk") == (None, None) and lora.parse_line("S t=1 bw=20") == (None, None)


def test_raptor_frames_and_rows():
    assert lora.switch_frame(5, {1, 3}) == bytes([0xCB, 1, 5, 0b101]) and lora.switch_frame(300, set()) == bytes([0xCB, 1, 44, 0])
    drones = [dict(GOOD[0], raptor=(3, 0, 2)), dict(GOOD[1], raptor=(1, 6, 0)), dict(GOOD[2])]
    f = lora.decode(frame2(drones, switch_mask=1, switch_seq=9))
    assert f["version"] == 2 and f["switch_mask"] == 1 and f["switch_fresh"] and f["switch_seq"] == 9
    d1, d2, d3 = f["drones"]
    assert d1["p99"] == 9.5 and d1["raptor"] == {"state": 3, "reason": 0, "laps": 2}   # v1 fields still right
    assert d2["raptor"]["reason"] == 6 and d3["raptor"] is None
    assert lora.raptor_row(d1, True, True) == ("good", "Flying the 8, lap 3")
    assert lora.raptor_row(d2, True, True) == ("bad", "Refused: too low (under 1.5 m) (switch off to clear)")
    assert lora.raptor_row(d3, False, True)[1] == "--"                  # not on Wi-Fi, no report
    off = dict(d1, raptor={"state": 0, "reason": 0, "laps": 0})
    assert lora.raptor_row(off, False, True) == ("off", "Off")
    assert lora.raptor_row(off, True, True) == ("warn", "Switch on, waiting for the drone")
    assert lora.raptor_row(off, True, False) == ("warn", "Switch on, not reaching the payload")
    ab = dict(d1, raptor={"state": 6, "reason": 10, "laps": 4})
    assert lora.raptor_row(ab, True, True) == ("bad", "Aborted: PX4 left RAPTOR (switch off to clear)")
    assert lora.decode(frame2(drones)[:30]) is None                     # cut short
    assert lora.decode(frame(GOOD))["switch_mask"] is None              # v1: no switch echo


def test_switch_frame_answers_each_status_frame():
    m, path = fake_receiver()
    link = lora.LoraLink(lambda: path)
    link.start()
    link.connect()                      # nothing is opened until the top bar's Connect
    got = b""
    def read_tx(t=3.0):
        nonlocal got
        end = time.time() + t
        while b"\n" not in got and time.time() < end:
            try:
                got += os.read(m, 256)
            except BlockingIOError:
                time.sleep(.02)
        line, _, got = got.partition(b"\n")
        return line.decode()
    os.set_blocking(m, False)
    try:
        end = time.time() + 5
        while link.view(NAMES)["state"] != "warn" and time.time() < end:
            os.write(m, b"ALIVE castor-lora-ground rx=0 crc=0 tx=0\n")
            time.sleep(.2)
        drones = [dict(GOOD[0], raptor=(0, 0, 0)), dict(GOOD[1], raptor=(0, 0, 0))]
        os.write(m, f"PKT -63.0 9.8 {frame(GOOD).hex()}\n".encode())       # v1 payload firmware: nothing sent back
        time.sleep(.4)
        assert read_tx(0.3) == ""
        link.set_raptor(2, True)
        os.write(m, f"PKT -63.0 9.8 {frame2(drones, switch_fresh=False).hex()}\n".encode())
        line = read_tx()
        assert line.startswith("TX cb01") and line.endswith("02"), line   # drone 2 on
        seq = int(line[7:9], 16)
        v = link.view(NAMES)
        assert v["raptorReady"] and v["drones"][1]["raptorOn"] and not v["drones"][0]["raptorOn"]
        assert v["raptorNote"] == "Switch frames are not reaching the payload yet"   # none heard there yet
        os.write(m, f"PKT -63.0 9.8 {frame2(drones, switch_mask=2, switch_seq=seq).hex()}\n".encode())
        line = read_tx()
        time.sleep(.1)
        v = link.view(NAMES)
        assert v["raptorNote"] == "" and v["drones"][1]["raptor"] == "Switch on, waiting for the drone"
        link.set_raptor(2, False)
        os.write(m, f"PKT -63.0 9.8 {frame2(drones).hex()}\n".encode())
        assert read_tx().endswith("00")                                    # all off is sent too
    finally:
        link.stop(); link.join(3); os.close(m)


def fake_receiver():
    """A pty that talks like firmware/lora_ground."""
    m, s = pty.openpty()
    tty.setraw(s)
    return m, os.ttyname(s)


def test_reader_states(tmp_path):
    m, path = fake_receiver()
    link = lora.LoraLink(lambda: path, lambda: str(tmp_path / "logs"))
    assert link.view(NAMES)["state"] == "off"            # "off" now means Disconnected
    link.start()
    link.connect()
    try:
        end = time.time() + 5           # like the receiver, repeat: opening the port drops what was waiting
        while not link.view(NAMES)["port"] and time.time() < end:       # until the receiver is found
            os.write(m, b"CASTOR-LORA-GROUND 1 B2B connector kit\nALIVE castor-lora-ground rx=0 crc=0 tx=0\n")
            time.sleep(.2)
        v = link.view(NAMES)
        assert v["text"] == "Receiver ready, payload not heard yet" and v["drones"] == []
        os.write(m, f"PKT -63.0 9.8 {frame(GOOD).hex()}\n".encode())
        end = time.time() + 5
        while link.view(NAMES)["state"] != "good" and time.time() < end:
            time.sleep(.05)
        v = link.view(NAMES)
        assert v["state"] == "good" and v["signal"] == "-63 dBm, SNR 9.8 dB" and v["stream"] == "On" and v["time"] == "Real"
        assert v["fc"] == "Disarmed"
        assert [r["state"] for r in v["drones"]] == ["good", "good", "bad"]
        late = link.view(NAMES, now=time.time() + 6)            # receiver silent, payload too
        assert late["state"] == "bad" and late["drones"][0]["state"] == "off"    # a payload that stopped
        os.write(m, b"ALIVE castor-lora-ground rx=1 crc=0 tx=0\n")
        time.sleep(.3)
        os.write(m, f"PKT -63.0 9.8 {frame(GOOD, stream=False).hex()}\n".encode())
        end = time.time() + 5
        while link.view(NAMES)["stream"] != "Waiting for the flight controller's position (GPS)" and time.time() < end:
            time.sleep(.05)
        w = link.view(NAMES)
        assert w["drones"][0]["state"] == "off" and w["drones"][0]["link"] == "No poses: waiting for the flight controller's position (GPS)"
        stale = link.view(NAMES, now=link.frame_t + 6)
        assert stale["state"] in ("bad", "off") and all(r["state"] == "off" for r in stale["drones"])
        # every frame logged, one line per drone
        assert stale["log"].startswith(str(tmp_path / "logs" / "payload_link_"))
        lines = open(stale["log"]).read().splitlines()
        assert lines[0] == lora.LoraLink.LOG_COLS and len(lines) == 1 + 3 * 2
        row = dict(zip(lines[0].split(","), lines[1].split(",")))
        assert (row["drone"], row["poses_hz"], row["delay_p50_ms"], row["delay_p99_ms"], row["delay_max_ms"], row["lora_rssi_dbm"]) == \
            ("1", "71", "1.6", "9.5", "27.7", "-63.0")
        assert dict(zip(lines[0].split(","), lines[3].split(",")))["delay_p99_ms"] == ""      # drone 3: none
    finally:
        link.stop(); link.join(3); os.close(m)


def test_auto_skips_other_ports(monkeypatch):
    class P:
        def __init__(s, dev, vid, sn): s.device, s.vid, s.serial_number = dev, vid, sn
    ports = [P("/dev/ttyACM0", 0x303A, "B8:1F"), P("/dev/ttyUSB0", 0x0403, "x"), P("/dev/ttyACM1", 0x2DAE, "px4")]
    monkeypatch.setattr(lora.list_ports, "comports", lambda: ports)
    link = lora.LoraLink(lambda: "auto")
    assert link.candidates() == ["/dev/ttyACM0"]          # Espressif USB only, not radios or flight controllers
    link.ignored.add(("/dev/ttyACM0", "B8:1F"))
    assert link.candidates() == []
    ports.pop(0)
    link.candidates()
    assert link.ignored == set()                           # unplugged: forgotten


def test_control_page(tmp_path, monkeypatch):
    from swarmgcs import config, app as A
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtCore import QUrl, qInstallMessageHandler
    m, path = fake_receiver()
    monkeypatch.setattr(config, "load", lambda: dict(config.DEFAULTS, lora_port=path, mirror=False, autoconnect=False,
                                                     log_dir=str(tmp_path / "l")))
    warnings = []; qInstallMessageHandler(lambda t, c, msg: warnings.append(msg))
    QQuickStyle.name() == "Basic" or QQuickStyle.setStyle("Basic"); app = QGuiApplication.instance() or QGuiApplication([])
    conn, other = mp.Pipe()
    g = A.Bridge(conn)
    e = QQmlApplicationEngine(); e.rootContext().setContextProperty("gcs", g)
    e.load(QUrl.fromLocalFile(os.path.join(R, "swarmgcs/qml/Main.qml"))); assert e.rootObjects(), warnings
    try:
        w = e.rootObjects()[0]; w.setProperty("page", 0)      # Control, first in the rail
        g.toggle("lora")                # the top bar's Connect: with autoconnect off nothing is open
        assert g.top["lora"]["on"] and g.top["anyOn"] and not g.top["allOn"]
        end = time.time() + 6
        while g.ctrl["state"] != "good" and time.time() < end:
            os.write(m, f"ALIVE castor-lora-ground rx=1 crc=0 tx=0\nPKT -63.0 9.8 {frame(GOOD).hex()}\n".encode())
            for _ in range(10):
                app.processEvents(); time.sleep(.02)
        assert g.ctrl["state"] == "good" and len(g.ctrl["drones"]) == 3
        os.write(m, f"PKT -63.0 9.8 {frame2([dict(GOOD[0], raptor=(3, 0, 1)), GOOD[1], GOOD[2]]).hex()}\n".encode())
        g.setRaptor(1, True)
        end = time.time() + 4
        while not g.ctrl.get("raptorReady") and time.time() < end:
            app.processEvents(); time.sleep(.02)
        assert g.ctrl["drones"][0]["raptorOn"] and g.ctrl["drones"][0]["raptor"].startswith("Flying the 8")
        for _ in range(20):
            app.processEvents(); time.sleep(.02)
        w.grabWindow().save(os.environ.get("SHOT", str(tmp_path / "ctrl.png")))
        assert not [x for x in warnings if "Control.qml" in x], warnings
    finally:
        g.lora.stop(); os.close(m)


def test_clock_not_synced():
    d = {"num": 1, "wifi": True, "rssi": -60, "session": True, "report": True, "rate": 70,
         "p50": None, "p99": None, "max": None, "since": 12, "behind": True}
    r = lora.drone_row(d, True, NAMES)
    assert (r["state"], r["link"], r["p99"], r["p99S"]) == ("warn", "Clock behind the ESP", "clock?", "warn")
    assert lora.drone_row(dict(d, behind=False), True, NAMES)["state"] == "good"     # older release: no delay, no flag
    # decoded from the frame's per-drone bit5
    f = struct.pack("<BBHBB", 0xCA, 1, 1, 1, 1) + struct.pack("<BBbBHHHH", 1, 1 | 2 | 4 | 32, -60, 70, 0xFFFF, 0xFFFF, 0xFFFF, 5)
    assert lora.decode(f)["drones"][0]["behind"] is True
    r = lora.drone_row(dict(d, p50=2.0, p99=8.0, max=12.0, behind=False), True, NAMES)
    assert (r["state"], r["link"], r["p99"]) == ("good", "Connected", "8.0 ms")


def test_team_frame_and_queue():
    """The team command frame (0xCC), and that one copy goes out per listening window."""
    f = lora.team_frame(7, "goal", (1, 3), 2.5, -1.25, 1.0, 90.0)
    assert len(f) == 13
    magic, ver, seq, cmd, mask, x, y, z, yaw = struct.unpack("<BBBBBhhhh", f)
    assert (magic, ver, seq, cmd, mask) == (0xCC, 1, 7, lora.TEAM_CMDS["goal"], 0b101)
    assert (x, y, z, yaw) == (250, -125, 100, 900)          # cm and tenths of a degree
    assert lora.team_frame(1, "takeoff")[3] == lora.TEAM_CMDS["takeoff"]

    link = lora.LoraLink(lambda: "auto")                    # never started: only the queue is tested
    assert not link.team("nonsense")
    assert link.team("takeoff")
    lines = [link.team_line() for _ in range(lora.TEAM_REPEAT + 1)]
    assert lines[-1] == "" and all(line == lines[0] for line in lines[:-1])      # one per window, then none
    assert lines[0].startswith("TX cc01") and link.view(NAMES)["teamSent"] == lora.TEAM_REPEAT
    assert link.team("goal", (), 1.0, 2.0, 3.0, 0.0)
    assert link.view(NAMES)["teamQueued"] == lora.TEAM_REPEAT


def test_team_commands_are_refused_on_real_hardware(tmp_path, monkeypatch):
    """The real payload ESP32 carries the switch frame only, so the panel is for a simulator."""
    import json
    from PySide6.QtGui import QGuiApplication
    monkeypatch.setenv("SWARMGCS_CONFIG", str(tmp_path / "c.json"))
    (tmp_path / "c.json").write_text(json.dumps({"autoconnect": False, "wifi_connect": False, "source": "real"}))
    sys.modules.pop("swarmgcs.app", None)
    from swarmgcs import app as A
    QGuiApplication.instance() or QGuiApplication([])
    conn, _other = mp.Pipe()
    g = A.Bridge(conn)
    try:
        assert "simulator only" in g.teamCommand("takeoff")
        assert "simulator only" in g.teamGoal(0.0, 0.0, 1.0, 0.0)
        g.setSource("sim")
        assert g.cfg["source"] == "sim" and g.teamWhy == "Connect first"
        assert g.teamCommand("takeoff") == "Connect first"
        g.lora.on.set()                                     # pretend the link is open and the payload heard
        g.lora.view = lambda names, now=None: dict(g._ctrl, on=True, state="good")
        g.refreshCtrl()
        assert g.teamWhy == ""
        assert g.teamGoal(500.0, 0.0, 1.0, 0.0).startswith("The goal must be within 327 m")
        assert g.teamGoal(float("nan"), 0.0, 1.0, 0.0) == "The goal must be four numbers"
        assert g.teamCommand("takeoff") == "" and g.teamGoal(1.0, 2.0, 1.0, 45.0) == ""
        assert g.lora.view(NAMES)["on"]
    finally:
        g.lora.stop()


# ---------------------------------------------------------------- flight tests (TEMPORARY, feat/flight-tests)

def frame3(drones, test_seq=0, datum=0, **k):
    """Status frame v3: v2 + head (last test seq, datum id) + per drone the flight test (8 bytes)."""
    v2 = frame2(drones, **k)
    n = len(drones)
    b = bytearray(v2[:9]); b[1] = 3
    b += struct.pack("<BH", test_seq, datum)
    for i, d in enumerate(drones):
        b += v2[9 + 16 * i: 25 + 16 * i]
        t = d.get("ft")
        b += struct.pack("<BBBBHbB", *t) if t is not None else struct.pack("<BBBBHbB", 0xFF, 0, 0, 0, 0, 0, 0)
    assert len(b) == 12 + 24 * n
    return bytes(b)


def test_flight_test_frames():
    f = lora.test_frame(9, "start", (), test=2, mode=1, hold_s=15)
    assert f == bytes([0xCD, 1, 9, 1, 0, 2, 1, 15])
    assert lora.test_frame(10, "move", (1, 2, 3), direction="left", dist_m=12.34) == bytes([0xCD, 1, 10, 4, 7, 3, 0, 123])
    assert lora.test_frame(11, "hold") == bytes([0xCD, 1, 11, 2, 0, 0, 0, 0])
    assert lora.test_frame(12, "abort")[3] == 5 and lora.test_frame(13, "land")[3] == 3
    d = lora.datum_frame(0x1a2b, 6.7951234, 79.9009876, -85.123)
    assert len(d) == 16
    assert struct.unpack("<BBHiii", d) == (0xCE, 1, 0x1a2b, 67951234, 799009876, -85123)
    a = lora.datum_id_of(6.7951234, 79.9009876, -85.12)
    assert a == lora.datum_id_of(6.7951234, 79.9009876, -85.12) and 1 <= a <= 0xFFFE
    assert a != lora.datum_id_of(6.7951244, 79.9009876, -85.12)


def test_flight_test_status_and_rows():
    drones = [dict(GOOD[0], ft=(9, 0, 2 | 8 | 16 | 32 | 64, 5, 0x1a2b, -3, 30)),
              dict(GOOD[1], ft=(1, 10, 2 | 8, 5, 0x7777, 0, 0)),
              dict(GOOD[2])]
    f = lora.decode(frame3(drones, test_seq=5, datum=0x1a2b))
    assert f["version"] == 3 and f["test_seq"] == 5 and f["datum"] == 0x1a2b
    d1, d2, d3 = f["drones"]
    assert d1["p99"] == 9.5                                     # v2 fields still right
    assert d1["flight_test"] == {"state": 9, "reason": 0, "test": 2, "raptor": False, "armed": True, "map": True,
                                 "settled": True, "seq_done": 5, "datum": 0x1a2b, "z_error_cm": -3, "height": 3.0}
    assert d3["flight_test"] is None
    assert lora.test_row(d1) == ("good", "Test 2: In formation", "3.0 m, -3 cm")
    assert lora.test_row(d2) == ("bad", "Test 2: Refused: different datums", "--")
    hover = dict(d1, flight_test=dict(d1["flight_test"], state=5, raptor=True))
    climb = dict(d1, flight_test=dict(d1["flight_test"], state=4, raptor=True))
    assert lora.test_row(hover)[1] == "Test 2: Hovering (RAPTOR mode)" and "RAPTOR" not in lora.test_row(climb)[1]
    assert lora.test_row(d3)[1] == "--"
    assert lora.decode(frame3(drones)[:40]) is None             # cut short
    assert lora.decode(frame2(drones))["test_seq"] is None      # v2: none


def test_flight_test_queue_and_datum():
    link = lora.LoraLink(lambda: "auto")                        # never started: only the queues are tested
    assert not link.test("jump")
    assert link.test("start", test=1, mode=0, hold_s=10)
    assert link.test("hold")                                    # goes ahead of the start
    first = link.team_line()
    assert first.startswith("TX cd01") and first[9:11] == "02", first      # command 2: hold
    v3 = {"version": 3, "datum": 0}
    assert link.datum_line(v3) == ""                            # no datum set
    did = link.set_datum(6.7951234, 79.9009876, -85.12)
    line = link.datum_line(v3)
    assert line.startswith("TX ce01") and line.strip()[7:11] == struct.pack("<H", did).hex()
    assert link.datum_line(v3) == ""                            # not again for DATUM_RESEND s
    link.datum_sent_t = 0
    assert link.datum_line({"version": 3, "datum": did}) == ""  # the ESP holds it: nothing to send
    assert link.datum_line({"version": 2}) == ""                # older firmware
    assert link.view(NAMES)["datumOurs"] == f"{did:04x}"


def test_flight_test_slots(tmp_path, monkeypatch):
    import json
    from PySide6.QtGui import QGuiApplication
    monkeypatch.setenv("SWARMGCS_CONFIG", str(tmp_path / "c.json"))
    (tmp_path / "c.json").write_text(json.dumps({"autoconnect": False, "wifi_connect": False, "source": "real"}))
    sys.modules.pop("swarmgcs.app", None)
    from swarmgcs import app as A
    QGuiApplication.instance() or QGuiApplication([])
    conn, _other = mp.Pipe()
    g = A.Bridge(conn)
    try:
        assert g.testStart(1, 0, 10) == "Connect first" and g.testWhy == "Connect first"
        g.lora.on.set()
        g.lora.view = lambda names, now=None: dict(g._ctrl, on=True, state="good", testReady=False)
        g.refreshCtrl()
        assert "no flight tests" in g.testWhy
        g.lora.view = lambda names, now=None: dict(g._ctrl, on=True, state="good", testReady=True)
        g.refreshCtrl()
        assert g.testWhy == ""                                  # real hardware too, unlike the team panel
        assert g.testStart(3, 0, 10).startswith("Test 1 or 2")
        assert g.testStart(1, 0, 10) == ""
        assert g.testMove("up", 5.0) == "forward, back, left or right"
        assert g.testMove("forward", 25.0) == "A move is 0.1 m to 20 m"
        assert g.testMove("forward", 5.0) == ""
        assert g.testCommand("hold") == "" and g.testCommand("fly") == "fly is not a flight-test command"
        assert g.testDatum().startswith("No base position yet")
        lines = []
        while (line := g.lora.team_line()):
            lines.append(line)
        assert lines[0].startswith("TX cd01") and lines[0][9:11] == "02"   # the hold went first
        assert sum(1 for x in lines if x.startswith("TX cd01")) == 3 * lora.TEAM_REPEAT
    finally:
        g.lora.stop()
