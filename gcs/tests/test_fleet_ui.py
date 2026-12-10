"""The Fleet page with a made-up fleet: what a click does, what can be selected and copied.
SHOTS=<dir> keeps screenshots."""
import json
import multiprocessing as mp
import os
import time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QPointF, Qt, QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from swarmgcs import app as A, fleet
from test_fleet import V_OUT

OFFERED = {"planning": [{"version": "1.1.0", "digest": "sha256:x", "interfaces": "m1"}, {"version": "2.0.0", "digest": "sha256:y", "interfaces": "m2"}]}


NETS = [{"dev": "wlx00c0caab", "kind": "USB Wi-Fi", "ssid": "castor-wifi", "signal": "79 %", "state": "norm", "ip": "10.0.0.2"},
        {"dev": "wlo1", "kind": "Wi-Fi", "ssid": "home", "signal": "55 %", "state": "norm", "ip": "192.168.1.7"},
        {"dev": "enp4s0", "kind": "Wired", "ssid": "", "signal": "--", "state": "off", "ip": ""}]


def card(h, out=V_OUT, **k):
    h = fleet.normalize(h)
    c = dict(h, **fleet.summarize(h, fleet.parse_probe(out + "temp=51250\nthrottled=0\ndisk=41800000 60200000\nwifi=x:71\nip=10.0.0.5\nuptime=9000\nfc=false\nkey=1\n"), 40), **k)
    return dict(c, parts=fleet.parts(c, OFFERED))


def snapshot(**k):
    off = dict(state="off", status="No answer", containers=[], parts=[])
    hosts = [card({"name": "drone1", "slot": 1}), card({"name": "drone2", "slot": 2}), dict(fleet.normalize({"name": "drone3", "slot": 3}), **off),
             card({"name": "spare", "slot": 6, "role": "test"}, "now=1\ndocker=29\nready=1\nrobot=6 spare\n"),
             dict(fleet.normalize({"name": "raspberrypi", "slot": 5, "role": "test", "user": "endeavor360", "title": "Test Pi 4"}), **dict(
                 off, state="bad", status="Host key changed", fingerprint="SHA256:Zm9v", keyChanged=True))]
    logs = [("drone1", f"{i:04}", "10:00:01", "system", "WARN" if i % 9 == 0 else "INFO", f"line {i} " + "of a log that is long enough to be cut off at the right edge " * 4) for i in range(60)]
    return dict({"hosts": hosts, "logs": logs, "dir": "/home/x/.castor/fleet", "conf": "/home/x/castor-dashboard/fleet", "key": "castor-dashboard@laptop  SHA256:abc",
                 "releases": [{"id": "a" * 12, "here": False, "size": "", "text": "2 Dec 14:10   vehicle 1.0.0  localization 1.0.1  planning 1.1.0  system 1.0.3"},
                              {"id": "b" * 12, "here": True, "size": "578 MB", "text": "1 Dec 09:12   vehicle 1.0.0  localization 1.0.0  planning 1.0.0  system 1.0.0"}],
                 "deploy": None, "team": {"keys": [], "note": ["", ""], "own": False},
                 "wifi": dict(NETS[0], chosen="", all=NETS)}, **k)


def test_fleet_page(tmp_path, monkeypatch):
    monkeypatch.setattr(A.config, "load", lambda: dict(A.config.DEFAULTS, voice_level=0, log_dir=str(tmp_path)))
    warnings = []
    qInstallMessageHandler(lambda t, c, m: warnings.append(m))
    QQuickStyle.name() == "Basic" or QQuickStyle.setStyle("Basic")
    app = QGuiApplication.instance() or QGuiApplication([])
    conn, link = mp.Pipe()
    fconn, fl = mp.Pipe()
    g = A.Bridge(conn, fconn)
    e = QQmlApplicationEngine()
    e.rootContext().setContextProperty("gcs", g)
    e.load(QUrl.fromLocalFile(os.path.join(os.path.dirname(A.__file__), "qml", "Main.qml")))
    assert e.rootObjects(), warnings
    w = e.rootObjects()[0]
    w.setProperty("page", 3)
    w.setProperty("width", 1500)
    w.setProperty("height", 900)

    def spin(t=.25):
        end = time.time() + t
        while time.time() < end:
            app.processEvents()
            time.sleep(.005)

    def items(i=None):
        for c in (i or w.contentItem().parentItem() or w.contentItem()).childItems():
            if c.isVisible():
                yield c
                yield from items(c)

    def find(text, n=0):
        return [i for i in items() if i.property("text") == text and not i.metaObject().className().startswith("QQuickText")][n]

    def at(i, x=None):
        return i.mapToScene(QPointF(i.width() / 2 if x is None else x, i.height() / 2)).toPoint()

    def click(i, x=None):
        QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, at(i, x))
        spin()

    def typ(text):
        for c in text:
            QTest.keyClick(w, c)
        spin(.1)

    def sent():
        out = []
        while fl.poll(.2):
            out.append(fl.recv())
        return out

    def shot(name):
        if os.environ.get("SHOTS"):
            w.grabWindow().save(os.path.join(os.environ["SHOTS"], name + ".png"))

    shown = lambda t: any(str(i.property("text") or "") == t for i in items())
    clip = QGuiApplication.clipboard()
    try:
        fl.send(snapshot())
        spin(.6)
        shot("cards")
        assert shown("3 of 5 Pis connected") and shown("castor-wifi  79 %") and shown("1.10.1") and not shown("Images")
        # text can be selected and copied, and doing so does not open the Pi
        ip = find("drone1@drone1.local   10.0.0.5")
        QTest.mousePress(w, Qt.LeftButton, Qt.NoModifier, at(ip, 1))
        for x in range(5, int(ip.property("implicitWidth")) + 8, 6):
            QTest.mouseMove(w, at(ip, x))
            spin(.01)
        QTest.mouseRelease(w, Qt.LeftButton, Qt.NoModifier, at(ip, ip.property("implicitWidth") + 4))
        spin()
        shot("selected")
        clip.clear()
        QTest.keyClick(w, Qt.Key_C, Qt.ControlModifier)
        assert clip.text() == "drone1@drone1.local   10.0.0.5" and shown("3 of 5 Pis connected")
        click(find("Copy"))
        assert clip.text().count("\n") == 59 and "line 59 of a log" in clip.text()
        # the network interface that reaches the Pis
        saved = []
        monkeypatch.setattr(A.config, "save", lambda c: saved.append(c["interface"]))
        click(find("castor-wifi  79 %"), 5)
        shot("interfaces")
        assert shown("Reach the Pis through") and shown("wlo1, Wi-Fi, 192.168.1.7") and shown("enp4s0, Wired")
        click(find("home"), 5)
        assert sent() == [("interface", "wlo1")] and saved == ["wlo1"] and not shown("Reach the Pis through")
        fl.send(snapshot(logs=[], wifi=dict(A.net.NONE, dev="wlan9", chosen="wlan9", state="bad", all=NETS)))
        spin()
        click(find("wlan9 not connected"), 5)
        assert shown("Not plugged in") and sent() == []
        shot("interface_gone")
        click(find("Automatic"), 5)
        assert sent() == [("interface", "")]
        fl.send(snapshot(logs=[]))
        spin()
        # a release: to this laptop, then to the Pis
        assert shown("Download to this laptop") and not shown("On this laptop, 578 MB")
        click(find("Download to this laptop"))
        assert sent() == [("download", "a" * 12)]
        fl.send(snapshot(logs=[], deploy=("Downloading x to this laptop: 12 of 578 MB...", "warn")))
        spin()
        shot("downloading")
        click(find("Download to this laptop"))
        assert sent() == []                                                           # one at a time
        fl.send(snapshot(logs=[], deploy=("", "")))
        spin()
        rels = next(i for i in items() if i.property("displayText") == "2 Dec 14:10   vehicle 1.0.0  localization 1.0.1  planning 1.1.0  system 1.0.3")
        rels.setProperty("currentIndex", 1)
        spin()
        shot("release")
        assert shown("On this laptop, 578 MB") and not shown("Download to this laptop")
        click(find("Delete"))
        assert sent() == []
        click(find("Delete the copy?"))
        assert sent() == [("forget", "b" * 12)]
        click(next(i for i in items() if i.property("text") == "Spare" and i.property("on") is not None))
        click(find("Deploy"))
        assert sent() == [("deploy", ["spare"], "b" * 12)]
        # buttons on a card do their own thing only
        click(find("Connect", 0) if find("Connect", 0).y() > 100 else find("Connect", 1))
        click(find("Trust the new key"))
        assert [c for c in sent() if c[0] != "connect"] == [("trust", "raspberrypi", "SHA256:Zm9v")] and shown("3 of 5 Pis connected")
        # restart and shut down: asked once more on the card, refused while the telemetry says armed
        click(find("restart"))
        assert sent() == [] and shown("restart it?")
        click(find("restart it?"))
        assert sent() == [("power", "drone1", "reboot", "")]
        click(find("shut down", 1))
        click(find("shut it down?"))
        assert sent() == [("power", "drone2", "poweroff", "")]
        s0, g.s = g.s, {"drones": {1: {"armed": True, "t": time.monotonic()}}}
        g.fleetPower("drone1", "reboot", "")
        assert sent() == [("note", "drone1", "Drone 1's flight controller is armed: not done", "bad")]
        g.fleetPower("drone2", "reboot", "")
        assert sent() == [("power", "drone2", "reboot", "")]
        g.s = s0
        # the Pi's password, when its sudo wants one
        ask = snapshot(logs=[])
        ask["hosts"][0]["powerAsk"] = "reboot"
        fl.send(ask)
        spin(.5)
        shot("password")
        pw = next(i for i in items() if i.property("placeholderText") == "Password" and i.isVisible())
        assert pw.property("activeFocus")
        typ("secret")
        assert "secret" not in str(pw.property("displayText"))
        QTest.keyClick(w, Qt.Key_Return)
        spin()
        assert sent() == [("power", "drone1", "reboot", "secret")] and pw.property("text") == ""
        fl.send(snapshot(logs=[]))
        spin()
        # the desktop: the one connection goes to the Pi that was clicked last
        g._desk.make = lambda h: ["sleep", "60"]
        click(find("desktop", 1))
        assert w.property("page") == 5 and g._desk.name == "drone2" and shown("Drone 2: Connecting") and g._desk.go.is_set()
        shot("desktop")
        w.setProperty("page", 3)
        spin()
        assert not g._desk.go.is_set()                                                # nothing is asked for now
        g._desk.close()
        w.setProperty("page", 6)                 # QGC
        spin()
        assert any("QGroundControl" in str(i.property("text")) for i in items()) and g._qgc.state_ == "none"
        shot("qgc")
        w.setProperty("page", 3)
        spin()
        # a click on a card, also on its text, opens that Pi alone
        click(find("Drone 2"))
        assert g.fleetSel == "drone2" and shown("Also stored on the Pi") and not shown("Drone 1") and not shown("Team keys")
        shot("pi")
        fl.send(snapshot(logs=[]))
        spin()
        assert shown("Also stored on the Pi") and shown("1.0.1  1390 MB")
        combo = next(i for i in items() if i.property("displayText") == "1.1.0")      # the newest one that fits is chosen
        combo.setProperty("currentIndex", 0)
        spin()
        click(find("Switch"))
        assert combo.property("displayText") == "2.0.0, other messages" and not shown("Restart it?") and sent() == []
        combo.setProperty("currentIndex", 1)
        spin()
        click(find("Switch"))
        assert sent() == [] and shown("Restart it?")                                  # asks once more
        click(find("Restart it?"))
        assert sent() == [("switch", "drone2", "planning", "1.1.0")]
        click(find("Delete"))
        click(find("Delete it?"))
        assert sent() == [("delete_image", "drone2", "sha256:bb")]
        click(find("Restart"))
        click(find("Restart the Pi?"))
        click(find("Shut down"))
        click(find("Shut the Pi down?"))
        assert sent() == [("power", "drone2", "reboot", ""), ("power", "drone2", "poweroff", "")]
        click(find("Set up again"))
        spin()
        shot("setup_again")
        typ("pw")
        click(find("Set up"))
        assert sent() == [("setup", "drone2", "pw", False)] and not shown("Set up")
        click(find("Edit"))
        shot("form")
        assert shown("Edit drone2")
        click(find("Cancel"))
        click(find("←  All Pis"))
        # add a Pi
        click(find("Add Pi"))
        name = next(i for i in items() if i.property("placeholderText") == "drone4")
        name.setProperty("text", "drone1")
        click(find("Add"))
        assert shown("drone1 is in the list already") and sent() == []
        name.setProperty("text", "drone4")
        click(find("Add"))
        c = sent()
        assert len(c) == 1 and c[0][0] == "save_host" and c[0][1]["name"] == "drone4" and c[0][1]["slot"] == "7" and shown("3 of 5 Pis connected")
        w.setProperty("width", 1160)
        w.setProperty("height", 740)
        spin(.4)
        shot("small")
        w.setProperty("page", 1)                 # Fly
        spin(.4)
        shot("fly")
        w.setProperty("page", 7)                 # Setup
        spin(.4)
        shot("setup")
    finally:
        del e
        qInstallMessageHandler(None)
    assert not [x for x in warnings if "qml" in x.lower()], warnings
