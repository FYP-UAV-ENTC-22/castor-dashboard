"""UI process. Displays snapshots from the link process; never touches the radio or the base.
The Fleet page shows snapshots from the fleet process (fleet.py) the same way."""
import bisect
import collections
import math
import multiprocessing as mp
import os
import subprocess
import sys
import time

from PySide6.QtCore import (Property, QAbstractListModel, QByteArray, QModelIndex, QObject, QSocketNotifier,
                            QSortFilterProxyModel, Qt, QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QFont, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterType
from PySide6.QtQuickControls2 import QQuickStyle

from . import config, fleet, lora, net, qgcwin, rtcm, team, term, vnc
from .fleet import RING, check_host, fleet_main
from .link import link_main, radio_ports
from .px4 import FIX
from .voice import Announcer, Speaker

qmlRegisterType(term.View, "Castor", 1, 0, "TerminalView")
qmlRegisterType(vnc.View, "Castor", 1, 0, "DesktopView")

now = time.monotonic
GOOD, WARN, BAD, OFF, NORM = "good", "warn", "bad", "off", "norm"
SEV = ["Emergency", "Alert", "Critical", "Error", "Warning", "Notice", "Info", "Debug"]
# One per card, in the team's order (team.py): up to 8 drones and the payload FC
COLORS = ["#4aa3df", "#e0a030", "#b58be0", "#59b89a", "#e07ab0", "#8fbf4a", "#c9b458", "#6c8ae0", "#d98559"]
T_FAINT = "#666666"
QGC_MAY = ["Nothing", "Questions", "Questions and parameters", "Also calibration and restart"]         # config "qgc", see qgc.py


def age(t):
    return None if not t else now() - t


def agetxt(a):
    if a is None:
        return "--"
    return f"{a:.1f} s" if a < 10 else (f"{a:.0f} s" if a < 120 else f"{a / 60:.0f} min")


class Messages(QAbstractListModel):
    ROLES = {Qt.UserRole + i: n for i, n in enumerate((b"clock", b"src", b"sev", b"state", b"text"), 1)}

    def __init__(self):
        super().__init__()
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def roleNames(self):
        return {k: QByteArray(v) for k, v in self.ROLES.items()}

    def data(self, ix, role):
        t, src, sev, text = self.rows[ix.row()]
        n = self.ROLES.get(role)
        if n == b"clock":
            return time.strftime("%H:%M:%S", time.localtime(t))
        if n == b"src":
            return src
        if n == b"sev":
            return SEV[sev] if 0 <= sev < 8 else str(sev)
        if n == b"state":
            return BAD if sev <= 3 else WARN if sev == 4 else NORM
        return text if n == b"text" else None

    def add(self, items):
        if not items:
            return
        n = len(self.rows)
        self.beginInsertRows(QModelIndex(), n, n + len(items) - 1)
        self.rows += items
        self.endInsertRows()
        if len(self.rows) > 2000:
            self.beginRemoveRows(QModelIndex(), 0, 499)
            del self.rows[:500]
            self.endRemoveRows()


class Filter(QSortFilterProxyModel):
    key = ""

    def filterAcceptsRow(self, row, parent):
        src = self.sourceModel().rows[row][1]
        return not self.key or src == self.key or (self.key == "GCS" and not src.startswith("D"))


class FleetLog(QAbstractListModel):
    """The selected host's container log, filtered by container, level and search text."""
    ROLES = {Qt.UserRole + i: n for i, n in enumerate((b"clock", b"src", b"level", b"state", b"text"), 1)}
    LEVELS = {"": None, "warn": {"WARN", "ERROR", "FATAL"}, "error": {"ERROR", "FATAL"}}

    def __init__(self):
        super().__init__()
        self.rows, self.src, self.level, self.find = [], "", "", ""

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def roleNames(self):
        return {k: QByteArray(v) for k, v in self.ROLES.items()}

    def data(self, ix, role):
        _, clock, src, level, text = self.rows[ix.row()]
        n = self.ROLES.get(role)
        if n == b"state":
            return BAD if level in ("ERROR", "FATAL") else WARN if level == "WARN" else NORM
        return {b"clock": clock, b"src": src, b"level": level, b"text": text}.get(n)

    def keep(self, r):
        want = self.LEVELS.get(self.level)
        return ((not self.src or r[2] == self.src) and (want is None or r[3] in want)
                and (not self.find or self.find in r[4].lower()))

    def reset(self, rows):
        self.beginResetModel()
        self.rows = [r for r in rows if self.keep(r)]
        self.endResetModel()

    def add(self, rows):
        rows = [r for r in rows if self.keep(r)]
        if rows:
            n = len(self.rows)
            self.beginInsertRows(QModelIndex(), n, n + len(rows) - 1)
            self.rows += rows
            self.endInsertRows()


class Drone(QObject):
    changed = Signal()

    def __init__(self, i, k, parent):
        super().__init__(parent)
        self.i, self.k, self._d = i, k, {}         # MAVLink ID, place on the team

    def set(self, d):
        if d != self._d:
            self._d = d
            self.changed.emit()

    d = Property("QVariantMap", lambda s: s._d, notify=changed)
    sysid = Property(int, lambda s: s.i, constant=True)
    color = Property(str, lambda s: COLORS[s.k % len(COLORS)], constant=True)


class Bridge(QObject):
    topChanged, rtcmChanged, cfgChanged, portsChanged, muteChanged = Signal(), Signal(), Signal(), Signal(), Signal()
    termShown, deskShown = Signal(int), Signal()
    fleetChanged, fleetSelChanged, fleetDeployChanged, fleetTeamChanged, wifiChanged = Signal(), Signal(), Signal(), Signal(), Signal()
    calmChanged, ctrlChanged = Signal(), Signal()
    spoken = ""

    def __init__(self, conn, fconn=None, lineup=None):
        super().__init__()
        # The drones' and the payload FC's MAVLink IDs, from the setup (team.py); main() reads it once
        self.lineup = lineup or team.LEGACY
        self.conn, self.s, self.cfg = conn, None, config.load()
        # fleet: host cards and logs from the fleet process (fleet.py), if it runs
        self.fconn, self._fleet, self._fsel, self.fdir, self.fkey = fconn, [], "", "", ""
        self._rels, self._dep = [], ["", ""]        # releases and the deploy status line
        self._wifi, self.fconf = dict(net.NONE, chosen="", all=[], saved=[]), ""
        self._team = {"keys": [], "note": ["", ""], "own": False}     # team keys and their status line
        self.flogs = collections.defaultdict(list)      # host -> [(time key, clock, src, level, text)], sorted
        self.flog = FleetLog()
        if fconn is not None:
            self.fnt = QSocketNotifier(fconn.fileno(), QSocketNotifier.Read, self)
            self.fnt.activated.connect(self.recvFleet)
        self._top, self._rtcm, self._ports = {"base": {}, "radio": {}, "rtcm": {}, "lora": {},
                                              "anyOn": False, "allOn": False}, [], []
        self.msgs = Messages()
        self.proxy = Filter()
        self.proxy.setSourceModel(self.msgs)
        fleet.VIA = self.cfg["interface"]
        self._terms = term.Terminals(self, self.cfg["term_size"])
        self._terms.save = lambda n: self.keep("term_size", n)
        self._desk = vnc.Desktop(self, self.cfg["desk_limit"], self.cfg["desk_photo"])
        self._desk.save = self.keep
        self._qgc = qgcwin.Qgc(self, lambda: self.cfg["mirror_port"])
        self.ref = None
        self.inhibit = None
        self._drones = [Drone(i, k, self) for k, i in enumerate(self.lineup.slots)]
        self.alerts = {}
        self.flight = {}            # sysid -> armed time this connection (flight_tick); cleared on Disconnect
        # From Disconnect until the next connect: the link process may still report the radio on for a moment,
        # and that refresh must not start the cleared flight times again
        self.flight_hold = False
        self.nt = QSocketNotifier(conn.fileno(), QSocketNotifier.Read, self)
        self.nt.activated.connect(self.recv)
        self.tick = QTimer(self, interval=200)
        self.tick.timeout.connect(self.refresh)
        self.tick.start()
        self.ann, self.speaker, self._mute = Announcer(), Speaker(), False
        self.ann.level = self.cfg["voice_level"]
        self.prev = {}
        self.vtick = QTimer(self, interval=100)
        self.vtick.timeout.connect(self.speak)
        self.vtick.start()
        # control panel: the payload's status over LoRa (lora.py), read in its own thread. The port
        # follows `source`, so Simulator points it at the mock receiver (config.effective).
        self.lora = lora.LoraLink(lambda: config.effective(self.cfg)["lora_port"], lambda: self.cfg.get("log_dir", ""))
        self._ctrl = self.lora.view(self.cfg["names"])
        self.lora.start()
        self.ctick = QTimer(self, interval=500)
        self.ctick.timeout.connect(self.refreshCtrl)
        self.ctick.start()
        self.scanPorts()
        self.refresh()

    def refreshCtrl(self):
        v = self.lora.view(self.cfg["names"])
        if v != self._ctrl:
            self._ctrl = v
            self.ctrlChanged.emit()

    @Slot(int, bool)
    def setRaptor(self, num, on):
        """Control page: drone num's RAPTOR switch. Goes out over LoRa after the next status frame."""
        self.lora.set_raptor(num, on)
        self.refreshCtrl()

    def team_ok(self):
        """Why a team command cannot be sent now, "" when it can.

        A team command is offered for a simulator alone. The real payload ESP32-S3 carries the
        RAPTOR switch frame and nothing else (castor-payload/main/lora_link.cpp), so there is no
        path to the real drones, and this program does not arm or fly real aircraft."""
        if self.cfg["source"] != "sim":
            return "Team commands go to a simulator only. The payload's radio does not carry them yet"
        if not self._ctrl["on"]:
            return "Connect first"
        if self._ctrl["state"] != "good":
            return "The payload is not heard yet"
        return ""

    @Slot(str, result=str)
    def teamCommand(self, what):
        """Control page: one team command to every drone. "" when it was sent, else why not."""
        why = self.team_ok()
        if why:
            return why
        if not self.lora.team(what):
            return f"{what} is not a team command"
        self.msgs.add([(time.time(), "GCS", 6, f"Team command sent: {what}")])
        self.refreshCtrl()
        return ""

    # ---- flight tests (TEMPORARY, feat/flight-tests): castor-main castor_supervisor flight_test, through the
    # payload's LoRa (0xCD, 0xCE). Unlike the team panel these go to real drones too: the payload ESP on the
    # feat/flight-tests branch carries them.
    def test_ok(self):
        if not self._ctrl["on"]:
            return "Connect first"
        if self._ctrl["state"] != "good":
            return "The payload is not heard yet"
        if not self._ctrl.get("testReady"):
            return "The payload ESP's firmware has no flight tests (flash castor-payload feat/flight-tests)"
        return ""

    def rtk_note(self):
        """Drones not in RTK Fixed, by the telemetry radio, "" when all are (or nothing is known)."""
        s = self.s
        if not s:
            return ""
        bad = [self.cfg["names"][i] if i < len(self.cfg["names"]) else f"Drone {i + 1}"
               for i, d in sorted(s["drones"].items()) if d.get("fix") is not None and d["fix"] != 6]
        return ", ".join(bad)

    @Slot(int, int, int, result=str)
    def testStart(self, test, mode, hold_s):
        """Control page: start flight test 1 or 2 on every drone. "" when it was sent, else why not."""
        why = self.test_ok()
        if why:
            return why
        if test not in (1, 2) or mode not in (0, 1) or not 0 <= hold_s <= 120:
            return "Test 1 or 2, Offboard or RAPTOR, 0 to 120 s"
        self.lora.test("start", (), test=test, mode=mode, hold_s=hold_s)
        self.msgs.add([(time.time(), "GCS", 5, f"Flight test {test} started ({'RAPTOR' if mode else 'Offboard'})")])
        self.refreshCtrl()
        return ""

    @Slot(str, result=str)
    def testCommand(self, what):
        """Control page: hold, land or abort the flight test. Hold and abort go ahead of anything queued."""
        why = self.test_ok()
        if why:
            return why
        if what not in ("hold", "land", "abort"):
            return f"{what} is not a flight-test command"
        self.lora.test(what)
        self.msgs.add([(time.time(), "GCS", 4 if what != "land" else 5, f"Flight test: {what}")])
        self.refreshCtrl()
        return ""

    @Slot(str, float, result=str)
    def testMove(self, direction, dist):
        """Control page, test 2: move the formation. "" when it was sent."""
        why = self.test_ok()
        if why:
            return why
        if direction not in lora.TEST_DIRS:
            return "forward, back, left or right"
        if not (math.isfinite(dist) and 0 < dist <= 20):
            return "A move is 0.1 m to 20 m"
        self.lora.test("move", (), direction=direction, dist_m=dist)
        self.msgs.add([(time.time(), "GCS", 6, f"Flight test: move {direction} {dist:.1f} m")])
        self.refreshCtrl()
        return ""

    @Slot(result=str)
    def testDatum(self):
        """Control page: the RTK base's position (RTCM 1005/1006) as the team's datum. "" when it was queued."""
        why = self.test_ok()
        if why:
            return why
        pos = self.s["rtcm"]["pos"] if self.s else None
        if not pos:
            return "No base position yet: the base must send RTCM 1005 or 1006"
        did = self.lora.set_datum(*pos)
        self.msgs.add([(time.time(), "GCS", 6, f"Datum {did:04x} from the base: {pos[0]:.7f} {pos[1]:.7f} {pos[2]:.2f} m")])
        self.refreshCtrl()
        return ""

    @Slot(float, float, float, float, result=str)
    def teamGoal(self, x, y, z, yaw_deg):
        """Control page: a payload goal in the world frame, metres and degrees. "" when it was sent."""
        why = self.team_ok()
        if why:
            return why
        if not all(math.isfinite(v) for v in (x, y, z, yaw_deg)):
            return "The goal must be four numbers"
        if not -327.0 <= x <= 327.0 or not -327.0 <= y <= 327.0 or not -327.0 <= z <= 327.0:
            return "The goal must be within 327 m of the datum: the frame carries centimetres in an int16"
        self.lora.team("goal", (), x, y, z, yaw_deg)
        self.msgs.add([(time.time(), "GCS", 6, f"Payload goal sent: {x:.2f} {y:.2f} {z:.2f} m, yaw {yaw_deg:.0f}")])
        self.refreshCtrl()
        return ""

    # ---- feed
    def recv(self):
        try:
            while self.conn.poll():
                self.s = self.conn.recv()
                self.msgs.add(self.s["msgs"])
        except (EOFError, OSError):
            self.nt.setEnabled(False)
            self.msgs.add([(time.time(), "GCS", 2, "Link process stopped. Corrections are not being sent. Restart the application.")])
            self.ann.event("link_dead")
            self.s = None
        self.refresh()

    def send(self, *c):
        try:
            self.conn.send(c)
        except OSError:
            pass

    # ---- fleet
    def recvFleet(self):
        try:
            while self.fconn.poll():
                m = self.fconn.recv()
                self.fdir, self.fkey, self.fconf = m.get("dir", self.fdir), m.get("key", self.fkey), m.get("conf", self.fconf)
                if m.get("wifi") is not None:
                    self._wifi = m["wifi"]
                    self.wifiChanged.emit()
                if m.get("releases") is not None or m.get("deploy") is not None:
                    self._rels = m["releases"] if m.get("releases") is not None else self._rels
                    self._dep = list(m["deploy"]) if m.get("deploy") is not None else self._dep
                    self.fleetDeployChanged.emit()      # its own signal: the release list must not reset every 5 s
                if m.get("team") is not None and m["team"] != self._team:
                    self._team = dict(m["team"], note=list(m["team"]["note"]))
                    self.fleetTeamChanged.emit()
                if m["hosts"] is not None:
                    slots = self.lineup.slots
                    self._fleet = [dict(h, color=COLORS[slots.index(h.get("slot")) % len(COLORS)] if h.get("slot") in slots else T_FAINT)
                                   for h in m["hosts"]]
                    if self._fleet and self._fsel not in [h["name"] for h in self._fleet]:
                        self._fsel = self._fleet[0]["name"]         # the first one, or the selected one was removed
                        self.flog.reset(self.flogs[self._fsel])
                        self.fleetSelChanged.emit()
                    self.fleetChanged.emit()
                # Each container's backlog arrives as a burst: keep every host's lines in time order.
                late = False
                for host, key, clock, src, level, text in m["logs"]:
                    rows = self.flogs[host]
                    r = (key, clock, src, level, text)
                    if rows and key < rows[-1][0]:
                        bisect.insort(rows, r)
                        late = late or host == self._fsel
                    else:
                        rows.append(r)
                        if host == self._fsel and not late:
                            self.flog.add([r])
                    if len(rows) > RING:
                        del rows[:len(rows) - RING]
                if late:
                    self.flog.reset(self.flogs[self._fsel])
                if m["logs"]:
                    self.fleetSelChanged.emit()
        except (EOFError, OSError):
            self.fnt.setEnabled(False)

    @Slot(str)
    def fleetSelect(self, name):
        self._fsel = name
        self.flog.reset(self.flogs[name])
        self.fleetSelChanged.emit()
        self.fleetChanged.emit()

    @Slot(str, str, str)
    def fleetFilter(self, src, level, find):
        self.flog.src, self.flog.level, self.flog.find = src, level, find.strip().lower()
        self.flog.reset(self.flogs[self._fsel])
        self.fleetSelChanged.emit()

    @Slot(str, str)
    def fleetTrust(self, name, fingerprint):
        self.fsend("trust", name, fingerprint)

    @Slot(str)
    def fleetConnect(self, name):
        """Probe one Pi now, or all of them (""): the Connect and Refresh buttons."""
        self.fsend("connect", name)

    @Slot("QVariantMap", str, result=str)
    def fleetSave(self, new, old):
        """Add a Pi to fleet.json, or change the one called old. Returns what is wrong, or ""."""
        problem = check_host(new, self._fleet, old)[1]
        if not problem:
            self.fsend("save_host", dict(new), old)
        return problem

    @Slot(str)
    def fleetRemove(self, name):
        self.fsend("remove_host", name)

    @Slot(str, str, str)
    def fleetSwitch(self, name, component, version):
        self.fsend("switch", name, component, version)

    @Slot(str, str)
    def fleetDeleteImage(self, name, image):
        self.fsend("delete_image", name, image)

    @Slot(str)
    def copy(self, text):
        QGuiApplication.clipboard().setText(text)

    @Slot(result=str)
    def fleetLogText(self):
        """The log lines shown (after the filters), as text to copy."""
        return "\n".join(f"{clock} {src} {text}" for _, clock, src, _, text in self.flog.rows)

    @Slot(result=str)
    def messagesText(self):
        m, n = self.proxy, range(self.proxy.rowCount())
        rows = [self.msgs.rows[m.mapToSource(m.index(i, 0)).row()] for i in n]
        return "\n".join(f"{time.strftime('%H:%M:%S', time.localtime(t))} {src} {text}" for t, src, _, text in rows)

    def fsend(self, *cmd):
        if self.fconn is not None:
            try:
                self.fconn.send(cmd)
            except OSError:
                pass

    @Slot(str, str)
    def fleetAccess(self, name, password):
        """Add this laptop's fleet key to a Pi; the password (if any) goes to the fleet process only."""
        self.fsend("access", name, password)

    @Slot(str, str, bool)
    def fleetSetup(self, name, password, replace):
        """Set a Pi up with sudo; the password goes to the fleet process only."""
        self.fsend("setup", name, password, replace)

    @Slot("QVariantList", str)
    def fleetDeploy(self, names, rid):
        self.fsend("deploy", [str(n) for n in names], rid)

    @Slot(str)
    def fleetDownload(self, rid):
        """Download a release's images to this laptop; deploying it then needs no internet."""
        self.fsend("download", rid)

    @Slot(str)
    def fleetForget(self, rid):
        """Delete a release's images from this laptop."""
        self.fsend("forget", rid)

    @Slot(str)
    def setInterface(self, dev):
        """Reach the Pis through this network interface ("": as the kernel routes), also next time."""
        fleet.VIA = dev                     # new terminals; the fleet process has its own
        self.keep("interface", dev)
        self.fsend("interface", dev)

    def keep(self, key, value):
        """Save one setting the window changed outside the Setup page."""
        self.cfg[key] = value
        try:
            config.save(self.cfg)
        except OSError as e:
            self.msgs.add([(time.time(), "GCS", 4, f"Could not save the settings: {e.strerror}")])

    @Slot(str)
    def termOpen(self, name):
        """Open an SSH terminal on a Pi and show it."""
        h = next((h for h in self._fleet if h["name"] == name), None)
        if h:
            self._terms.open({k: h.get(k, "") for k in ("name", "host", "user", "title", "color")})
            self.termShown.emit(len(self._terms.rows) - 1)

    @Slot(str)
    def deskOpen(self, name):
        """Show a Pi's desktop. The one shown before is closed: they share one Wi-Fi."""
        h = next((h for h in self._fleet if h["name"] == name), None)
        if h:
            if self._desk.name != name or self._desk.state_ == "bad":
                self._desk.open({k: h.get(k, "") for k in ("name", "host", "user", "title")})
            self.deskShown.emit()

    @Slot(str, str, str)
    def fleetPower(self, name, what, password):
        """Restart (reboot) a Pi or shut it down (poweroff); "" takes the question for its password back.
        Not while the telemetry says its drone is armed; the Pi asks its own update gate too."""
        h = next((h for h in self._fleet if h["name"] == name), {})
        d = (self.s["drones"].get(h.get("slot")) if self.s and h.get("role") != "test" else None) or {}
        if what and d.get("armed") and d["t"]:
            return self.fsend("note", name, f"{h['title']}'s flight controller is armed: not done", "bad")
        self.fsend("power", name, what, password)

    @Slot()
    def fleetRefresh(self):
        self.fsend("releases")

    @Slot(str)
    def fleetFcCheck(self, name):
        """Listen on the Pi's FC port for a few seconds, read-only (pi/fc-check)."""
        self.fsend("fc", name)

    @Slot(str)
    def fleetTeamAdd(self, text):
        self.fsend("team_add", text)

    @Slot(str)
    def fleetTeamRemove(self, key):
        self.fsend("team_remove", key)

    @Slot()
    def fleetTeamWrite(self):
        self.fsend("team_write")

    def fleetSelHost(self):
        return next((h for h in self._fleet if h["name"] == self._fsel), {})

    def alert(self, key, on, src, text, sev=4, clear=None):
        old = self.alerts.get(key, False)
        if on != old:
            self.alerts[key] = on
            if on:
                self.msgs.add([(time.time(), src, sev, text)])
            elif clear:
                self.msgs.add([(time.time(), src, 6, clear)])

    def awake(self, on):
        """Keep the computer from sleeping while connected: sleep stops the corrections."""
        if on and self.inhibit is None:
            try:
                self.inhibit = subprocess.Popen(["systemd-inhibit", "--what=idle:sleep", "--who=Castor Ground",
                                                 "--why=Sending RTK corrections", "--mode=block", "cat"],
                                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                self.inhibit = False
        elif not on and self.inhibit:
            self.inhibit.stdin.close()          # cat ends, and with it the lock; also if this program dies
            self.inhibit.wait(2)
            self.inhibit = None

    # ---- voice
    def speak(self):
        self.ann.level = 0 if self._mute else self.cfg["voice_level"]
        if self.ann.level and not self.speaker.p:
            self.speaker.start()
        if self.speaker.poll():
            text = self.ann.next()
            if text:
                self.spoken = text
                self.speaker.say(text, self.cfg["voice_volume"])
        elif not self.ann.level or self.speaker.failed:
            self.ann.pending.clear()

    @Slot()
    def testVoice(self):
        self.speaker.start()
        if self.speaker.p:
            self.speaker.say("Drones 1 and 3, R T K fixed.", self.cfg["voice_volume"])

    def setMute(self, v):
        self._mute = v
        self.ann.pending.clear()
        self.muteChanged.emit()

    def callouts(self, i, d, nm, up):
        """Spoken events of one drone; the Announcer joins, delays and limits them."""
        a, p, ev = self.ann, self.prev.setdefault(i, {}), lambda k, x="": self.ann.event(k, i, nm, x)
        if up and not p.get("seen"):
            ev("joined")
        if p.get("seen") and up != p.get("up"):
            a.cancel("restored" if not up else "lost", i)
            ev("restored" if up else "lost")
        p["seen"], p["up"] = p.get("seen") or up, up
        if not up:
            for k in ("rtk_fixed", "rtk_float", "rtk_lost", "mode", "battery", "failsafe"):
                a.cancel(k, i)
            return
        f, q = d["fix"], p.get("fix")
        if f is not None and f != q:
            g = lambda x: "rtk_fixed" if x == 6 else "rtk_float" if x == 5 else "rtk_lost"
            for k in ("rtk_fixed", "rtk_float", "rtk_lost"):
                a.cancel(k, i)
            if f >= 5 or p.get("rtk"):
                # back to what was last spoken: nothing to say
                if g(f) != p.get("rtkk") or not a.said.get((g(f), i, "")):
                    ev(g(f))
                p["rtk"] = True
                p["rtkk"] = g(f)
            p["fix"] = f
        if d["armed"] is not None:
            if p.get("armed") is not None and d["armed"] != p["armed"]:
                a.cancel("disarmed" if d["armed"] else "armed", i)
                ev("armed" if d["armed"] else "disarmed")
            p["armed"] = d["armed"]
        if d["mode"]:
            if p.get("mode") and d["mode"] != p["mode"]:
                a.cancel("mode", i)
                ev("mode", d["mode"])
            p["mode"] = d["mode"]
        bad = d["status"] in (5, 6)
        if bad and not p.get("bad"):
            ev("failsafe")
        elif not bad:
            a.cancel("failsafe", i)
        p["bad"] = bad
        low = self.alerts.get((i, "bat"), False)
        if low and (not p.get("low") or d["armed"]):      # repeats only while armed
            ev("battery")
        elif not low:
            a.cancel("battery", i)
        p["low"] = low

    def refresh(self):
        s, c = self.s, self.cfg
        if s is None:
            self._top = {"base": {"text": "Link process stopped" if self.msgs.rows else "Starting", "state": BAD if self.msgs.rows else OFF, "on": False},
                         "radio": {"text": "--", "state": OFF, "on": False}, "rtcm": {"text": "--", "state": OFF},
                         "lora": {"text": self._ctrl["text"], "state": self._ctrl["state"], "on": self._ctrl["on"],
                                  "port": self._ctrl["port"]},
                         "anyOn": self._ctrl["on"], "allOn": False, "source": self.cfg["source"],
                         "session": "", "n": 0, "qgc": "", "params": "",
                         "status": {"text": "Link process stopped" if self.msgs.rows else "Starting", "state": BAD if self.msgs.rows else OFF}}
            for dr in self._drones:
                dr.set(self.fmt(dr.i, None, {}, None))
            self.topChanged.emit()
            return
        live = {i: d for i, d in s["drones"].items() if d["t"] and age(d["t"]) < c["link_lost"] and d["lat"] and age(d["t_pos"]) < c["link_lost"]}
        for dr in self._drones:
            d = s["drones"][dr.i]
            if s["radio"]["state"] != "off" and not self.flight_hold:
                self.flight_tick(dr.i, d)   # after Disconnect the last telemetry stays: not a new flight
            dr.set(self.fmt(dr.i, d, live, s["rtcm"]["pos"]))
            nm = c["names"][dr.i - 1]
            src = f"D{dr.i}"
            if d["t"] and s["radio"]["state"] != "off":
                a = age(d["t"])
                self.alert((dr.i, "link"), a > c["link_lost"], src, f"{nm}: link lost", 3, f"{nm}: link restored")
                up = a < c["link_lost"]
                if d["fix"] == 6:
                    self.alerts[(dr.i, "had")] = True
                self.alert((dr.i, "rtk"), bool(up and self.alerts.get((dr.i, "had")) and d["fix"] is not None and d["fix"] < 5), src,
                           f"{nm}: RTK lost, GPS is {FIX.get(d['fix'], d['fix'])}", 4, f"{nm}: RTK restored")
                v = d["volt"]
                low = bool(up and v and v < c["batt_crit"])
                self.alert((dr.i, "bat"), low or (self.alerts.get((dr.i, "bat"), False) and bool(v and v < c["batt_crit"] + .2)), src,
                           f"{nm}: battery {v or 0:.1f} V", 2)
                self.callouts(dr.i, d, nm, up)
            elif s["radio"]["state"] == "off":
                for k in ("link", "rtk", "bat"):
                    self.alerts[(dr.i, k)] = False
                self.prev.get(dr.i, {}).update(up=True)
        b, r, t = s["base"], s["radio"], s["rtcm"]
        ST = {"connected": GOOD, "connecting": WARN, "waiting": WARN, "error": BAD, "off": OFF}
        tx = age(t["last"])
        sending = b["state"] == "connected" and r["state"] == "connected" and not r["detail"].startswith("replay")
        bad = b["state"] != "off" and t["last"] > 0 and (tx is None or tx > c["rtcm_warn"])
        was = self.alerts.get("rtcm", False)
        self.alert("rtcm", bad, "GCS", "Corrections stopped", 3, "Corrections running again")
        armed = any(d["armed"] for d in s["drones"].values())
        if armed != self._desk.calm:
            self._desk.calm = armed                 # the drones need the Wi-Fi more
            self.calmChanged.emit()
        if bad and (not was or armed):
            self.ann.cancel("rtcm_run")
            self.ann.event("rtcm_stop")
        elif was and not bad:
            self.ann.cancel("rtcm_stop")
            if b["state"] == "connected":
                self.ann.event("rtcm_run")
        over = t["wire"] > c["wire_limit"] * .9
        self.alert("wire", over, "GCS", "Correction rate is close to the radio limit", 4)
        host, q = f"{c['base_host']}:{c['base_port']}", s.get("qgc") or {"t": 0}
        self._top = {
            "base": {"text": host if b["state"] == "connected" else "Off" if b["state"] == "off" else
                     f"{b['state'].capitalize()}: {b['detail']}" if b["state"] != "connecting" else "Connecting",
                     "state": ST[b["state"]], "on": b["state"] != "off"},
            "radio": {"text": r["detail"] if r["state"] == "connected" else "Off" if r["state"] == "off" else f"{r['state'].capitalize()}: {r['detail']}",
                      "state": ST[r["state"]], "on": r["state"] != "off",
                      "txbuf": f"{r['txbuf']} %" if r["txbuf"] is not None and age(r["t"]) < 10 else "--"},
            "rtcm": {"text": "Off" if b["state"] == "off" else f"{t['bps']:.0f} B/s" if tx is not None and not bad else "No data",
                     "age": agetxt(tx) if b["state"] != "off" else "--",
                     "state": OFF if b["state"] == "off" else BAD if bad else WARN if not sending or tx is None else GOOD,
                     "note": "" if b["state"] == "off" or sending else "not sent: radio off",
                     "bps": f"{t['bps']:.0f} B/s", "wire": f"{t['wire']:.0f} B/s", "limit": f"{c['wire_limit']:.0f} B/s",
                     "lat": f"{t['lat']:.0f} ms" if t["lat"] is not None else "--",
                     "latmax": f"{t['latmax']:.0f} ms" if t["latmax"] is not None else "--",
                     "crc": str(t["crc"]), "dropped": str(t["dropped"]), "unsent": str(t["unsent"]),
                     "pos": "%.7f, %.7f   %.2f m" % t["pos"] if t["pos"] else "--", "txage": agetxt(age(t["last_tx"]))},
            "lora": {"state": self._ctrl["state"], "text": self._ctrl["text"], "on": self._ctrl["on"],
                     "port": self._ctrl["port"]},
            "anyOn": b["state"] != "off" or r["state"] != "off" or self._ctrl["on"],
            "allOn": b["state"] != "off" and r["state"] != "off" and self._ctrl["on"],
            "source": self.cfg["source"], "session": s["session"],
            "qgc": "Not connected" if not q["t"] or age(q["t"]) > 5 else f"Connected, {q['sent']} sent to the drones, {q['refused']} refused" if c["qgc"] else "Connected, only looks",
            "params": ",  ".join(f"{c['names'][i - 1]} {'all ' + str(n) if ok else f'{n} of {of}'}" for i, (n, of, ok) in sorted(q.get("params", {}).items()))}
        self.awake(self._top["anyOn"])
        n = sum(1 for d in s["drones"].values() if d["t"] and age(d["t"]) < c["link_lost"])
        act = lambda k: [c["names"][i - 1] for i in self.lineup.slots if self.alerts.get((i, k))]
        fs = [c["names"][i - 1] for i, d in s["drones"].items() if d["status"] in (5, 6) and d["t"] and age(d["t"]) < c["link_lost"]]
        crit = []
        for names, what in ((fs, "failsafe"), (act("bat"), "battery critical"), (act("link"), "link lost")):
            if names:
                crit.append(f"{', '.join(names)}: {what}")
        if bad:
            crit.append("Corrections stopped")
        if crit:
            st = (";  ".join(crit[:2]) + (f"  (+{len(crit) - 2})" if len(crit) > 2 else ""), BAD)
        elif not self._top["anyOn"]:
            st = ("Disconnected", OFF)
        elif act("rtk"):
            st = (", ".join(act("rtk")) + ": RTK lost", WARN)
        elif r["state"] != "connected":
            st = ("No radio", WARN)
        elif b["state"] != "connected":
            st = ("No base station", WARN)
        elif not n:
            st = ("Waiting for drones", WARN)
        else:
            fx = sum(1 for i, d in s["drones"].items() if d["fix"] == 6 and d["t"] and age(d["t"]) < c["link_lost"])
            st = (f"RTK fixed on all {n}" if fx == n and n > 1 else "RTK fixed" if fx == n else f"RTK fixed {fx} of {n}", GOOD if fx == n else WARN)
        self._top["status"] = {"text": st[0], "state": st[1]}
        self._top["n"] = n
        self.topChanged.emit()
        rows = [{"id": i, "name": NAMES.get(i, ""), "n": e["n"], "size": e["size"], "hz": f"{e['hz']:.1f}" if e["hz"] else "--",
                 "age": agetxt(age(e["t"])), "sent": e["sent"], "lock": i in rtcm.KEEP_ALWAYS} for i, e in sorted(t["ids"].items())]
        if rows != self._rtcm:
            self._rtcm = rows
            self.rtcmChanged.emit()

    def flight_tick(self, i, d):
        """Add up drone i's armed time: every arm/disarm since the first connect, until Disconnect.
        A telemetry gap keeps the clock running while the drone was last seen armed (it is still flying)."""
        f = self.flight.setdefault(i, {"total": 0.0, "since": None, "arms": 0})
        armed = bool(d and d["t"] and d["armed"])
        if armed and f["since"] is None:
            f["since"] = now()
            f["arms"] += 1
        elif not armed and f["since"] is not None and d and d["t"] and d["armed"] is False:
            f["total"] += now() - f["since"]
            f["since"] = None

    def flight_text(self, i):
        f = self.flight.get(i)
        if not f or (not f["arms"]):
            return "--", OFF
        t = f["total"] + (now() - f["since"] if f["since"] is not None else 0)
        h, m, sec = int(t // 3600), int(t % 3600 // 60), int(t % 60)
        return (f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"), (WARN if f["since"] is not None else NORM)

    def fmt(self, i, d, live, base):
        c = self.cfg
        o = {"name": c["names"][i - 1], "seen": False}

        def put(k, text, state=NORM):
            o[k], o[k + "S"] = text, state
        a = age(d["t"]) if d else None
        keys = ("link", "mode", "armed", "gps", "sats", "bat", "batd", "pos", "alt", "speed", "climb", "base", "near", "loss", "rate", "state")
        if a is None:
            for k in keys:
                put(k, "--", OFF)
            o.update(linkS=OFF, link="No link", pct=-1, fixn=0, hdg=-1, brg=-1, live=False, x=0, y=0)
            put("flight", *self.flight_text(i))
            n = self.flight.get(i, {}).get("arms", 0)
            put("arms", str(n) if n else "--", NORM if n else OFF)
            return o
        o["seen"] = True
        lost = a > c["link_lost"]
        put("link", f"No link {agetxt(a)}" if lost else agetxt(a), BAD if lost else WARN if a > c["link_warn"] else GOOD)
        stale = lambda t: lost or age(t) is None or age(t) > c["link_warn"]
        g = lambda st, t=d["t"]: OFF if stale(t) else st
        put("mode", d["mode"] or "--", g(NORM))
        put("armed", "--" if d["armed"] is None else "Armed" if d["armed"] else "Disarmed",
            g(BAD if d["status"] in (5, 6) else WARN if d["armed"] else NORM))
        put("state", {3: "Standby", 4: "Active", 5: "Critical", 6: "Emergency", 2: "Calibrating", 1: "Boot"}.get(d["status"], "--")
            + (f", {d['landed'].lower()}" if d["landed"] and d["landed"] != "--" else ""), g(BAD if d["status"] in (5, 6) else NORM))
        f = d["fix"]
        o["fixn"] = f or 0
        put("gps", FIX.get(f, "--") if f is not None else "--", g(GOOD if f == 6 else WARN if f in (4, 5) else BAD if f is None or f < 3 else NORM, d["t_gps"]))
        h = d["hdop"]
        put("sats", f"{d['sats'] if d['sats'] is not None else '--'} sats   HDOP {f'{h:.2f}' if h is not None else '--'}",
            g(WARN if (d["sats"] or 0) < 10 or (h or 9) > 2 else NORM, d["t_gps"]))
        v, p = d["volt"], d["pct"]
        bs = NORM if v is None else BAD if v < c["batt_crit"] else WARN if v < c["batt_warn"] else GOOD
        put("bat", "--" if v is None else f"{v:.2f} V" + (f"   {p} %" if p is not None else ""), g(bs, d["t_bat"]))
        put("batd", "--" if d["amp"] is None else f"{d['amp']:.1f} A", g(NORM, d["t_bat"]))
        o["pct"] = -1 if p is None else p
        put("pos", "--" if not d["lat"] else f"{d['lat']:.7f}   {d['lon']:.7f}", g(NORM, d["t_pos"]))
        put("alt", "--" if d["relalt"] is None else f"{d['relalt']:.1f} m", g(NORM, d["t_pos"]))
        put("speed", "--" if d["vh"] is None else f"{d['vh']:.1f} m/s", g(NORM, d["t_pos"]))
        put("climb", "--" if d["vz"] is None else f"{d['vz']:+.1f} m/s", g(NORM, d["t_pos"]))
        o["hdg"] = -1 if d["hdg"] is None or stale(d["t_hdg"]) else d["hdg"]
        o["live"], o["x"], o["y"], o["brg"] = i in live, 0, 0, -1
        ref = base or self.ref
        if i in live:
            if not ref:
                ref = self.ref = (d["lat"], d["lon"])
            k = math.radians(1) * 6371000
            o["x"], o["y"] = (d["lon"] - ref[1]) * k * math.cos(math.radians(ref[0])), (d["lat"] - ref[0]) * k
            if base:
                o["brg"] = math.degrees(math.atan2(-o["x"], -o["y"])) % 360
        o["base_known"] = bool(base)
        put("base", "--" if not (base and d["lat"]) else f"{rtcm.distance(base[0], base[1], d['lat'], d['lon']):.1f} m", g(NORM, d["t_pos"]))
        ds = [(rtcm.distance(d["lat"], d["lon"], x["lat"], x["lon"]), j) for j, x in live.items() if j != i] if i in live else []
        put("near", f"{min(ds)[0]:.1f} m to D{min(ds)[1]}" if ds else "--", g(NORM, d["t_pos"]))
        put("loss", "--" if d["loss"] is None else f"{d['loss']:.1f} %", g(WARN if (d["loss"] or 0) > 10 else NORM))
        put("rate", "--" if d["rate"] is None else f"{d['rate']:.0f} B/s", g(NORM))
        put("flight", *self.flight_text(i))
        n = self.flight.get(i, {}).get("arms", 0)
        put("arms", str(n) if n else "--", NORM if n else OFF)
        return o

    # ---- actions
    @Slot(str)
    def toggle(self, which):
        """One link on or off: "base", "radio" or "lora"."""
        on = self._top[which]["on"]
        if which == "radio":
            if on:
                self.flight.clear()         # flight times count from the next connect
            self.flight_hold = on
        if which == "lora":
            self.lora.disconnect() if on else self.lora.connect()
            self.refreshCtrl()
            return self.refresh()
        self.send("disconnect", [which]) if on else self.send("connect", config.effective(self.cfg), [which])

    @Slot()
    def connectAll(self):
        """The top bar's one button: the base station, the base radio and the LoRa receiver.

        It only ever adds: while any of the three is missing it connects those and leaves the
        others as they are, so pressing it again after one failed does not drop the ones that
        work. Once all three are engaged it becomes Disconnect and lets go of all three.

        Wi-Fi is not in here. It has its own button (wifiToggle), because the Pis, the terminals,
        the desktops and a deploy all go over it, and because it has to be up before a simulator
        on another computer can be reached at all."""
        if self._top["allOn"]:
            self.flight.clear()             # flight times count from the next connect
            self.flight_hold = True
            self.lora.disconnect()
            self.send("disconnect", ["base", "radio"])
        else:
            want = [k for k in ("base", "radio") if not self._top[k]["on"]]
            if "radio" in want:
                self.flight_hold = False
            if want:
                self.send("connect", config.effective(self.cfg), want)
            if not self._top["lora"]["on"]:
                self.lora.connect()
        self.refreshCtrl()

    @Slot()
    def wifiToggle(self):
        """Connect or disconnect the Wi-Fi interface the top bar shows. NetworkManager picks the
        saved connection itself, so no network name or password is kept by this program (net.py)."""
        w = self._wifi
        dev = w.get("dev") or w.get("chosen") or ""
        if not dev:
            return self.msgs.add([(time.time(), "GCS", 4, "No network interface to connect: choose one first")])
        self.fsend("wifi", dev, "down" if w.get("ip") else "up")

    @Slot(str, str)
    def setWifiFor(self, which, name):
        """One of the top bar's two network dropdowns: the base station's network, or the drones'.
        The name is a saved NetworkManager profile, so no password passes through here. Choosing a
        network also brings it up, on an interface that has no address; "" only clears the choice
        and takes that network down."""
        key = {"base": "wifi_base", "drones": "wifi_drones"}.get(which)
        if key is None:
            return
        was = self.cfg[key]
        if name == was:
            return
        self.keep(key, name)
        self.cfgChanged.emit()
        if name:
            self.fsend("wifi", name, "profile")
        elif was:
            self.fsend("wifi", was, "off")

    @Slot(str)
    def setSource(self, src):
        """Real hardware, or a simulator's mock links. Not while anything is connected: the links
        would then be half on one and half on the other."""
        if src not in ("real", "sim") or src == self.cfg["source"]:
            return
        if self._top["anyOn"]:
            return self.msgs.add([(time.time(), "GCS", 4,
                                   "Disconnect before changing between real hardware and the simulator")])
        self.keep("source", src)
        self.cfgChanged.emit()
        self.ctrlChanged.emit()         # the team panel is offered for a simulator alone
        self.send("config", config.effective(self.cfg))
        self.refresh()

    @Slot("QVariantMap", result=str)
    def saveCfg(self, m):
        c = dict(self.cfg)
        try:
            for k, v in m.items():
                if k not in config.DEFAULTS:
                    continue
                t = type(config.DEFAULTS[k])
                c[k] = list(v) if t is list else t(v.strip() if isinstance(v, str) else v)
            if not c["base_host"]:
                return "Host address is empty"
            if not all(0 < c[k] < 65536 for k in ("base_port", "mirror_port", "sim_radio_port", "sim_lora_port", "sim_base_port")):
                return "Port must be 1 to 65535"
            if c["source"] not in ("real", "sim"):
                return "Connect to must be real hardware or the simulator"
            if c["source"] == "sim" and not c["sim_host"].strip():
                return "The simulator's address is empty"
            if not 200 <= c["wire_limit"] <= 5000:
                return "Radio limit must be 200 to 5000 B/s"
            if c["link_warn"] >= c["link_lost"]:
                return "Link warning must be shorter than link lost"
            if not 0 <= c["qgc"] < len(QGC_MAY):
                return "Not a setting for QGroundControl"
            if not 0 <= c["voice_level"] <= 3 or not 0 <= c["voice_volume"] <= 100:
                return "Voice volume must be 0 to 100"
            if c["batt_crit"] > c["batt_warn"]:
                return "Critical battery must be below the warning"
            config.save(c)
        except (ValueError, TypeError):
            return "One of the numbers is not valid"
        except OSError as e:
            return f"Could not save: {e.strerror}"
        link_keys = ("base_host", "base_port", "mountpoint", "username", "password", "source", "sim_host", "sim_base_port")
        radio_keys = ("radio_port", "baud", "source", "sim_host", "sim_radio_port")
        again = []
        if self._top["base"].get("on") and any(c[k] != self.cfg[k] for k in link_keys):
            again.append("base")
        if self._top["radio"].get("on") and any(c[k] != self.cfg[k] for k in radio_keys):
            again.append("radio")
        self.cfg = c
        self.cfgChanged.emit()
        self.send("config", config.effective(c))
        if again:
            self.send("connect", config.effective(c), again)
        self.refresh()
        return ""

    @Slot(int, bool)
    def sendId(self, mid, on):
        d = set(self.cfg["rtcm_drop"])
        d.discard(mid) if on else d.add(mid)
        self.saveCfg({"rtcm_drop": sorted(d)})

    @Slot(str)
    def mark(self, text):
        self.send("mark", text or "event")

    @Slot(str)
    def filterMsgs(self, key):
        self.proxy.beginResetModel()
        self.proxy.key = key
        self.proxy.endResetModel()

    @Slot()
    def scanPorts(self):
        self._ports = [{"value": "auto", "text": "Automatic"}] + [{"value": p, "text": f"{p.replace('/dev/', '')}  {n}"} for p, n in radio_ports()]
        cur = self.cfg["radio_port"]
        if cur not in [p["value"] for p in self._ports]:
            self._ports.append({"value": cur, "text": cur})
        self.portsChanged.emit()

    muted = Property(bool, lambda s: s._mute, setMute, notify=muteChanged)
    top = Property("QVariantMap", lambda s: s._top, notify=topChanged)
    rtcmRows = Property("QVariantList", lambda s: s._rtcm, notify=rtcmChanged)
    conf = Property("QVariantMap", lambda s: s.cfg, notify=cfgChanged)
    # Where the drone cards come from (team.py): the setup's name, its source, any setup that was skipped
    lineupInfo = Property("QVariantMap", lambda s: {"text": s.lineup.text, "name": s.lineup.name, "source": s.lineup.source,
                                                    "problems": list(s.lineup.problems), "payload": s.lineup.payload}, constant=True)
    # Why the Control page's team panel is off, "" when it is on. One source of truth: the
    # slots refuse for the same reason, so a stale button cannot send anything.
    teamWhy = Property(str, lambda s: s.team_ok(), notify=ctrlChanged)
    testWhy = Property(str, lambda s: s.test_ok(), notify=ctrlChanged)        # flight tests (feat/flight-tests)
    testRtk = Property(str, lambda s: s.rtk_note(), notify=ctrlChanged)
    ports = Property("QVariantList", lambda s: s._ports, notify=portsChanged)
    drones = Property("QVariantList", lambda s: s._drones, constant=True)
    terms = Property(QObject, lambda s: s._terms, constant=True)
    desk = Property(QObject, lambda s: s._desk, constant=True)
    deskCalm = Property(bool, lambda s: s._desk.calm, notify=calmChanged)
    qgc = Property(QObject, lambda s: s._qgc, constant=True)
    qgcMay = Property("QVariantList", lambda s: [{"text": t, "value": i} for i, t in enumerate(QGC_MAY)], constant=True)
    fleet = Property("QVariantList", lambda s: s._fleet, notify=fleetChanged)
    fleetSel = Property(str, lambda s: s._fsel, notify=fleetSelChanged)
    fleetHost = Property("QVariantMap", fleetSelHost, notify=fleetChanged)
    fleetLog = Property(QObject, lambda s: s.flog, constant=True)
    fleetCount = Property(int, lambda s: len(s.flog.rows), notify=fleetSelChanged)
    fleetTotal = Property(int, lambda s: len(s.flogs[s._fsel]) if s._fsel else 0, notify=fleetSelChanged)
    fleetDir = Property(str, lambda s: s.fdir, notify=fleetChanged)
    fleetConf = Property(str, lambda s: s.fconf, notify=fleetChanged)
    wifi = Property("QVariantMap", lambda s: s._wifi, notify=wifiChanged)
    wifiName = Property(str, lambda s: net.CASTOR, constant=True)
    ctrl = Property("QVariantMap", lambda s: s._ctrl, notify=ctrlChanged)
    fleetKey = Property(str, lambda s: s.fkey, notify=fleetChanged)
    fleetReleases = Property("QVariantList", lambda s: s._rels, notify=fleetDeployChanged)
    fleetDeployNote = Property("QVariantList", lambda s: s._dep, notify=fleetDeployChanged)
    fleetTeam = Property("QVariantList", lambda s: s._team["keys"], notify=fleetTeamChanged)
    fleetTeamNote = Property("QVariantList", lambda s: s._team["note"], notify=fleetTeamChanged)
    messages = Property(QObject, lambda s: s.proxy, constant=True)


NAMES = {1002: "GPS L1 observations", 1004: "GPS L1/L2 observations", 1005: "Base position", 1006: "Base position with height",
         1010: "GLONASS L1 observations", 1012: "GLONASS L1/L2 observations", 1033: "Receiver description", 1230: "GLONASS biases"}
for _b, _n in ((1070, "GPS"), (1080, "GLONASS"), (1090, "Galileo"), (1100, "SBAS"), (1110, "QZSS"), (1120, "BeiDou")):
    for _k in range(1, 8):
        NAMES[_b + _k] = f"{_n} MSM{_k}"


def main():
    ctx = mp.get_context("spawn")
    conn, child = ctx.Pipe()
    lineup = team.load()           # the setup's team, once: all three processes lay it out the same way
    fleet.PAYLOAD, fleet.TEAM_IDS = lineup.payload, lineup.drones
    proc = ctx.Process(target=link_main, args=(dict(config.load(), slots=list(lineup.slots)), child), name="swarmgcs-link")
    proc.start()
    child.close()
    fconn, fchild = ctx.Pipe()      # the fleet process: SSH status and logs of every Pi
    fproc = ctx.Process(target=fleet_main, args=(fchild, config.load()["interface"], lineup.payload, list(lineup.drones)),
                        name="swarmgcs-fleet", daemon=True)
    fproc.start()
    fchild.close()
    QQuickStyle.setStyle("Basic")
    app = QGuiApplication(sys.argv)
    app.setApplicationName("Castor Ground")
    app.setDesktopFileName("swarmgcs")
    f = QFont("Open Sans")
    f.setPixelSize(12)
    app.setFont(f)
    bridge = Bridge(conn, fconn, lineup)
    bridge.msgs.add([(time.time(), "GCS", 6, f"Team: {lineup.text}, drones {', '.join(map(str, lineup.drones))}, payload FC {lineup.payload}")]
                    + [(time.time(), "GCS", 4, f"Setup skipped: {p}") for p in lineup.problems])
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("gcs", bridge)
    engine.load(QUrl.fromLocalFile(os.path.join(os.path.dirname(__file__), "qml", "Main.qml")))
    if not engine.rootObjects():
        bridge.send("quit")
        proc.join(3)
        sys.exit(1)
    if bridge.cfg["wifi_connect"]:
        # The two networks chosen in the top bar, drones first: each goes onto a Wi-Fi interface
        # that has no address, so neither can drop the network this laptop is already reached on.
        for key in ("wifi_drones", "wifi_base"):
            if bridge.cfg[key]:
                bridge.fsend("wifi", bridge.cfg[key], "profile")
    if bridge.cfg["autoconnect"]:
        bridge.send("connect", config.effective(bridge.cfg), ["base", "radio"])
        bridge.lora.connect()
    shot = os.environ.get("SWARMGCS_SHOT")          # "file:page:seconds" for automated screenshots
    if shot:
        path, page, sec = shot.rsplit(":", 2)
        w = engine.rootObjects()[0]
        w.setProperty("page", int(page))
        QTimer.singleShot(int(float(sec) * 1000), lambda: (w.grabWindow().save(path), app.quit()))
    rc = app.exec()
    bridge._desk.close()
    bridge._qgc.stop()                              # before the window it is in goes
    del engine
    bridge.speaker.stop()
    bridge.lora.stop()
    bridge._terms.closeAll()
    bridge.awake(False)
    bridge.nt.setEnabled(False)
    bridge.send("quit")
    try:
        fconn.send(("quit",))
    except OSError:
        pass
    proc.join(4)
    if proc.is_alive():
        proc.terminate()
    fproc.join(4)
    if fproc.is_alive():
        fproc.terminate()
    sys.exit(rc)
