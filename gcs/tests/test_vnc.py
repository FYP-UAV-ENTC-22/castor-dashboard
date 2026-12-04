"""The Desktop page: the VNC client (vnc.py), and what it starts on the Pi (pi/desktop)."""
import os
import shutil
import struct
import subprocess
import sys
import time
import zlib
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage

from swarmgcs import release, vnc

APP = QGuiApplication.instance() or QGuiApplication([])
RED, BLUE, GREY = b"\xff\x00\x00", b"\x00\x00\xff", b"\x80\x80\x80"


class Server:
    """What a server sends, written down; the client's bytes end up in .out."""

    def __init__(self, w=64, h=32):
        self.b = b"RFB 003.008\n" + b"\x02\x05\x01" + bytes(4) + struct.pack(">HH", w, h) + bytes(16) + struct.pack(">I", 4) + b"test"
        self.out, self.z = b"", [zlib.compressobj() for _ in range(4)]

    def client(self, photo=False):
        data, at = self.b, [0]

        def read(n):
            b = data[at[0]:at[0] + n]
            at[0] += n
            if len(b) < n:
                raise EOFError
            return b

        def write(b):
            self.out += b
        r = vnc.Rfb(read, write, photo)
        r.start()
        self.out = b""
        return r

    def picture(self, *rects):
        self.b += struct.pack(">BxH", 0, len(rects)) + b"".join(rects)
        return self

    def packed(self, stream, d):
        z = self.z[stream].compress(d) + self.z[stream].flush(zlib.Z_SYNC_FLUSH)
        return length(len(z)) + z


def length(n):
    return bytes([n]) if n < 128 else bytes([n & 127 | 128, n >> 7]) if n < 16384 else bytes([n & 127 | 128, n >> 7 & 127 | 128, n >> 14])


def rect(x, y, w, h, enc, data=b""):
    return struct.pack(">HHHHi", x, y, w, h, enc) + data


def px(r, x, y):
    return QColor(r.img.pixel(x, y)).getRgb()[:3]


def test_greeting():
    s = Server()
    out = []
    data = iter([s.b])
    b = next(data)

    def read(n):
        nonlocal b
        a, b = b[:n], b[n:]
        return a
    vnc.Rfb(read, out.append).start()
    assert out[0] == b"RFB 003.008\n" and out[1:3] == [b"\x01", b"\x01"]                 # no password, others may stay
    assert out[3][:8] == b"\x00\x00\x00\x00\x20\x18\x00\x01" and out[3][14:17] == bytes([16, 8, 0])
    n = struct.unpack_from(">H", out[4], 2)[0]
    enc = struct.unpack_from(f">{n}i", out[4], 4)
    assert vnc.TIGHT in enc and vnc.SIZES in enc and not any(-32 <= e <= -23 for e in enc)      # lossless unless told otherwise
    with pytest.raises(vnc.Broken, match="password"):
        s = Server()
        s.b = s.b.replace(b"\x02\x05\x01", b"\x01\x02", 1)
        s.client()


def test_pictures():
    s = Server()
    # one colour; a full-colour part; one too small to be packed
    grad = bytes(v for y in range(8) for x in range(10) for v in (x * 20, y * 30, 7))
    s.picture(rect(0, 0, 64, 32, 7, b"\x80" + GREY), rect(10, 4, 10, 8, 7, b"\x00" + s.packed(0, grad)), rect(0, 0, 1, 2, 7, b"\x00" + RED + BLUE))
    # two colours as bits, five as bytes, on another zlib stream, which goes on from one to the next
    s.picture(rect(32, 0, 10, 2, 7, b"\x50\x01\x01" + RED + BLUE + b"\xff\xc0\x00\x40"),
              rect(32, 8, 4, 4, 7, b"\x50\x01\x04" + RED + BLUE + GREY + b"\x01\x02\x03" + b"\x09\x08\x07" + s.packed(1, bytes([0, 1, 2, 3] * 4))),
              rect(32, 16, 4, 4, 7, b"\x50\x01\x04" + RED + BLUE + GREY + b"\x01\x02\x03" + b"\x09\x08\x07" + s.packed(1, bytes([4, 3, 2, 1] * 4))))
    # copied from another place, plain, until "that was the last one"
    s.b += struct.pack(">BxH", 0, 0xFFFF) + rect(50, 20, 4, 4, 1, struct.pack(">HH", 32, 8)) + rect(0, 30, 2, 1, 0, b"\x03\x02\x01\x00\x06\x05\x04\x00") + rect(0, 0, 0, 0, vnc.LAST)
    r = s.client()
    assert r.message() and px(r, 63, 31) == (128, 128, 128) and px(r, 13, 9) == (60, 150, 7) and px(r, 0, 0) == (255, 0, 0) and px(r, 0, 1) == (0, 0, 255)
    assert r.message() and px(r, 32, 0) == (0, 0, 255) and px(r, 41, 0) == (0, 0, 255) and px(r, 32, 1) == (255, 0, 0) and px(r, 41, 1) == (0, 0, 255)
    assert [px(r, 32 + i, 9) for i in range(4)] == [(255, 0, 0), (0, 0, 255), (128, 128, 128), (1, 2, 3)] and px(r, 32, 17) == (9, 8, 7)
    assert r.message() and px(r, 51, 21) == (0, 0, 255) and px(r, 0, 30) == (1, 2, 3) and px(r, 1, 30) == (4, 5, 6)
    with pytest.raises(EOFError):
        r.message()


def test_gradient_and_jpeg():
    w, h = 6, 5
    img = [[[(x * 9 + y * y * 5 + c * 40) % 256 for c in range(3)] for x in range(w)] for y in range(h)]
    v = lambda x, y, c: img[y][x][c] if x >= 0 and y >= 0 else 0
    d = bytes((v(x, y, c) - max(0, min(255, v(x - 1, y, c) + v(x, y - 1, c) - v(x - 1, y - 1, c)))) & 255 for y in range(h) for x in range(w) for c in range(3))
    pic = QImage(32, 32, QImage.Format_RGB32)
    pic.fill(QColor(200, 40, 90))
    a = QByteArray()
    b = QBuffer(a)
    b.open(QIODevice.WriteOnly)
    pic.save(b, "JPG", 90)
    s = Server()
    s.picture(rect(0, 0, w, h, 7, b"\x40\x02" + s.packed(0, d)), rect(32, 0, 32, 32, 7, b"\x90" + length(a.size()) + a.data()))
    r = s.client(photo=True)
    r.message()
    assert all(px(r, x, y) == tuple(img[y][x]) for x in range(w) for y in range(h))
    assert all(abs(p - q) < 6 for p, q in zip(px(r, 48, 16), (200, 40, 90)))


def test_size_cursor_and_the_rest():
    s = Server()
    s.b += b"\x02" + b"\x03\x00\x00\x00" + struct.pack(">i", 5) + b"hello"                     # the bell and the clipboard are no pictures
    s.picture(rect(0, 0, 64, 32, vnc.SIZES, b"\x01\x00\x00\x00" + struct.pack(">IHHHHI", 7, 0, 0, 64, 32, 3)))
    s.picture(rect(1, 4, 100, 50, vnc.SIZES, b"\x01\x00\x00\x00" + struct.pack(">IHHHHI", 7, 0, 0, 100, 50, 3)),
              rect(2, 1, 9, 2, vnc.CURSOR, b"\x03\x02\x01\x00" * 18 + b"\xff\x80\x01\x00"))
    r = s.client()
    assert not r.message() and not r.message() and r.want(100, 50) is False and s.out == b""   # not known yet whether it can
    assert r.message() and r.want(64, 32) is False and r.want(-1, -1) is False and r.want(100, 50)
    assert s.out == struct.pack(">BxHHBxIHHHHI", 251, 100, 50, 1, 7, 0, 0, 100, 50, 3)
    assert r.message() and (r.img.width(), r.img.height()) == (100, 50)
    c, x, y = r.cursor
    assert (x, y, c.width(), c.height()) == (2, 1, 9, 2) and c.pixel(0, 0) == 0xFF010203 and c.pixel(0, 1) == 0x00000000 and c.pixel(7, 1) >> 24 == 255
    s.out = b""
    r.pointer(1, 5000, -3)
    r.key(0xFF0D, True)
    r.ask()
    r.ask(True, (16, 16))
    assert s.out == struct.pack(">BBHH", 5, 1, 99, 0) + struct.pack(">BBxxI", 4, 1, 0xFF0D) + struct.pack(">BBHHHH", 3, 1, 0, 0, 100, 50) + struct.pack(">BBHHHH", 3, 0, 0, 0, 16, 16)
    for bad in (rect(0, 0, 8, 8, 5), rect(0, 0, 8, 8, 7, b"\xa0"), rect(0, 0, 8, 8, 7, b"\x00" + Server().packed(0, b"abc"))):
        with pytest.raises(vnc.Broken):
            Server().picture(bad).client().message()


def test_keys():
    k = vnc.keysym
    assert k(Qt.Key_A, "a") == 97 and k(Qt.Key_A, "A") == 65 and k(Qt.Key_C, "\x03") == 99 and k(Qt.Key_Return, "\r") == 0xFF0D
    assert k(Qt.Key_F5, "") == 0xFFC2 and k(Qt.Key_Control, "") == 0xFFE3 and k(Qt.Key_Odiaeresis, "ö") == 0xF6 and k(Qt.Key_unknown, "අ") == 0x1000D85 and k(Qt.Key_VolumeUp, "") == 0


# a server on stdin and stdout: every picture asked for is 100 x 50 plain points, 20 kB. It writes down when it was asked
FAKE = '''
import os, struct, sys, time
def read(n):
    b = b""
    while len(b) < n:
        c = os.read(0, n - len(b))
        if not c: sys.exit()
        b += c
    return b
w = lambda b: os.write(1, b)
log = open(sys.argv[1], "a", buffering=1)
w(b'{"ok": true, "server": "x", "screen": "y"}\\n' + b"RFB 003.008\\n"); read(12); w(b"\\x01\\x01"); read(1); w(bytes(4)); read(1)
w(struct.pack(">HH", 100, 50) + bytes(20))
n = 0
while True:
    t = read(1)[0]
    if t == 0: read(19)
    elif t == 2: read(1); read(4 * struct.unpack(">H", read(2))[0])
    elif t == 3:
        inc, x, y, a, b = struct.unpack(">BHHHH", read(9)); n += 1; log.write(f"{time.monotonic()} ask {inc} {a}\\n")
        if a == 16: w(struct.pack(">BxHHHHHi", 0, 1, 0, 0, 100, 50, -308) + b"\\x01\\x00\\x00\\x00" + struct.pack(">IHHHHI", 7, 0, 0, 100, 50, 0))
        else: w(struct.pack(">BxHHHHHi", 0, 1, 0, 0, 100, 50, 0) + bytes([n % 256, 0, 0, 0]) * 5000)
    elif t == 4: log.write(f"{time.monotonic()} key {struct.unpack('>BxxI', read(7))}\\n")
    elif t == 5: read(5)
    elif t == 251: log.write(f"{time.monotonic()} size {struct.unpack('>xHH', read(5))}\\n"); read(2 + 16)
'''


def spin(t, until=lambda: False):
    end = time.monotonic() + t
    while time.monotonic() < end and not until():
        APP.processEvents()
        time.sleep(.005)


def test_it_holds_back(tmp_path):
    """The picture is asked for at the pace of the limit, slower while a drone is armed, and not at all while nobody looks."""
    log = tmp_path / "log"
    asks = lambda: [float(x.split()[0]) for x in log.read_text().splitlines() if " ask 1 " in x]
    d = vnc.Desktop(limit=2, make=lambda h: [sys.executable, "-c", FAKE, str(log)])
    d.wants = QSize(1024, 600)
    d.watch(True)
    d.open({"name": "x", "title": "X"})
    try:
        spin(5, lambda: d.state_ == "on")
        assert d.state_ == "on" and [x.split()[1] for x in log.read_text().splitlines()][:3] == ["ask", "size", "ask"]       # its size first
        spin(2)
        assert 18 <= len(asks()) <= 30                                              # 20 kB at 2 Mbit/s: 12.5 a second
        d.calm, n = True, len(asks())
        spin(2)
        assert 8 <= len(asks()) - n <= 15                                           # 1 Mbit/s
        d.calm, d.limit_ = False, 0
        n = len(asks())
        spin(1)
        assert 12 <= len(asks()) - n <= vnc.FPS + 2
        d.watch(False)
        spin(.3)
        n = len(asks())
        spin(1.5)
        assert len(asks()) == n and d.state_ == "on"
        d.watch(True)
        spin(1)
        assert len(asks()) > n
    finally:
        d.close()
    assert d.state_ == "off" and d.p is None


def test_what_goes_wrong_is_told(tmp_path):
    for src, says in (("print('{\"ok\": false, \"why\": \"nobody is logged in\"}')", "Nobody is logged in"),
                      ("import sys; sys.exit('ssh: connect to host x.local port 22: Connection refused')", ""), ("print('hello')", "")):
        d = vnc.Desktop(make=lambda h: [sys.executable, "-c", src])
        d.open({"name": "x", "title": "X"})
        spin(5, lambda: d.state_ == "bad")
        assert d.state_ == "bad" and d.text_ and (not says or d.text_ == says), d.text_
        d.close()


@pytest.mark.skipif(not all(map(shutil.which, ("Xvfb", "openbox", "x11vnc"))), reason="needs Xvfb, openbox and x11vnc")
def test_an_x11_desktop(tmp_path):
    """pi/desktop on a real X server: the picture comes, keys arrive, no port is open, nothing is left."""
    env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "QT_QPA_PLATFORM")}
    env.update(DISPLAY=":87", XDG_RUNTIME_DIR=str(tmp_path))
    ports = lambda: {x.split()[1] for f in ("tcp", "tcp6") if os.path.exists("/proc/net/" + f) for x in open("/proc/net/" + f) if x.split()[3] == "0A"}
    had = ports()
    ps = [subprocess.Popen(["Xvfb", ":87", "-screen", "0", "640x480x24", "-nolisten", "tcp"], stderr=subprocess.DEVNULL)]
    time.sleep(1)
    ps.append(subprocess.Popen(["openbox"], env=env, stderr=subprocess.DEVNULL))
    time.sleep(1)
    d = vnc.Desktop(limit=0, make=lambda h: ["env", "XDG_RUNTIME_DIR=" + str(tmp_path), sys.executable, os.path.join(release.PI, "desktop")])
    d.watch(True)
    try:
        d.open({"name": "x", "title": "X"})
        spin(10, lambda: d.state_ != "wait")
        assert d.state_ == "on" and d.shown.size() == QSize(640, 480), d.text_
        assert ports() == had and len([p for p in os.listdir(tmp_path) if p.startswith("castor-desktop-")]) == 1
        assert os.stat(tmp_path / [p for p in os.listdir(tmp_path) if p.startswith("castor-desktop-")][0]).st_mode & 0o777 == 0o700
    finally:
        d.close()
        spin(4, lambda: not [p for p in os.listdir(tmp_path) if p.startswith("castor-desktop-")])
        for p in reversed(ps):
            p.terminate()
            p.wait()
    assert not [p for p in os.listdir(tmp_path) if p.startswith("castor-desktop-")]
