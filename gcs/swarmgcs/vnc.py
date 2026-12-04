"""The Desktop page: a Pi's desktop in the dashboard's window, over SSH.

pi/desktop starts a VNC server on the Pi for as long as the SSH connection lives; nothing of it is
reachable from the network. Here is the other end: Rfb speaks the protocol (RFC 6143, and the Tight
encoding) and keeps the picture, Desktop is the connection as the window sees it, with a thread that
reads, View shows the picture and sends mouse and keys.

The Wi-Fi carries the drones' own traffic too, so the dashboard holds back: the next picture is asked
for only when the last one is here, at the pace the limit allows, and none while nobody looks.
"""
import json
import os
import shlex
import struct
import subprocess
import threading
import time
import zlib

from PySide6.QtCore import Property, QObject, QRectF, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QCursor, QImage, QPainter, QPixmap, qRgb
from PySide6.QtQml import qmlEngine
from PySide6.QtQuick import QQuickItem

from . import fleet, release, term

RAW, COPY, TIGHT, CURSOR, SIZE, SIZES, LAST = 0, 1, 7, -239, -223, -308, -224
FPS = 20                                    # most pictures a second
LIMITS = (1, 2, 4, 8, 0)                    # Mbit/s to choose from, 0: none
LEAST, MOST = QSize(1024, 600), QSize(1920, 1080)       # a screen without a monitor takes the size of the window, within these


def command(h):
    """ssh with keys only, on a connection of its own: a big picture must not hold up the status probes."""
    with open(os.path.join(release.PI, "desktop")) as f:
        src = f.read()
    o = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3", "-o", "ControlPath=none"] + fleet.host_opts(h)
    if os.path.exists(fleet.KEY):
        o += ["-i", fleet.KEY]
    return o + [f"{h['user']}@{h['host']}", "exec python3 -c " + shlex.quote(src)]


class Broken(ValueError):
    """What came is not what the protocol allows."""


class Rfb:
    """One connection. read(n) gives exactly n bytes or raises EOFError."""

    def __init__(self, read, write, photo=False):
        self.read, self.photo, self.lock, self.out = read, photo, threading.Lock(), write
        self.z = [zlib.decompressobj() for _ in range(4)]
        self.img, self.screen, self.cursor = QImage(), None, None       # screen: (id, flags) if its size can change

    def write(self, b):
        with self.lock:                                 # keys and mouse come from the window's thread
            self.out(b)

    def num(self, f):
        return struct.unpack(f, self.read(struct.calcsize(f)))[0]

    def start(self):
        if self.read(12)[:4] != b"RFB ":
            raise Broken("the Pi does not answer as a VNC server")
        self.write(b"RFB 003.008\n")
        if 1 not in self.read(self.num("B")):
            raise Broken("the VNC server wants a password or refuses")
        self.write(b"\x01")
        if self.num(">I"):
            raise Broken("the VNC server refuses")
        self.write(b"\x01")                             # others may look too
        w, h = struct.unpack(">HH", self.read(4))
        self.read(16)
        self.read(self.num(">I"))
        self.write(struct.pack(">BxxxBBBBHHHBBBxxx", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))      # as QImage.Format_RGB32
        self.encodings()
        self.resized(w, h)

    def encodings(self):
        """Lossless is smaller for windows and text, JPEG for photos and video."""
        e = [TIGHT, COPY, RAW, CURSOR, SIZES, SIZE, LAST, -250] + ([-27] if self.photo else [])
        self.write(struct.pack(f">BxH{len(e)}i", 2, len(e), *e))

    def resized(self, w, h):
        self.img = QImage(w, h, QImage.Format_RGB32)
        self.img.fill(QColor("#101010"))

    def ask(self, whole=False, size=None):
        self.write(struct.pack(">BBHHHH", 3, not whole, 0, 0, *(size or (self.img.width(), self.img.height()))))

    def want(self, w, h):
        """Another size. A Pi with a monitor refuses. True if it was asked for."""
        if not self.screen or w < 1 or (w, h) == (self.img.width(), self.img.height()):
            return False
        self.write(struct.pack(">BxHHBxIHHHHI", 251, w, h, 1, self.screen[0], 0, 0, w, h, self.screen[1]))
        return True

    def key(self, sym, down):
        self.write(struct.pack(">BBxxI", 4, down, sym))

    def pointer(self, mask, x, y):
        self.write(struct.pack(">BBHH", 5, mask, max(0, min(self.img.width() - 1, x)), max(0, min(self.img.height() - 1, y))))

    def message(self):
        """Read one message. True if it was a picture."""
        t = self.num("B")
        if t == 0:
            self.read(1)
            n = self.num(">H")
            while n:
                x, y, w, h, enc = struct.unpack(">HHHHi", self.read(12))
                if enc == LAST:
                    break
                self.rect(x, y, w, h, enc)
                n -= n != 0xFFFF                        # 0xffff: until LAST
            return True
        if t == 3:                                      # the Pi's clipboard
            self.read(3)
            self.read(abs(self.num(">i")))
        elif t != 2:                                    # 2: the bell
            raise Broken(f"the VNC server sent an unknown message ({t})")
        return False

    def paint(self, x, y, img):
        p = QPainter(self.img)
        p.drawImage(x, y, img)
        p.end()

    def rect(self, x, y, w, h, enc):
        if enc == TIGHT:
            self.tight(x, y, w, h)
        elif enc == RAW:
            self.paint(x, y, QImage(self.read(w * h * 4), w, h, w * 4, QImage.Format_RGB32))
        elif enc == COPY:
            self.paint(x, y, self.img.copy(*struct.unpack(">HH", self.read(4)), w, h))
        elif enc == SIZE:
            self.resized(w, h)
        elif enc == SIZES:                              # y: why it did not change, 0: it did
            s = [struct.unpack(">IHHHHI", self.read(16)) for _ in range(self.num(">Bxxx"))]
            self.screen = (s[0][0], s[0][5]) if len(s) == 1 else None
            if (w, h) != (self.img.width(), self.img.height()):
                self.resized(w, h)
        elif enc == CURSOR:
            px, mask = self.read(w * h * 4), self.read((w + 7) // 8 * h)
            if w and h:
                m = QImage(mask, w, h, (w + 7) // 8, QImage.Format_Mono)
                m.setColorTable([0xFF000000, 0xFFFFFFFF])
                c = QImage(px, w, h, w * 4, QImage.Format_RGB32).convertToFormat(QImage.Format_ARGB32)
                c.setAlphaChannel(m.convertToFormat(QImage.Format_Grayscale8))
                self.cursor = (c, x, y)
        else:
            raise Broken(f"the VNC server sent an unknown encoding ({enc})")

    def length(self):
        n = 0
        for s in (0, 7, 14):
            b = self.num("B")
            n |= (b if s == 14 else b & 127) << s
            if b < 128:
                break
        return n

    def tight(self, x, y, w, h):
        c = self.num("B")
        for i in range(4):
            if c >> i & 1:
                self.z[i] = zlib.decompressobj()
        c >>= 4
        if c == 8:                                      # one colour
            p = QPainter(self.img)
            p.fillRect(x, y, w, h, QColor(*self.read(3)))
            p.end()
            return
        if c == 9:
            self.paint(x, y, QImage.fromData(self.read(self.length()), "JPG"))
            return
        kind, table = self.num("B") if c & 4 else 0, []
        if c > 9 or kind > 2:
            raise Broken("the VNC server sent a broken picture")
        if kind == 1:
            n = self.num("B") + 1
            t = self.read(3 * n)
            table = [qRgb(*t[i:i + 3]) for i in range(0, 3 * n, 3)]
        row = w * 3 if kind != 1 else w if len(table) > 2 else (w + 7) // 8
        d = self.read(row * h) if row * h < 12 else self.z[c & 3].decompress(self.read(self.length()))
        if len(d) != row * h:
            raise Broken("the VNC server sent a broken picture")
        if kind == 2:
            d = ungradient(d, row)
        img = QImage(d, w, h, row, QImage.Format_RGB888 if kind != 1 else QImage.Format_Indexed8 if len(table) > 2 else QImage.Format_Mono)
        img.setColorTable(table)
        self.paint(x, y, img)


def ungradient(d, row):
    """Tight's gradient filter: each byte is the difference to what left, up and upper left let expect."""
    o = bytearray(len(d))
    for i, v in enumerate(d):
        left = o[i - 3] if i % row > 2 else 0
        up = o[i - row] if i >= row else 0
        both = o[i - row - 3] if i % row > 2 and i >= row else 0
        o[i] = v + max(0, min(255, left + up - both)) & 255
    return bytes(o)


class Desktop(QObject):
    """The one connection the Desktop page has."""
    changed, fresh, told = Signal(), Signal(), Signal(int, str, str)

    def __init__(self, parent=None, limit=4, photo=False, make=command):
        super().__init__(parent)
        self.make, self.save = make, lambda k, v: None
        self.h, self.p, self.rfb, self.shown = {}, None, None, QImage()
        self.run = 0                                    # counts the connections, so an old thread keeps quiet
        self.go = threading.Event()                     # somebody looks
        self.state_, self.text_, self.info_, self.limit_, self.photo_, self.look_ = "off", "", "", limit, photo, False
        self.got = self.pics = 0
        self.wants = QSize()                            # what fits the window, if the Pi's screen can have any size
        self.calm = False                               # a drone is armed: 1 Mbit/s at most
        self.told.connect(self.hear)
        self.tick = QTimer(self, interval=1000)
        self.tick.timeout.connect(self.count)

    def open(self, h):
        self.close()
        self.h = dict(h)
        self.p = subprocess.Popen(self.make(h), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        self.got = self.pics = 0
        self.hear(self.run, "wait", "Connecting")
        self.tick.start()
        threading.Thread(target=self.work, args=(self.p, self.run), daemon=True).start()

    @Slot()
    def again(self):
        if self.h:
            self.open(self.h)

    @Slot()
    def close(self):
        self.run += 1
        p, self.p, self.rfb, self.shown = self.p, None, None, QImage()
        self.tick.stop()
        if p:                                           # the Pi's side ends with the connection
            p.terminate()
            threading.Thread(target=p.wait, daemon=True).start()
        self.h = {}
        self.hear(self.run, "off", "")

    def hear(self, run, state, text):
        if run == self.run:
            self.state_, self.text_, self.info_ = state, text, ""
            self.changed.emit()

    def count(self):
        if self.state_ == "on":
            self.info_, self.got, self.pics = f"{self.got * 8 / 1e6:.1f} Mbit/s, {self.pics} pictures/s", 0, 0
            self.changed.emit()

    def work(self, p, run):
        """The thread of one connection: reads, and crosses over to the window by signals only."""
        total = 0

        def read(n):
            nonlocal total
            out = b""
            while len(out) < n:
                b = p.stdout.read(n - len(out))
                if not b:
                    raise EOFError
                out += b
            total += n
            return out

        def write(b):
            try:
                p.stdin.write(b)
            except (OSError, ValueError):
                pass                                    # the reading side tells that it is gone
        on = False
        try:
            line = b""
            while not line.endswith(b"\n"):
                line += read(1)
            d = json.loads(line)
            if not d["ok"]:
                raise Broken(d["why"])
            rfb = Rfb(read, write, self.photo_)
            rfb.start()
            rfb.ask(True, (16, 16))                     # a corner: whether its size can change comes with it
            while not rfb.message():
                pass
            if rfb.want(self.wants.width(), self.wants.height()):
                time.sleep(.5)                          # else a whole picture in the old size comes first
            rfb.ask(True)
            while run == self.run:
                before = total
                if not rfb.message():
                    continue
                size = total - before
                self.got, self.pics = self.got + size, self.pics + 1
                self.shown = rfb.img.copy()             # the window's own: this one is painted on while it looks
                if not on:
                    on, self.rfb = True, rfb
                    self.told.emit(run, "on", "")
                self.fresh.emit()
                limit = 1 if self.calm else self.limit_
                time.sleep(max(1 / FPS, size * 8e-6 / limit if limit else 0))
                while run == self.run and not self.go.wait(1):
                    pass
                rfb.ask()
        except (EOFError, OSError):
            p.wait()
            why = "" if on else fleet.ssh_error(p.stderr.read().decode(errors="replace"))[1]
            self.told.emit(run, "bad", why or "The connection ended")
        except (ValueError, KeyError, struct.error, zlib.error) as e:
            self.told.emit(run, "bad", str(e)[:1].upper() + str(e)[1:])
            p.terminate()
        self.rfb = None if run == self.run else self.rfb

    # ---- what the window sets
    def setLimit(self, v):
        self.limit_ = v
        self.save("desk_limit", v)
        self.changed.emit()

    def setPhoto(self, v):
        self.photo_ = v
        self.save("desk_photo", v)
        if self.rfb:
            self.rfb.photo = v
            self.rfb.encodings()
        self.changed.emit()

    def setLook(self, v):
        self.look_ = v
        self.changed.emit()

    @Slot(bool)
    def watch(self, on):
        """Pictures are asked for only while the page is shown."""
        self.go.set() if on else self.go.clear()

    state = Property(str, lambda s: s.state_, notify=changed)           # off | wait | on | bad
    text = Property(str, lambda s: s.text_, notify=changed)
    info = Property(str, lambda s: s.info_, notify=changed)
    name = Property(str, lambda s: s.h.get("name", ""), notify=changed)
    title = Property(str, lambda s: s.h.get("title", ""), notify=changed)
    size = Property(str, lambda s: f"{s.shown.width()} × {s.shown.height()}" if s.state_ == "on" else "", notify=changed)
    limits = Property("QVariantList", lambda s: list(LIMITS), constant=True)
    limit = Property(int, lambda s: s.limit_, setLimit, notify=changed)
    photo = Property(bool, lambda s: s.photo_, setPhoto, notify=changed)
    lookOnly = Property(bool, lambda s: s.look_, setLook, notify=changed)


# keys that are no letters, as X11 keysyms
SYMS = {Qt.Key_Backspace: 0xFF08, Qt.Key_Tab: 0xFF09, Qt.Key_Backtab: 0xFF09, Qt.Key_Return: 0xFF0D, Qt.Key_Enter: 0xFF8D, Qt.Key_Escape: 0xFF1B, Qt.Key_Delete: 0xFFFF,
        Qt.Key_Home: 0xFF50, Qt.Key_Left: 0xFF51, Qt.Key_Up: 0xFF52, Qt.Key_Right: 0xFF53, Qt.Key_Down: 0xFF54, Qt.Key_PageUp: 0xFF55, Qt.Key_PageDown: 0xFF56, Qt.Key_End: 0xFF57,
        Qt.Key_Insert: 0xFF63, Qt.Key_Menu: 0xFF67, Qt.Key_Print: 0xFF61, Qt.Key_Pause: 0xFF13, Qt.Key_CapsLock: 0xFFE5, Qt.Key_NumLock: 0xFF7F,
        Qt.Key_Shift: 0xFFE1, Qt.Key_Control: 0xFFE3, Qt.Key_Alt: 0xFFE9, Qt.Key_AltGr: 0xFE03, Qt.Key_Meta: 0xFFEB, Qt.Key_Super_L: 0xFFEB, Qt.Key_Super_R: 0xFFEC}
SYMS.update({Qt.Key(Qt.Key_F1.value + i): 0xFFBE + i for i in range(12)})


def keysym(key, text):
    """The X11 keysym of a key press, 0 if it has none. With Ctrl the text is a control code: then the key's own letter counts."""
    if key in SYMS:
        return SYMS[key]
    c = ord(text) if len(text) == 1 and text.isprintable() else 0
    if not c and 32 <= key < 0x110000:
        c = ord(chr(key).lower())
    return c if c < 256 else 0x1000000 | c


class View(QQuickItem):
    """Shows the desktop as large as fits (an Image in Desktop.qml draws the picture, see term.View)
    and sends it mouse and keys."""
    changed = Signal()
    BUTTON = {Qt.LeftButton: 1, Qt.MiddleButton: 2, Qt.RightButton: 4}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.d, self.held, self.mask, self.at, self.wheel, self.cur = None, {}, 0, (0, 0), [0, 0], None
        self.setAcceptedMouseButtons(Qt.LeftButton | Qt.MiddleButton | Qt.RightButton)
        self.setAcceptHoverEvents(True)
        term.View.last += 1
        self.k, self.n = term.View.last, 0
        self.destroyed.connect(lambda *a, key=self.k: term.PICTURES.pop(key, None))
        self.fit = QTimer(self, singleShot=True, interval=400)         # once when the window was dragged
        self.fit.timeout.connect(self.refit)
        self.activeFocusChanged.connect(lambda *a: self.hasActiveFocus() or self.let_go())

    def setDesktop(self, d):
        self.d = d
        if d:
            d.fresh.connect(self.draw)
            d.changed.connect(self.told)
        self.changed.emit()

    def told(self):
        if self.d.state_ != "on":
            self.held, self.mask, self.cur = {}, 0, None
        elif not self.n or self.size_ != self.d.shown.size():
            self.fit.start()

    size_ = QSize()

    def draw(self):
        img = self.d.shown
        if img.isNull():
            return
        engine = qmlEngine(self)
        if not engine.imageProvider("term"):
            engine.addImageProvider("term", term.Pictures())
        term.PICTURES[self.k] = img
        self.n += 1
        if img.size() != self.size_:
            first, self.size_ = self.size_.isEmpty(), img.size()
            if first:
                self.fit.start()
        c = self.d.rfb and self.d.rfb.cursor
        if c and c is not self.cur:
            self.cur = c
            self.setCursor(QCursor(QPixmap.fromImage(c[0]), c[1], c[2]))
        self.changed.emit()

    def box(self):
        """Where the picture stands in the view: never enlarged beyond its own pixels times two."""
        w, h = max(1, self.size_.width()), max(1, self.size_.height())
        s = min(self.width() / w, self.height() / h, 2)
        return QRectF((self.width() - w * s) / 2, (self.height() - h * s) / 2, w * s, h * s)

    desktop = Property(QObject, lambda v: v.d, setDesktop, notify=changed)
    picture = Property(str, lambda v: f"image://term/{v.k}/{v.n}" if v.n else "", notify=changed)
    area = Property(QRectF, lambda v: v.box(), notify=changed)

    def geometryChange(self, new, old):
        super().geometryChange(new, old)
        if new.size() != old.size():
            self.fit.start()
            self.changed.emit()

    def refit(self):
        """A Pi without a monitor gets a screen as large as the view."""
        win = self.window()
        if self.d and win and self.width() > 100:
            q = win.effectiveDevicePixelRatio()
            s = self.d.wants = QSize(round(self.width() * q) // 8 * 8, round(self.height() * q) // 2 * 2).expandedTo(LEAST).boundedTo(MOST)
            if self.d.rfb and self.isVisible():
                self.d.rfb.want(s.width(), s.height())

    # ---- mouse and keys
    def live(self):
        return self.d.rfb if self.d and not self.d.look_ else None

    def move(self, p):
        b, r = self.box(), self.live()
        self.at = round((p.x() - b.x()) * self.size_.width() / b.width()), round((p.y() - b.y()) * self.size_.height() / b.height())
        if r:
            r.pointer(self.mask, *self.at)

    def mousePressEvent(self, e):
        self.forceActiveFocus(Qt.MouseFocusReason)
        self.mask |= self.BUTTON.get(e.button(), 0)
        self.move(e.position())

    def mouseReleaseEvent(self, e):
        self.mask &= ~self.BUTTON.get(e.button(), 0)
        self.move(e.position())

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)

    def mouseMoveEvent(self, e):
        self.move(e.position())

    def hoverMoveEvent(self, e):
        self.move(e.position())

    def wheelEvent(self, e):
        e.accept()
        r = self.live()
        for i, (d, up, down) in enumerate(((e.angleDelta().y(), 8, 16), (e.angleDelta().x(), 32, 64))):
            self.wheel[i] += d
            while r and abs(self.wheel[i]) >= 120:
                b = up if self.wheel[i] > 0 else down
                self.wheel[i] -= 120 if self.wheel[i] > 0 else -120
                r.pointer(self.mask | b, *self.at)
                r.pointer(self.mask, *self.at)

    def keyPressEvent(self, e):
        e.accept()
        r, s = self.live(), keysym(e.key(), e.text())
        if r and s and not e.isAutoRepeat():            # a key held down repeats on the Pi
            self.held[e.nativeScanCode() or e.key()] = s
            r.key(s, True)

    def keyReleaseEvent(self, e):
        e.accept()
        if not e.isAutoRepeat():
            s, r = self.held.pop(e.nativeScanCode() or e.key(), 0), self.live()
            if r and s:
                r.key(s, False)

    def let_go(self):
        """Nothing stays pressed on the Pi when the keys go elsewhere."""
        r = self.d and self.d.rfb
        for s in self.held.values():
            if r:
                r.key(s, False)
        self.held = {}
