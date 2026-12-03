"""SSH terminals to the Pis inside the window.

Session is one login: ssh on a pty of this laptop, and the screen its output draws (pyte, an
xterm-256color). View is the item in the window that draws a session's screen and sends what is
typed. Terminals is the list of open ones (gcs.terms in QML).

A terminal logs in as the rest of the Fleet page does (the fleet key or the agent's, the checked
host key, the chosen network interface), but over a connection of its own: closing it ends its
shell and nothing else, and a deploy that runs goes on. ssh may ask for a password here, in the
terminal. What is typed or shown is kept in this process only: no log, no file.
"""
import codecs
import collections
import fcntl
import os
import re
import struct
import subprocess
import termios
import time

import pyte
from pyte.screens import Margins, StaticDefaultDict
from PySide6.QtCore import Property, QObject, QPointF, QRectF, QSize, QSocketNotifier, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QClipboard, QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter, QPen
from PySide6.QtQml import qmlEngine
from PySide6.QtQuick import QQuickImageProvider, QQuickItem

from . import fleet

KEEP = 5000                         # lines kept above the screen
ALT = {47, 1047, 1049}              # private modes: the second screen of full-screen programs
APP_KEYS, MOUSE, DRAG, SGR_MOUSE, PASTE = 1, {1000, 1002, 1003}, {1002, 1003}, 1006, 2004

# One whole escape sequence, or the beginning of one at the end of what has arrived so far.
SEQ = re.compile(r"\x1b(?:\[(?P<pre>[<=>?]?)(?P<args>[0-9:;]*)(?P<mid>[ -/]*)(?P<end>[@-~])"
                 r"|(?P<string>[PX^_])(?:(?!\x1b\\|\x07).)*(?:\x1b\\|\x07))"
                 r"|(?P<tail>\x1b(?:\[[0-?]*[ -/]*|[PX^_\]](?:(?!\x1b\\|\x07).)*|[ -/]*)?\Z)", re.S)


def colons(arg):
    """One SGR parameter in the newer form with colons, as the older one pyte reads."""
    p = arg.split(":")
    if p[0] in ("38", "48") and len(p) > 2:
        return ";".join([p[0], p[1]] + [x or "0" for x in (p[-3:] if p[1] == "2" else p[2:3])])
    return "" if p[0] == "58" else ("24" if p[1:2] == ["0"] else "4") if p[0] == "4" and len(p) > 1 else p[0]


class Stream(pyte.Stream):
    """pyte's parser, without what it would misread: it draws the text of control strings, and takes
    xterm's private settings (CSI > 4 ; 2 m) for colours."""
    csi = dict(pyte.Stream.csi, S="scroll_up", T="scroll_down", b="repeat", Z="back_tab", s="save_cursor", u="restore_cursor")

    def __init__(self, screen):
        super().__init__(screen)
        self.tail = ""
        self.use_utf8 = False           # to pyte this means: take the switch to line-drawing characters (ESC ( 0); text is decoded before

    def clean(self, m):
        if m["tail"]:
            self.tail = m["tail"] if len(m["tail"]) < 1 << 16 else ""
            return ""
        if m["string"] or m["mid"] or m["pre"] in ("<", "=", ">") or (m["pre"] == "?" and m["end"] not in "hlJK"):
            return ""
        if ":" in m["args"]:
            args = ";".join(filter(None, map(colons, m["args"].split(";"))))
            return f"\x1b[{args}m" if args and m["end"] == "m" else ""
        return m[0]

    def feed(self, text):
        text, self.tail = self.tail + text, ""
        super().feed(SEQ.sub(self.clean, text))

    def _send_to_parser(self, data):
        try:
            return self._parser.send(data)
        except Exception:               # a sequence with more numbers than pyte takes: skip it, not what follows
            self._initialize_parser()
            return self._taking_plain_text


class Screen(pyte.Screen):
    """pyte's screen with the second screen of full-screen programs, lines kept above the first one,
    and a resize that keeps what the cursor stands under. Lines are numbered from the first one ever
    shown: scrolled is the number of the top line of the screen."""

    def __init__(self, columns, lines, reply=lambda text: None, keep=KEEP):
        self.reply, self.history, self.scrolled, self.main, self.last = reply, collections.deque(maxlen=keep), 0, None, " "
        super().__init__(columns, lines)

    def on(self, mode):
        """Whether a private mode (CSI ? mode h) is set."""
        return mode << 5 in self.mode

    def empty(self):
        return collections.defaultdict(lambda: StaticDefaultDict(self.default_char))

    def line(self, n):
        """The line of that number as {column: Char}, None if it is gone or not there yet."""
        if n >= self.scrolled:
            return self.buffer[n - self.scrolled] if n < self.scrolled + self.lines else None
        n -= self.scrolled - len(self.history)
        return self.history[n] if n >= 0 else None

    def reset(self):
        self.main = None
        super().reset()

    def write_process_input(self, data):
        self.reply(data)

    def draw(self, data):
        self.last = data[-1:] or self.last
        super().draw(data)

    def repeat(self, count=None):
        self.draw(self.last * min(count or 1, self.columns * self.lines))

    def back_tab(self, count=None):
        for _ in range(min(count or 1, self.columns)):
            self.cursor.x = max([t for t in self.tabstops if t < self.cursor.x], default=0)

    def save_cursor(self, *_):
        super().save_cursor()

    def restore_cursor(self, *_):
        super().restore_cursor()

    def index(self):
        top, bottom = self.margins or Margins(0, self.lines - 1)
        if self.cursor.y == bottom and top == 0 and not self.main:
            self.history.append(self.buffer[0])
            self.scrolled += 1
        super().index()

    def scroll_up(self, count=None):
        y, self.cursor.y = self.cursor.y, (self.margins or Margins(0, self.lines - 1)).bottom
        for _ in range(min(count or 1, self.lines)):
            self.index()
        self.cursor.y = y

    def scroll_down(self, count=None):
        y, self.cursor.y = self.cursor.y, (self.margins or Margins(0, 0)).top
        for _ in range(min(count or 1, self.lines)):
            self.reverse_index()
        self.cursor.y = y

    # 3 (132 columns) would resize the screen under the window: xterm ignores it too
    def set_mode(self, *modes, **kw):
        if kw.get("private"):
            modes = [m for m in modes if m != 3]
            if ALT & set(modes):
                self.second(True)
        if modes:
            super().set_mode(*modes, **kw)

    def reset_mode(self, *modes, **kw):
        if kw.get("private"):
            modes = [m for m in modes if m != 3]
            if ALT & set(modes):
                self.second(False)
        if modes:
            super().reset_mode(*modes, **kw)

    def second(self, on):
        c = self.cursor
        if on and not self.main:
            self.main = (self.buffer, c.x, c.y, c.attrs, self.lines, self.columns)
            self.buffer, self.margins = self.empty(), None
        elif not on and self.main:
            size = self.lines, self.columns
            (self.buffer, c.x, c.y, c.attrs, self.lines, self.columns), self.main, self.margins = self.main, None, None
            self.resize(*size)

    def resize(self, lines=None, columns=None):
        lines, columns, b = lines or self.lines, columns or self.columns, self.buffer
        up = self.cursor.y - lines + 1                      # lines that leave the screen at its top
        if up <= 0 and not self.main:
            up = -min(max(0, lines - self.lines), len(self.history))        # or come back to it
        if up:
            new = self.empty()
            if not self.main:
                for y in range(up):
                    self.history.append(b[y])
                for y in range(-up - 1, -1, -1):
                    new[y] = self.history.pop()
                self.scrolled += up
            for y, l in b.items():
                if y >= up:
                    new[y - up] = l
            self.buffer = b = new
            self.cursor.y -= up
        for y in [y for y in b if y >= lines]:
            del b[y]
        if columns != self.columns:
            self.tabstops = set(range(8, columns, 8))
        self.lines, self.columns, self.margins = lines, columns, None
        self.cursor.x, self.cursor.y = min(self.cursor.x, columns - 1), max(0, min(self.cursor.y, lines - 1))
        self.dirty.update(range(lines))

    def text(self, a, b):
        """The text between two places (line number, column), b not included. Lines joined where
        the program wrote a full one and went on, as it meant them."""
        out = []
        for n in range(a[0], b[0] + 1):
            l = self.line(n)
            if l is None:
                continue
            x0, x1 = a[1] if n == a[0] else 0, b[1] if n == b[0] else self.columns
            s = "".join(l[x].data for x in range(x0, min(x1, self.columns)))
            full = x1 >= self.columns and l[self.columns - 1].data not in (" ", "")
            out.append(s if full and n < b[0] else s.rstrip() + ("\n" if n < b[0] else ""))
        return "".join(out)


# ---- keys, as xterm sends them
K = Qt
ARROWS = {K.Key_Up: "A", K.Key_Down: "B", K.Key_Right: "C", K.Key_Left: "D", K.Key_Home: "H", K.Key_End: "F"}
TILDE = {K.Key_Insert: 2, K.Key_Delete: 3, K.Key_PageUp: 5, K.Key_PageDown: 6, K.Key_F5: 15, K.Key_F6: 17, K.Key_F7: 18, K.Key_F8: 19,
         K.Key_F9: 20, K.Key_F10: 21, K.Key_F11: 23, K.Key_F12: 24}
F1 = {K.Key_F1: "P", K.Key_F2: "Q", K.Key_F3: "R", K.Key_F4: "S"}
PLAIN = {K.Key_Return: "\r", K.Key_Enter: "\r", K.Key_Escape: "\x1b", K.Key_Tab: "\t", K.Key_Backspace: "\x7f", K.Key_Backtab: "\x1b[Z"}


def key_text(key, mods, text, app=False):
    """What a key press sends ("" for none)."""
    shift, alt, ctrl = bool(mods & K.ShiftModifier), bool(mods & K.AltModifier), bool(mods & K.ControlModifier)
    m = 1 + shift + 2 * alt + 4 * ctrl
    if key in ARROWS:
        return f"\x1b[1;{m}{ARROWS[key]}" if m > 1 else ("\x1bO" if app else "\x1b[") + ARROWS[key]
    if key in F1:
        return f"\x1b[1;{m}{F1[key]}" if m > 1 else "\x1bO" + F1[key]
    if key in TILDE:
        return f"\x1b[{TILDE[key]};{m}~" if m > 1 else f"\x1b[{TILDE[key]}~"
    esc = "\x1b" if alt else ""
    if key == K.Key_Tab and shift:
        return "\x1b[Z"
    if key == K.Key_Backspace and ctrl:
        return esc + "\x08"
    if key in PLAIN:
        return esc + PLAIN[key]
    if ctrl:
        k = int(key)
        if int(K.Key_A) <= k <= int(K.Key_Z):
            return esc + chr(k - 64)
        c = {K.Key_Space: "\0", K.Key_At: "\0", K.Key_2: "\0", K.Key_BracketLeft: "\x1b", K.Key_Backslash: "\x1c", K.Key_BracketRight: "\x1d",
             K.Key_AsciiCircum: "\x1e", K.Key_6: "\x1e", K.Key_Underscore: "\x1f", K.Key_Minus: "\x1f", K.Key_Slash: "\x1f"}.get(key)
        return esc + c if c else ""
    return esc + text if text else ""


def login(h):
    """ssh for a terminal: the same keys, host key and interface as the rest, a connection of its own."""
    o = ["ssh", "-tt", "-o", "BatchMode=no", "-o", "ControlPath=none", "-o", "EscapeChar=none", "-o", "LogLevel=INFO",
         "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3"] + fleet.host_opts(h)
    if os.path.exists(fleet.KEY):
        o += ["-i", fleet.KEY]
    return o + [f"{h['user']}@{h['host']}"]


class Session(QObject):
    changed = Signal()          # running or title
    output = Signal()           # the screen

    def __init__(self, h, command=None, parent=None):
        super().__init__(parent)
        self.h, self.command = h, command or (lambda: login(h))
        self.screen = Screen(80, 24, self.reply)
        self.stream, self.decode = Stream(self.screen), None
        self.p, self.fd, self.out, self.began = None, -1, b"", 0.0
        self.start()

    def start(self):
        """Log in, also again after the connection ended: the text above stays."""
        self.decode = codecs.getincrementaldecoder("utf-8")("replace")
        self.fd, slave = os.openpty()
        os.set_blocking(self.fd, False)
        self.size()
        env = {k: v for k, v in os.environ.items() if k != "LANG" and not k.startswith("LC_")}
        try:
            # setsid -c: the pty becomes the program's controlling terminal, where ssh asks for a password
            self.p = subprocess.Popen(["setsid", "-c"] + self.command(), stdin=slave, stdout=slave, stderr=slave, env=dict(env, TERM="xterm-256color"), close_fds=True)
        except OSError as e:
            self.p = None
            self.show(f"Could not start ssh: {e.strerror}\r\n")
        os.close(slave)
        self.began = time.monotonic()
        self.rd = QSocketNotifier(self.fd, QSocketNotifier.Read, self)
        self.rd.activated.connect(self.read)
        self.wr = QSocketNotifier(self.fd, QSocketNotifier.Write, self)
        self.wr.setEnabled(False)
        self.wr.activated.connect(self.flush)
        self.changed.emit()

    def show(self, text):
        self.stream.feed(text)
        self.output.emit()

    def read(self):
        try:
            data = os.read(self.fd, 16384)      # a little at a time: the window stays alive in a flood of text
        except BlockingIOError:
            return
        except OSError:                         # EIO: the program ended
            data = b""
        if data:
            self.show(self.decode.decode(data))
        else:
            self.ended()

    def ended(self):
        self.hang_up()
        for m in (1049, *MOUSE, SGR_MOUSE, PASTE, APP_KEYS):
            self.screen.reset_mode(m, private=True)
        self.screen.set_mode(25, private=True)
        self.show(("\r\n" if self.screen.cursor.x else "") + f"\x1b[0m\x1b[33m[{self.h['title']}: the connection ended. Enter connects again.]\x1b[0m\r\n")
        self.changed.emit()

    def hang_up(self):
        """End ssh, if it still runs, and with it the shell on the Pi."""
        if self.fd < 0:
            return
        for n in (self.rd, self.wr):
            n.setEnabled(False)
            n.deleteLater()
        os.close(self.fd)
        self.fd, self.out = -1, b""
        if self.p:
            self.p.terminate()
            try:
                self.p.wait(1)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait()
            self.p = None

    def reply(self, text):
        self.write(text.encode())

    def write(self, data):
        if self.fd >= 0:
            self.out += data
            self.flush()

    def flush(self):
        try:
            self.out = self.out[os.write(self.fd, self.out):]
        except BlockingIOError:
            pass
        except OSError:
            self.out = b""
        self.wr.setEnabled(bool(self.out))

    def type(self, text):
        """Keys pressed in the window."""
        if self.fd >= 0:
            self.write(text.encode())
        elif text == "\r":
            self.start()

    def paste(self, text):
        text = text.replace("\r\n", "\n").replace("\n", "\r").replace("\x1b", "")
        self.write((f"\x1b[200~{text}\x1b[201~" if self.screen.on(PASTE) else text).encode())

    def size(self, columns=0, lines=0):
        if columns and (columns, lines) != (self.screen.columns, self.screen.lines):
            self.screen.resize(lines, columns)
        if self.fd >= 0:                        # the kernel tells ssh, ssh tells the Pi
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", self.screen.lines, self.screen.columns, 0, 0))

    name = Property(str, lambda s: s.h["name"], constant=True)
    title = Property(str, lambda s: s.h["title"], constant=True)
    color = Property(str, lambda s: s.h.get("color", "#666666"), constant=True)
    running = Property(bool, lambda s: s.fd >= 0, notify=changed)


class Terminals(QObject):
    """The open terminals, in the order they were opened."""
    changed = Signal()

    def __init__(self, parent=None, size=13):
        super().__init__(parent)
        self.rows, self._size, self.save = [], size, lambda n: None

    def open(self, h, command=None):
        s = Session(h, command, self)
        self.rows.append(s)
        self.changed.emit()
        return s

    @Slot(int)
    def close(self, i):
        if 0 <= i < len(self.rows):
            s = self.rows.pop(i)
            s.hang_up()
            self.changed.emit()
            s.deleteLater()

    def closeAll(self):
        while self.rows:
            self.close(0)

    @Slot(int)
    def zoom(self, d):
        """Larger (1) or smaller (-1) text, 0: as it was."""
        self._size = max(8, min(28, self._size + d)) if d else 13
        self.save(self._size)
        self.changed.emit()

    list = Property("QVariantList", lambda s: s.rows, notify=changed)
    size = Property(int, lambda s: s._size, notify=changed)


INK, PAPER, MARK, MARK_INK = "#e6e6e6", "#181818", "#8cb3be", "#101010"
NAMES = dict(zip(("black", "red", "green", "brown", "blue", "magenta", "cyan", "white"),
                 ("#2e3436", "#e05252", "#4fb65f", "#d0a020", "#5a8fd8", "#b07bc4", "#3fb0b5", "#d3d7cf")))
NAMES.update(zip(("brightblack", "brightred", "brightgreen", "brightbrown", "brightblue", "brightmagenta", "brightcyan", "brightwhite"),
                 ("#7a7f7c", "#f5716c", "#7be27b", "#f4d95a", "#8ab4ee", "#d3a1e0", "#6fe0e0", "#ffffff")))
NAMES["bfightmagenta"] = NAMES["brightmagenta"]         # so spelled in pyte 0.8
CACHE = {}


def colour(name, default):
    if name not in CACHE:
        CACHE[name] = QColor(NAMES.get(name) or ("#" + name if re.fullmatch(r"[0-9a-f]{6}", name) else default))
    return CACHE[name] if name != "default" else QColor(default)


PICTURES = {}                       # View.key -> QImage: what each view shows


class Pictures(QQuickImageProvider):
    """image://term/<key>/<n>: the picture a view drew last."""

    def __init__(self):
        super().__init__(QQuickImageProvider.Image)

    def requestImage(self, name, size, wanted):
        return PICTURES.get(int(name.split("/")[0])) or QImage()


class View(QQuickItem):
    """Draws a session and sends it keys, wheel and, to programs that ask, the mouse.

    The drawing is a picture that an Image in Terminal.qml shows, made in the window's own thread. A
    QQuickPaintedItem would run this Python in Qt's render thread, and the window freezes for good
    when Python waits for that thread while that thread waits for Python."""
    sessionChanged, sizeChanged_, scrolled_, drawn = Signal(), Signal(), Signal(), Signal()
    last = 0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.s, self.px, self.back, self.sel, self.drag, self.clicks, self.wheel = None, 13, 0, None, None, (0.0, None, 0), 0
        self.setFlag(QQuickItem.ItemAcceptsInputMethod, True)
        self.setAcceptedMouseButtons(Qt.LeftButton | Qt.MiddleButton | Qt.RightButton)
        View.last += 1
        self.key, self.n, self._area = View.last, 0, QSize(1, 1)
        self.destroyed.connect(lambda *a, key=self.key: PICTURES.pop(key, None))
        self.late = QTimer(self, singleShot=True, interval=30)         # at most about 30 pictures a second
        self.late.timeout.connect(self.draw)
        self.soon = QTimer(self, singleShot=True, interval=0)          # once for all that one event changed
        self.soon.timeout.connect(self.draw)
        self.fit = QTimer(self, singleShot=True, interval=60)          # once when the window was dragged
        self.fit.timeout.connect(self.refit)
        self.activeFocusChanged.connect(self.soon.start)
        self.visibleChanged.connect(self.fit.start)
        self.fonts()

    def fonts(self):
        f = QFont("DejaVu Sans Mono")
        f.setStyleHint(QFont.Monospace)
        f.setPixelSize(self.px)
        fm = QFontMetricsF(f)
        self.cw, self.ch, self.up = max(1, round(fm.horizontalAdvance("M"))), max(1, round(fm.height())), round(fm.ascent())
        f.setLetterSpacing(QFont.AbsoluteSpacing, self.cw - fm.horizontalAdvance("M"))      # every cell a whole number of pixels
        self.face = {}
        for bold in (False, True):
            for it in (False, True):
                g = QFont(f)
                g.setBold(bold)
                g.setItalic(it)
                self.face[bold, it] = g

    # ---- what QML sets
    def setSession(self, s):
        if s is self.s:
            return
        if self.s:
            try:
                self.s.output.disconnect(self.fresh)
            except (RuntimeError, TypeError):
                pass
        self.s, self.back, self.sel = s, 0, None
        if s:
            s.output.connect(self.fresh)
            self.fit.start()
        self.sessionChanged.emit()
        self.soon.start()

    def setPx(self, n):
        if n != self.px:
            self.px = n
            self.fonts()
            self.fit.start()
            self.sizeChanged_.emit()

    session = Property(QObject, lambda v: v.s, setSession, notify=sessionChanged)
    fontSize = Property(int, lambda v: v.px, setPx, notify=sizeChanged_)
    above = Property(int, lambda v: v.back, notify=scrolled_)          # lines scrolled back
    lines = Property(int, lambda v: len(v.s.screen.history) if v.s else 0, notify=scrolled_)
    picture = Property(str, lambda v: f"image://term/{v.key}/{v.n}" if v.n else "", notify=drawn)
    area = Property(QSize, lambda v: v._area, notify=drawn)            # its size in the window

    def geometryChange(self, new, old):
        super().geometryChange(new, old)
        if new.size() != old.size():
            self.fit.start()

    def refit(self):
        if self.s and self.isVisible() and self.width() > 10 * self.cw and self.height() > 2 * self.ch:
            self.s.size(int((self.width() - 8) // self.cw), int((self.height() - 4) // self.ch))
            self.soon.start()

    def fresh(self):
        """New output. Someone who scrolled back stays at the same text."""
        sc = self.s.screen
        if self.back:
            self.back = min(len(sc.history), self.back + max(0, sc.scrolled - self.seen)) if not sc.main else 0
        self.seen = sc.scrolled
        if not self.late.isActive():
            self.late.start()
        self.scrolled_.emit()

    seen = 0

    # ---- drawing
    def draw(self):
        w, h, win = int(self.width()), int(self.height()), self.window()
        if not win or not self.isVisible() or w < 1 or h < 1:
            return                              # it is drawn when it comes back into view
        engine = qmlEngine(self)
        if not engine.imageProvider("term"):
            engine.addImageProvider("term", Pictures())
        r = win.effectiveDevicePixelRatio()
        img = QImage(round(w * r), round(h * r), QImage.Format_RGB32)
        img.setDevicePixelRatio(r)
        img.fill(QColor(PAPER))
        p = QPainter(img)
        self.paint(p)
        p.end()
        img.setDevicePixelRatio(1)
        PICTURES[self.key] = img
        self.n, self._area = self.n + 1, QSize(w, h)
        self.drawn.emit()

    def paint(self, p):
        if not self.s:
            return
        sc = self.s.screen
        top = sc.scrolled - self.back
        a, b = sorted(self.sel) if self.sel else ((0, 0), (0, 0))
        for y in range(sc.lines):
            n = top + y
            l = sc.line(n)
            if l is None:
                continue
            m0, m1 = (a[1] if n == a[0] else 0, b[1] if n == b[0] else sc.columns) if a[0] <= n <= b[0] and a != b else (0, 0)
            self.row(p, l, y, sc.columns, m0, m1)
        c = sc.cursor
        if c.hidden or not self.s.running or c.y + self.back >= sc.lines:
            return
        x, y = min(c.x, sc.columns - 1), c.y + self.back
        box = QRectF(4 + x * self.cw, 2 + y * self.ch, self.cw, self.ch)
        if self.hasActiveFocus():
            p.fillRect(box, QColor(INK))
            ch = sc.buffer[c.y][x]
            if ch.data.strip():
                p.setFont(self.face[ch.bold, ch.italics])
                p.setPen(QColor(PAPER))
                p.drawText(QPointF(box.x(), box.y() + self.up), ch.data)
        else:
            p.setPen(QPen(QColor(INK), 1))
            p.drawRect(box.adjusted(.5, .5, -.5, -.5))

    def row(self, p, l, y, columns, m0, m1):
        """One line, in pieces that look the same. Anything but plain ASCII stands in its own cell:
        a glyph from another font has another width."""
        x, oy = 0, 2 + y * self.ch
        while x < columns:
            ch, marked = l[x], m0 <= x < m1
            x0, text = x, ch.data
            x += 1
            if ch.data.isascii() and ch.data:
                while x < columns and (l[x][1:] == ch[1:]) and l[x].data.isascii() and l[x].data and (m0 <= x < m1) == marked:
                    text += l[x].data
                    x += 1
            fg, bg = (ch.bg, ch.fg) if ch.reverse else (ch.fg, ch.bg)
            ink, paper = (colour(fg, PAPER if ch.reverse else INK), colour(bg, INK if ch.reverse else PAPER)) if not marked else (QColor(MARK_INK), QColor(MARK))
            ox = 4 + x0 * self.cw
            if marked or bg != "default" or ch.reverse:
                p.fillRect(QRectF(ox, oy, (x - x0) * self.cw, self.ch), paper)
            if text.strip():
                p.setFont(self.face[ch.bold, ch.italics])
                p.setPen(ink)
                p.drawText(QPointF(ox, oy + self.up), text.rstrip())
            if ch.underscore or ch.strikethrough:
                yy = oy + (self.up + 1.5 if ch.underscore else self.ch / 2)
                p.setPen(QPen(ink, 1))
                p.drawLine(QPointF(ox, yy), QPointF(ox + (x - x0) * self.cw, yy))

    # ---- keyboard
    def keyPressEvent(self, e):
        if not self.s:
            return e.ignore()
        k, m = e.key(), e.modifiers()
        both = Qt.ControlModifier | Qt.ShiftModifier
        if m & both == both and k in (Qt.Key_C, Qt.Key_V):
            self.copy() if k == Qt.Key_C else self.paste()
        elif m & both == Qt.ShiftModifier and k == Qt.Key_Insert:
            self.paste()
        elif m & both == Qt.ShiftModifier and k in (Qt.Key_PageUp, Qt.Key_PageDown) and not self.s.screen.main:
            self.scroll((self.s.screen.lines - 1) * (1 if k == Qt.Key_PageUp else -1))
        elif m & Qt.ControlModifier and k in (Qt.Key_Plus, Qt.Key_Equal, Qt.Key_Minus, Qt.Key_0):
            self.zoom.emit(0 if k == Qt.Key_0 else -1 if k == Qt.Key_Minus else 1)
        else:
            t = key_text(k, m & ~Qt.KeypadModifier, e.text(), self.s.screen.on(APP_KEYS))
            if not t:
                return e.ignore()
            self.send(t)
        e.accept()

    zoom = Signal(int)

    def inputMethodEvent(self, e):          # accents and other composed letters
        if e.commitString():
            self.send(e.commitString())
        e.accept()

    def inputMethodQuery(self, q):
        return True if q == Qt.ImEnabled else super().inputMethodQuery(q)

    def send(self, text):
        self.back, self.sel = 0, None
        self.s.type(text)
        self.scrolled_.emit()
        self.soon.start()

    # ---- scrolling, selecting, the mouse
    @Slot(int)
    def scroll(self, n):
        self.back = max(0, min(len(self.s.screen.history), self.back + n)) if self.s else 0
        self.scrolled_.emit()
        self.soon.start()

    def cell(self, e, half=False):
        sc = self.s.screen
        x = (e.position().x() - 4) / self.cw + (.5 if half else 0)
        y = max(0, min(sc.lines - 1, int((e.position().y() - 2) // self.ch)))
        return max(0, min(sc.columns if half else sc.columns - 1, int(x))), y

    def report(self, e, button, up=False):
        """Tell a program that asked for the mouse (htop, vim); Shift keeps it for selecting."""
        sc = self.s.screen
        if self.back or not any(sc.on(m) for m in MOUSE) or not sc.on(SGR_MOUSE) or e.modifiers() & Qt.ShiftModifier:
            return False
        x, y = self.cell(e)
        self.s.write(f"\x1b[<{button};{x + 1};{y + 1}{'m' if up else 'M'}".encode())
        return True

    BUTTON = {Qt.LeftButton: 0, Qt.MiddleButton: 1, Qt.RightButton: 2}

    def mousePressEvent(self, e):
        self.forceActiveFocus(Qt.MouseFocusReason)
        e.accept()
        if not self.s or self.report(e, self.BUTTON.get(e.button(), 0)):
            self.drag = None
            return
        if e.button() == Qt.MiddleButton:
            return self.paste(QClipboard.Selection)
        if e.button() != Qt.LeftButton:
            return
        (x, y), sc = self.cell(e, True), self.s.screen
        at, t = (sc.scrolled - self.back + y, x), time.monotonic()
        n = self.clicks[2] % 3 + 1 if t - self.clicks[0] < .4 and self.clicks[1] == (at[0], self.cell(e)[0]) else 1
        self.clicks, self.drag = (t, (at[0], self.cell(e)[0]), n), at
        self.sel = None if n == 1 else self.word(at[0], self.cell(e)[0]) if n == 2 else ((at[0], 0), (at[0], sc.columns))
        self.marked()

    def word(self, n, x):
        l, col = self.s.screen.line(n), self.s.screen.columns
        good = lambda i: l[i].data.strip() and l[i].data not in "\"'`()[]{}<>|;,"
        if l is None or not good(x):
            return None
        a = b = x
        while a > 0 and good(a - 1):
            a -= 1
        while b < col and good(b):
            b += 1
        return (n, a), (n, b)

    def mouseMoveEvent(self, e):
        if self.drag is None:
            if self.s and any(self.s.screen.on(m) for m in DRAG):
                self.report(e, 32 + next((v for k, v in self.BUTTON.items() if e.buttons() & k), 0))
            return
        if self.clicks[2] > 1:
            return
        if e.position().y() < 0 or e.position().y() > self.height():       # beyond the edge: the text moves along
            self.scroll(1 if e.position().y() < 0 else -1)
        x, y = self.cell(e, True)
        self.sel = (self.drag, (self.s.screen.scrolled - self.back + y, x))
        self.marked()

    def mouseReleaseEvent(self, e):
        if self.drag is None:
            if self.s:
                self.report(e, self.BUTTON.get(e.button(), 0), True)
        elif self.selected():
            QGuiApplication.clipboard().setText(self.selected(), QClipboard.Selection)
        self.drag = None

    def wheelEvent(self, e):
        self.wheel += e.angleDelta().y()
        n, self.wheel = int(self.wheel / 40), self.wheel - int(self.wheel / 40) * 40       # three lines a notch
        e.accept()
        if not self.s or not n:
            return
        if self.report(e, 64 if n > 0 else 65):
            return
        if self.s.screen.main:              # a full-screen program without the mouse: arrow keys, as other terminals do
            self.s.write((key_text(Qt.Key_Up if n > 0 else Qt.Key_Down, Qt.NoModifier, "", self.s.screen.on(APP_KEYS)) * abs(n)).encode())
        else:
            self.scroll(n)

    selectionChanged = Signal()

    def marked(self):
        self.selectionChanged.emit()
        self.soon.start()

    @Slot(result=str)
    def selected(self):
        a, b = sorted(self.sel) if self.sel else (0, 0)
        return self.s.screen.text(a, b) if a != b else ""

    @Slot()
    def copy(self):
        if self.s and self.selected():
            QGuiApplication.clipboard().setText(self.selected())

    @Slot()
    def paste(self, where=QClipboard.Clipboard):
        text = QGuiApplication.clipboard().text(where)
        if self.s and text:
            self.back, self.sel = 0, None
            self.s.paste(text)
            self.soon.start()
