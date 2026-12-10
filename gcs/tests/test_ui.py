import os, sys, time, json, multiprocessing as mp
os.environ["QT_QPA_PLATFORM"] = "offscreen"
R = os.path.abspath(os.path.join(os.path.dirname(__file__), "..")); sys.path[:0] = [R, os.path.join(R, "tools")]
from sim import Base, Radio
from swarmgcs import config, app as A
from swarmgcs.link import link_main
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtCore import QUrl, qInstallMessageHandler


def test_faults_through_ui(tmp_path, monkeypatch):
    cfgp = str(tmp_path / "c.json"); b, r = Base(), Radio()
    monkeypatch.setattr(config, "load", lambda: dict(config.DEFAULTS, base_host="127.0.0.1", base_port=b.port, radio_port=r.path, mirror=False, voice_level=3, log_dir=str(tmp_path / "l")))
    save = config.save; monkeypatch.setattr(config, "save", lambda c: save(c, cfgp))
    warnings = []; qInstallMessageHandler(lambda t, c, m: warnings.append(m))
    ctx = mp.get_context("spawn"); conn, ch = ctx.Pipe(); p = ctx.Process(target=link_main, args=(config.load(), ch)); p.start(); ch.close()
    QQuickStyle.name() == "Basic" or QQuickStyle.setStyle("Basic"); app = QGuiApplication.instance() or QGuiApplication([])
    class Mute:
        p, failed, said = 1, False, []
        def start(s): pass
        def stop(s): pass
        def poll(s): return True
        def say(s, t, v): s.said.append(t)
    monkeypatch.setattr(A, "Speaker", Mute)
    g = A.Bridge(conn); v = lambda t: any(t in x for x in Mute.said); e = QQmlApplicationEngine(); e.rootContext().setContextProperty("gcs", g)
    e.load(QUrl.fromLocalFile(os.path.join(R, "swarmgcs/qml/Main.qml"))); assert e.rootObjects(), warnings

    def until(f, t=12):
        end = time.time() + t
        while time.time() < end:
            app.processEvents(); time.sleep(.01)
            if f(): return
        raise AssertionError((g.top, [x[3] for x in g.msgs.rows]))
    D = lambda i: g._drones[i - 1].d
    said = lambda x: any(x in m[3] for m in g.msgs.rows)
    try:
        g.connectAll()
        until(lambda: D(1)["gps"] == "RTK Fixed" and D(2)["gps"] == "RTK Float" and D(3)["bat"].startswith("15.15") and g.top["rtcm"]["state"] == "good")
        until(lambda: v('Drones 1, 2 and 3, connected')); assert D(4)["link"] == "No link" and D(1)["armed"] == "Armed" and "to D" in D(1)["near"] and not said("stopped")
        assert D(1)["arms"] == "1" and D(1)["flightS"] == "warn" and D(2)["flight"] == "--"   # sim drone 1 is armed
        r.fix[1] = 3; r.batt[2] = 13.2
        until(lambda: said("RTK lost") and said("battery 13.2") and D(2)["batS"] == "bad" and D(1)["gps"] == "3D")
        r.fix[1] = 6; until(lambda: said("RTK restored")); until(lambda: v("battery critical"), 14)
        r.mute.add(3); until(lambda: D(3)["linkS"] == "warn" and D(3)["gpsS"] == "off", 8); until(lambda: said("Drone 3: link lost"), 8); until(lambda: v("Drone 3, link lost")); assert "Drone 3: link lost" in g.top["status"]["text"] or "battery" in g.top["status"]["text"]
        e.rootObjects()[0].grabWindow().save(os.environ.get("SHOT", str(tmp_path / "s.png")))
        r.mute.clear(); until(lambda: said("Drone 3: link restored"))
        b.mute = True; until(lambda: said("Corrections stopped") and g.top["rtcm"]["state"] == "bad", 8); until(lambda: v("Corrections stopped"))
        b.mute = False; until(lambda: said("Corrections running again"), 16)
        assert g.saveCfg({"base_port": "70000"}) and g.saveCfg({"batt_warn": "x"}) and g.saveCfg({"link_warn": "9"})
        assert g.saveCfg({"batt_warn": "14.6", "names": ["A", "B", "C", "E"]}) == "" and D(1)["name"] == "A"
        assert json.load(open(cfgp))["batt_warn"] == 14.6 and os.stat(cfgp).st_mode & 0o777 == 0o600
        assert g.top["qgc"] == "Not connected" and g.saveCfg({"qgc": 4}) and g.saveCfg({"qgc": 2}) == "" and json.load(open(cfgp))["qgc"] == 2
        g.sendId(1107, False); until(lambda: any(x["id"] == 1107 and not x["sent"] for x in g.rtcmRows))
        for pg in (2, 7, 1):                     # RTK, Setup, Fly
            e.rootObjects()[0].setProperty("page", pg); app.processEvents()
        g.mark("takeoff"); until(lambda: said("Mark: takeoff"))
        g.connectAll(); until(lambda: g.top["base"]["state"] == "off" and g.top["radio"]["state"] == "off")
        assert D(1)["flight"] == "--" and D(1)["arms"] == "--"           # Disconnect clears the flight times
        p.terminate(); until(lambda: said("Link process stopped"))
        print(Mute.said)
    finally:
        b.stop = r.stop = True; p.terminate(); del e; qInstallMessageHandler(None)
    assert not [w for w in warnings if "qml" in w.lower()], warnings
