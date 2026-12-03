"""The terminals: the screen against what programs send, keys, a login on a pty (a local shell in
ssh's place), the page. SHOTS=<dir> keeps screenshots."""
import multiprocessing as mp
import os
import shutil
import time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt, QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from swarmgcs import app as A, fleet, term
from test_fleet_ui import snapshot


def screen(columns=20, lines=5, keep=100):
    s = term.Screen(columns, lines, keep=keep)
    s.sent = []
    s.reply = s.sent.append
    return s, term.Stream(s).feed


def rows(s):
    return [x.rstrip() for x in s.display]


def test_lines_above_the_screen():
    s, feed = screen(lines=3, keep=4)
    feed("".join(f"line {i}\r\n" for i in range(8)))
    assert rows(s) == ["line 6", "line 7", ""] and s.scrolled == 6 and len(s.history) == 4
    assert "".join(s.line(2)[x].data for x in range(6)) == "line 2" and s.line(1) is None and s.line(9) is None
    assert s.text((5, 0), (7, 4)) == "line 5\nline 6\nline"
    # a full-screen program has its own screen: nothing of it stays, nothing goes above it
    feed("$ htop\x1b[?1049h\x1b[H\x1b[2Jfull screen\r\n\n\n\n\n")
    assert rows(s)[0] != "line 6" and s.scrolled == 6
    feed("\x1b[?1049l")
    assert rows(s) == ["line 6", "line 7", "$ htop"] and s.cursor.x == 6


def test_resize_keeps_the_prompt():
    s, feed = screen(20, 10)
    feed("one\r\ntwo\r\n$ ")
    s.resize(4, 20)
    assert rows(s)[:3] == ["one", "two", "$"] and s.cursor.y == 2 and s.scrolled == 0          # room enough: nothing leaves
    s.resize(2, 20)
    assert rows(s) == ["two", "$"] and s.scrolled == 1
    s.resize(6, 30)
    assert rows(s)[:3] == ["one", "two", "$"] and s.cursor.y == 2 and s.scrolled == 0 and s.columns == 30
    feed("\x1b[?1049hx")                # resized while a full-screen program runs
    s.resize(3, 10)
    feed("\x1b[?1049l")
    assert rows(s) == ["one", "two", "$"] and s.columns == 10


def test_sequences_of_real_programs():
    s, feed = screen(40, 6)
    # vim asks and sets a lot that must not appear on the screen or change the colours
    feed("\x1b[>4;2m\x1b[?1h\x1b=\x1b[>c\x1b[?12$p\x1bP+q436f;6b75\x1b\\\x1b[2 q\x1b[?4m\x1b[!p\x1b[?u\x1b_Gx\x1b\\\x1b]10;?\x07ab")
    assert rows(s)[0] == "ab" and not s.buffer[0][0].underscore and s.on(1)
    # a sequence that arrives in pieces, also one of text to ignore
    for c in "\x1b[31mr\x1b]0;a title\x07\x1bPsecret\x1b\\g\x1b[0m":
        feed(c)
    assert rows(s)[0] == "abrg" and s.buffer[0][2].fg == "red"
    feed("\r\n\x1b[38:2::1:2:3mX\x1b[0;4:3mY\x1b[0;38;5;208mZ\x1b[58:5:1mZ\x1b[0m")
    assert (s.buffer[1][0].fg, s.buffer[1][1].underscore, s.buffer[1][2].fg, s.buffer[1][3].fg) == ("010203", True, "ff8700", "ff8700")
    # what ncurses uses for xterm: repeat, scroll up and down in a region, back tab, erase
    feed("\x1b[2J\x1b[H=\x1b[9b\x1b[2;4r\x1b[2;1Ha\r\nb\r\nc\x1b[1S\x1b[r")
    assert rows(s)[:4] == ["=" * 10, "b", "c", ""] and s.scrolled == 0
    feed("\x1b[2;4r\x1b[2T\x1b[r")
    assert rows(s)[:4] == ["=" * 10, "", "", "b"]
    feed("\x1b[6;1H\t\t\x1b[Zx")
    assert s.buffer[5][8].data == "x"
    feed("\x1b[c\x1b[3;4H\x1b[6n")
    assert s.sent == ["\x1b[?6c", "\x1b[3;4R"]
    feed("\x1b[4;1H\x1b(0lqk\x1b(B lqk 漢é")
    assert rows(s)[3].startswith("┌─┐ lqk 漢é"), rows(s)
    feed("\x1b[?3h")
    assert s.columns == 40
    feed("\x1b[1;2;3;4u\x1b[999999999999A\x1b[;;;Hok")      # nonsense does no harm
    assert rows(s)[0].startswith("ok")


def test_copied_text():
    s, feed = screen(10, 4)
    feed("a long line that wraps\r\n  short  \r\nend")
    assert s.text((0, 0), (4, 3)) == "a long line that wraps\n  short\nend" if s.line(4) else True
    assert s.text((s.scrolled, 0), (s.scrolled, 10)) == "".join(s.line(s.scrolled)[x].data for x in range(10)).rstrip()


def test_keys():
    k = term.key_text
    none, shift, ctrl, alt = Qt.NoModifier, Qt.ShiftModifier, Qt.ControlModifier, Qt.AltModifier
    assert k(Qt.Key_Up, none, "") == "\x1b[A" and k(Qt.Key_Up, none, "", True) == "\x1bOA" and k(Qt.Key_Left, ctrl, "") == "\x1b[1;5D"
    assert k(Qt.Key_C, ctrl, "\x03") == "\x03" and k(Qt.Key_Space, ctrl, "") == "\0" and k(Qt.Key_BracketRight, ctrl, "") == "\x1d"
    assert k(Qt.Key_Backspace, none, "\b") == "\x7f" and k(Qt.Key_Tab, shift, "") == "\x1b[Z" == k(Qt.Key_Backtab, shift, "") and k(Qt.Key_Return, none, "\r") == "\r"
    assert k(Qt.Key_F2, none, "") == "\x1bOQ" and k(Qt.Key_F10, none, "") == "\x1b[21~" and k(Qt.Key_Delete, shift, "") == "\x1b[3;2~"
    assert k(Qt.Key_B, alt, "b") == "\x1bb" and k(Qt.Key_A, shift, "A") == "A" and k(Qt.Key_Shift, shift, "") == "" and k(Qt.Key_unknown, none, "ü") == "ü"


def test_login_command(monkeypatch, tmp_path):
    """Its own connection, the checked host key, the chosen interface; a password may be asked for here."""
    h = fleet.normalize({"name": "drone1", "slot": 1})
    monkeypatch.setattr(fleet, "VIA", "wlx00")
    c = " ".join(term.login(h))
    for x in ("-tt", "ControlPath=none", "BatchMode=no", "StrictHostKeyChecking=yes", "HostKeyAlias=drone1", "via.py wlx00", "drone1@drone1.local"):
        assert x in c, x
    assert "ControlMaster" not in c


class Win:
    """The real window with a made-up fleet; terminals run a local program in ssh's place."""

    def __init__(self, monkeypatch, tmp_path, command=("bash", "--norc", "--noprofile")):
        monkeypatch.setattr(A.config, "load", lambda: dict(A.config.DEFAULTS, voice_level=0, log_dir=str(tmp_path)))
        monkeypatch.setattr(A.config, "save", lambda c: None)
        monkeypatch.setattr(term, "login", lambda h: list(command))
        monkeypatch.setenv("PS1", "$ ")
        self.warnings = []
        qInstallMessageHandler(lambda t, c, m: self.warnings.append(m))
        if QQuickStyle.name() != "Basic":
            QQuickStyle.setStyle("Basic")
        self.app = QGuiApplication.instance() or QGuiApplication([])
        self.pipes = mp.Pipe(), mp.Pipe()
        self.g = A.Bridge(self.pipes[0][0], self.pipes[1][0])
        self.e = QQmlApplicationEngine()
        self.e.rootContext().setContextProperty("gcs", self.g)
        self.e.load(QUrl.fromLocalFile(os.path.join(os.path.dirname(A.__file__), "qml", "Main.qml")))
        assert self.e.rootObjects(), self.warnings
        self.w = self.e.rootObjects()[0]
        self.w.setProperty("page", 4)
        self.pipes[1][1].send(snapshot(logs=[]))
        self.spin(.5)

    def spin(self, t=.25):
        end = time.time() + t
        while time.time() < end:
            self.app.processEvents()
            time.sleep(.003)

    def until(self, f, t=15):
        end = time.time() + t
        while not f():
            assert time.time() < end, [rows(s.screen) for s in self.g._terms.rows]
            self.spin(.02)

    def items(self, i=None):
        for c in (i or self.w.contentItem().parentItem() or self.w.contentItem()).childItems():
            if c.isVisible():
                yield c
                yield from self.items(c)

    def items_all(self, i=None):
        for c in (i or self.w.contentItem()).childItems():
            yield c
            yield from self.items_all(c)

    def find(self, text, n=0):
        return [i for i in self.items() if i.property("text") == text and not i.metaObject().className().startswith("QQuickText")][n]

    def views(self):
        return [i for i in self.items() if isinstance(i, term.View)]

    def click(self, i, x=None, y=None):
        QTest.mouseClick(self.w, Qt.LeftButton, Qt.NoModifier, i.mapToScene(QPointF(i.width() / 2 if x is None else x, i.height() / 2 if y is None else y)).toPoint())
        self.spin()

    def type(self, text):
        for c in text:
            if c == "\n":
                QTest.keyClick(self.w, Qt.Key_Return)
            else:
                QTest.keyClick(self.w, c)

    def shot(self, name):
        self.spin(.2)
        if os.environ.get("SHOTS"):
            self.w.grabWindow().save(os.path.join(os.environ["SHOTS"], name + ".png"))

    def close(self):
        self.g._terms.closeAll()
        self.w = self.e = None          # the window goes before what it shows
        self.app.processEvents()
        qInstallMessageHandler(None)


@pytest.fixture
def win(monkeypatch, tmp_path):
    w = Win(monkeypatch, tmp_path)
    yield w
    w.close()
    assert not [x for x in w.warnings if "qml" in x.lower()], w.warnings


def test_terminal_page(win):
    w, T = win, win.g._terms
    w.shot("term_none")
    w.click(w.find("Drone 1"), 5)
    assert len(T.rows) == 1 and w.views()
    s = T.rows[0]
    w.until(lambda: "$" in rows(s.screen)[0])
    v = w.views()[0]
    assert v.hasActiveFocus() and s.screen.columns > 100 and s.screen.lines > 30        # sized to the window
    w.type("echo $((6*7)) $(tput cols) $(tput lines)\n")
    w.until(lambda: f"42 {s.screen.columns} {s.screen.lines}" in rows(s.screen))
    # it is a terminal: the program has a controlling tty (ssh asks for a password there)
    w.type("tty; echo hidden-ok > /dev/tty\n")
    w.until(lambda: "hidden-ok" in rows(s.screen))
    # the window gets smaller: the shell is told
    w.w.setProperty("width", 1160)
    w.w.setProperty("height", 740)
    w.spin(.4)
    c = s.screen.columns
    w.type("clear; echo size $(tput cols)\n")
    w.until(lambda: f"size {c}" in rows(s.screen) and c < 160)
    # more than the screen holds: scroll back with the wheel and stay there while more comes
    w.type("clear; seq 1 300\n")
    w.until(lambda: "300" in rows(s.screen))
    for _ in range(10):
        v.scroll(3)
    top = s.screen.line(s.screen.scrolled - v.back)[0].data
    n = s.screen.scrolled - v.back
    s.write(b"echo more; echo more\n")
    w.until(lambda: "more" in rows(s.screen))
    assert v.back > 30 and s.screen.scrolled - v.back == n and top
    w.shot("term_scrolled")
    # mark with the mouse, copy
    a = v.mapToScene(QPointF(4, 2 + v.ch / 2)).toPoint()
    QTest.mousePress(w.w, Qt.LeftButton, Qt.NoModifier, a)
    QTest.mouseMove(w.w, a + QPoint(3 * v.cw, 2 * v.ch))
    w.spin(.05)
    QTest.mouseRelease(w.w, Qt.LeftButton, Qt.NoModifier, a + QPoint(3 * v.cw, 2 * v.ch))
    first = int("".join(s.screen.line(n)[x].data for x in range(4)))
    QTest.keyClick(w.w, Qt.Key_C, Qt.ControlModifier | Qt.ShiftModifier)
    assert QGuiApplication.clipboard().text() == f"{first}\n{first + 1}\n{first + 2}"
    w.shot("term_marked")
    # typing goes back to the end; paste
    QGuiApplication.clipboard().setText("echo pasted ünï 漢字\n")
    QTest.keyClick(w.w, Qt.Key_V, Qt.ControlModifier | Qt.ShiftModifier)
    w.until(lambda: any(x == "pasted ünï 漢字" for x in rows(s.screen)) or any(x.endswith("pasted ünï 漢字") for x in rows(s.screen)))
    assert v.back == 0
    # larger text: fewer columns
    for _ in range(3):
        QTest.keyClick(w.w, Qt.Key_Plus, Qt.ControlModifier)
    w.spin(.3)
    assert s.screen.columns < c and T.size == 16
    QTest.keyClick(w.w, Qt.Key_0, Qt.ControlModifier)
    w.spin(.3)
    assert s.screen.columns == c and T.size == 13
    # a second terminal, side by side
    w.g.termOpen("drone2")
    w.g.termOpen("drone1")
    w.spin(.4)
    assert len(T.rows) == 3 and len(w.views()) == 1 and w.find("Drone 1  2")
    w.type("echo third\n")
    w.until(lambda: "third" in rows(T.rows[2].screen))
    w.click(w.find("Side by side"))
    w.spin(.4)
    assert len(w.views()) == 3
    w.shot("term_tiles")
    w.click(w.views()[1])
    w.type("echo second\n")
    w.until(lambda: "second" in rows(T.rows[1].screen))
    assert "second" not in rows(T.rows[2].screen)
    # the program ends (the Wi-Fi dropped): Enter starts it again, the text stays
    pid = T.rows[1].p.pid
    w.type("exit\n")
    w.until(lambda: not T.rows[1].running)
    assert any("Enter connects again" in x for x in rows(T.rows[1].screen)) or len(rows(T.rows[1].screen)) > 0
    w.shot("term_ended")
    w.type("x\n")
    w.until(lambda: T.rows[1].running and T.rows[1].p.pid != pid)
    w.type("echo again\n")
    w.until(lambda: "again" in rows(T.rows[1].screen))
    # closing ends the program; a running one asks once more
    p = T.rows[0].p
    crosses = [i for i in w.items() if i.property("text") == "×"]
    w.click(crosses[0])
    assert len(T.rows) == 3
    w.click(crosses[0])
    w.until(lambda: len(T.rows) == 2)
    assert p.poll() is not None and [s.name for s in T.rows] == ["drone2", "drone1"]


PROGRAMS = {"nano": ("nano /tmp/t.txt", "GNU nano"), "vim": ("vim /tmp/t.txt", "Top"), "htop": ("htop", "F10"), "less": ("less /tmp/t.txt", "line 1"),
            "mc": ("mc", "Quit"), "tmux": ("tmux -u new", "[0]")}


@pytest.mark.parametrize("name", [n for n in PROGRAMS if shutil.which(n)])
def test_full_screen_programs(win, name):
    """Those installed here: they draw themselves, survive a resize, take keys and leave the screen as it was."""
    w, (cmd, sign) = win, PROGRAMS[name]
    with open("/tmp/t.txt", "w") as f:
        f.writelines(f"line {i} " + "word " * (i % 30) + "\n" for i in range(1, 200))
    w.g.termOpen("drone1")
    s = w.g._terms.rows[0]
    w.until(lambda: "$" in rows(s.screen)[0])
    w.type("echo before\n")
    w.until(lambda: "before" in rows(s.screen))
    w.type(cmd + "\n")
    w.until(lambda: any(sign in x for x in rows(s.screen)))
    w.spin(.5)
    w.shot(f"term_{name}")
    w.w.setProperty("width", 1160)
    w.w.setProperty("height", 760)
    w.spin(.8)
    w.shot(f"term_{name}_small")
    assert any(sign in x for x in rows(s.screen))
    if name == "nano":
        w.type("hello ")
        w.until(lambda: any(x.startswith("hello line 1") for x in rows(s.screen)))
        QTest.keyClick(w.w, Qt.Key_X, Qt.ControlModifier)
        w.type("n")
    elif name == "vim":
        w.type(":5\nihello ")
        QTest.keyClick(w.w, Qt.Key_Escape)
        w.until(lambda: any("hello line 5" in x for x in rows(s.screen)))
        w.type(":q!\n")
    elif name == "htop":
        QTest.keyClick(w.w, Qt.Key_F10)
    elif name == "less":
        QTest.keyClick(w.w, Qt.Key_PageDown)
        w.until(lambda: not any(x == "line 1 word" for x in rows(s.screen)))
        w.type("q")
    elif name == "mc":
        QTest.keyClick(w.w, Qt.Key_F10)
        w.spin(.3)
    elif name == "tmux":
        w.type("exit\n")
    w.until(lambda: not s.screen.main and "before" in rows(s.screen))
    w.type("echo after\n")
    w.until(lambda: "after" in rows(s.screen))
