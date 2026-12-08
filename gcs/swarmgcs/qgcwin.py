"""QGroundControl inside the dashboard's window: the released program, unchanged, started when its
page is opened first and moved into that page (Qgc.qml).

It is a process of its own and gets the drones' telemetry like any QGroundControl on this computer,
by UDP from the link process, which also decides what it may send (qgc.py). It must not take the
telemetry radio or the base away from the dashboard, so its own search for radios and RTK receivers
is switched off at every start. A flight controller on this computer's USB is its business alone.

Its settings, logs and offline maps are in <state>/qgc.
"""
import os
import subprocess
import time

from PySide6.QtCore import Property, QObject, QSettings, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication, QWindow

from . import config

PROGRAM = os.environ.get("CASTOR_QGC") or "/opt/qgc/AppRun"         # unpacked in the image (docker/Dockerfile)
HOME = os.path.join(config.STATE or os.path.expanduser("~/.castor"), "qgc")
INI = os.path.join(".config", "QGroundControl", "QGroundControl.ini")
# what counts at every start, and what only a first start needs
ALWAYS = {"AutoConnect/autoConnectUDP": True, "AutoConnect/autoConnectSiKRadio": False, "AutoConnect/autoConnectRTKGPS": False, "AutoConnect/autoConnectLibrePilot": False,
          "AutoConnect/autoConnectZeroConf": False, "MainWindowState/visibility": QWindow.Windowed.value}
ONCE = {"AutoConnect/autoConnectPixhawk": True, "firstRunPromptIdsShown": "3", "audioMuted": True}


def settings(home, port, size=(1200, 700)):
    path = os.path.join(home, INI)
    new = not os.path.exists(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    s = QSettings(path, QSettings.IniFormat)
    for k, v in (dict(ONCE, **ALWAYS) if new else ALWAYS).items():
        s.setValue(k, v)
    s.setValue("AutoConnect/udpListenPort", port)
    for k, v in zip(("x", "y", "width", "height"), (0, 0) + tuple(size)):
        s.setValue("MainWindowState/" + k, v)
    s.sync()


def find(d, pid):
    """The X11 id of the main window of a process, 0 while there is none."""
    from Xlib import X, error
    tag = d.intern_atom("_NET_WM_PID")

    def below(w, depth):
        for c in w.query_tree().children if depth else ():
            yield c
            try:
                yield from below(c, depth - 1)
            except error.XError:
                pass                                    # gone in the meantime
    for w in below(d.screen().root, 3):
        try:
            v = w.get_full_property(tag, X.AnyPropertyType)
            if v and v.value[0] == pid and w.get_attributes().map_state == X.IsViewable and w.get_geometry().width > 300:
                return w.id
        except error.XError:
            pass
    return 0


class Qgc(QObject):
    changed = Signal()

    def __init__(self, parent=None, port=lambda: 14550):
        super().__init__(parent)
        self.port, self.p, self.win, self.d, self.t0 = port, None, None, None, 0.0
        self.inside, self.step, self.t1 = False, 0, 0.0         # putting the window into the page: enter()
        self.state_ = "off" if os.path.exists(PROGRAM) and QGuiApplication.platformName() == "xcb" else "none"
        self.text_ = "" if self.state_ == "off" else "This dashboard image has no QGroundControl in it: update it" if not os.path.exists(PROGRAM) else "QGroundControl can be shown here on an X11 screen only"
        self.look = QTimer(self, interval=100)
        self.look.timeout.connect(self.watch)

    def set(self, state, text=""):
        self.state_, self.text_ = state, text
        self.changed.emit()

    @Slot(int, int)
    def start(self, w=1200, h=700):
        if self.p or self.state_ == "none":
            return
        settings(HOME, self.port(), (max(400, w), max(300, h)))
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "QT_QPA_PLATFORM")}
        try:
            from Xlib import display
            self.d = self.d or display.Display()
            with open(os.path.join(HOME, "last.log"), "w") as log:
                # it ends with the dashboard, however that ends
                self.p = subprocess.Popen(["setpriv", "--pdeathsig", "TERM", PROGRAM, "--allow-multiple"], env=dict(env, HOME=HOME, QT_QPA_PLATFORM="xcb"),
                                          cwd=HOME, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        except Exception as e:              # Xlib has its own for every way a display can refuse
            return self.set("off", f"Could not start QGroundControl: {e}")
        self.t0 = time.monotonic()
        self.look.setInterval(100)
        self.look.start()
        self.set("wait", "Starting QGroundControl")

    def watch(self):
        if self.p.poll() is not None:
            return self.ended("QGroundControl was closed" if self.win or self.p.returncode == 0 else f"QGroundControl stopped ({self.p.returncode}): see {HOME}/last.log")
        if self.win:
            if not self.inside:
                self.enter()
            return
        wid = find(self.d, self.p.pid)
        if wid:
            self.win = QWindow.fromWinId(wid)
            self.set("on")
        elif time.monotonic() - self.t0 > 60:
            self.stop()
            self.set("off", f"QGroundControl did not open a window: see {HOME}/last.log")

    def enter(self):
        """Put QGroundControl's window inside the page's window in X11 too, a step at a time.

        WindowContainer (Qgc.qml) makes the page's window the parent of this one and gives it its
        place and size, but all it does in X is ask for the window to be moved there. By then the
        window manager has the window in a frame of its own, and it answers by taking it back out:
        a manager that stops managing a window puts it under the root window again, where it is
        mapped, seen and framed anew. So the window has to be taken off the screen first, which
        makes the manager drop the frame for good, and only then moved in and shown again. The
        manager needs a moment for its half, hence the steps, and it may still be quicker than us,
        hence the check at the end and starting over.
        """
        host = self.win.parent()                        # WindowContainer sets it, a frame or two after the window is found
        if host is None:
            return
        if not self.t1:
            self.t1 = time.monotonic()
        try:
            w = self.d.create_resource_object("window", int(self.win.winId()))
            root, parent, want = self.d.screen().root.id, w.query_tree().parent.id, int(host.winId())
            if self.step == 0:                          # ask the manager to let the window go
                w.unmap()
                self.step = 1
            elif self.step == 1 and parent == root:     # it has dropped the frame: move the window in and show it
                g = self.win.geometry()                 # where the page wants it, inside the page's window
                w.reparent(self.d.create_resource_object("window", want), g.x(), g.y())
                w.map()
                self.step = 2
            elif self.step >= 2:                        # it stays in only if the manager leaves it alone
                self.step = self.step + 1 if parent == want else 0
                self.inside = self.step > 5
            self.d.sync()
        except Exception as e:                          # X11 has its own for every way this can go wrong
            print(f"qgc: could not move QGroundControl's window into the page: {e}", flush=True)
            self.inside = True
        if not self.inside and time.monotonic() - self.t1 > 10:
            print("qgc: the window manager keeps QGroundControl's window out of the page; it stays a window of its own", flush=True)
            self.inside = True
        if self.inside:
            self.look.setInterval(500)                  # from here the timer only watches for the end

    def ended(self, text=""):
        self.look.stop()
        self.inside, self.step, self.t1 = False, 0, 0.0
        self.p, win, self.win = None, self.win, None
        self.set("off", text)                           # the page lets go of the window first
        if win:
            win.deleteLater()

    @Slot()
    def stop(self):
        if not self.p:
            return
        p = self.p
        self.ended("QGroundControl was closed")         # a text: the page starts it again when asked, not by itself
        p.terminate()
        try:
            p.wait(4)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()

    state = Property(str, lambda s: s.state_, notify=changed)           # none | off | wait | on
    text = Property(str, lambda s: s.text_, notify=changed)
    window = Property(QObject, lambda s: s.win, notify=changed)
