"""RTCM3 framing, CRC check and packing into GPS_RTCM_DATA sized blocks."""
import math
from collections import deque

BLOCK = 180                      # GPS_RTCM_DATA payload
KEEP_ALWAYS = {1005, 1006}       # base position, never filtered out

_T = []
for _i in range(256):
    _c = _i << 16
    for _ in range(8):
        _c = (_c << 1) ^ (0x1864CFB if _c & 0x800000 else 0)
    _T.append(_c & 0xFFFFFF)


def crc24q(b):
    c = 0
    for x in b:
        c = ((c << 8) & 0xFFFFFF) ^ _T[(c >> 16) ^ x]
    return c


def build(payload):
    h = bytes([0xD3, len(payload) >> 8, len(payload) & 0xFF]) + payload
    return h + crc24q(h).to_bytes(3, "big")


def msg_id(f):
    return (f[3] << 4) | (f[4] >> 4)


class Framer:
    """Feed arbitrary bytes, get whole CRC-valid frames. Resyncs after corruption."""

    def __init__(self):
        self.buf = bytearray()
        self.crc_errors = 0
        self.skipped = 0

    def feed(self, data):
        self.buf += data
        out, b = [], self.buf
        while True:
            i = b.find(0xD3)
            if i < 0:
                self.skipped += len(b)
                b.clear()
                return out
            if i:
                self.skipped += i
                del b[:i]
            if len(b) < 3:
                return out
            n = ((b[1] & 3) << 8) | b[2]
            if b[1] & 0xFC or n < 2:
                self.skipped += 1
                del b[:1]
                continue
            if len(b) < n + 6:
                return out
            f = bytes(b[:n + 6])
            if crc24q(f[:-3]) != int.from_bytes(f[-3:], "big"):
                self.crc_errors += 1
                del b[:1]
                continue
            del b[:n + 6]
            out.append(f)


def packets(block, seq):
    """(flags, data) list for one block; next sequence number."""
    if len(block) <= BLOCK:
        return [((seq & 31) << 3, block)], seq + 1
    if len(block) <= 4 * BLOCK:
        parts = [block[i:i + BLOCK] for i in range(0, len(block), BLOCK)]
        if len(block) % BLOCK == 0 and len(parts) < 4:
            parts.append(b"")
        return [(1 | k << 1 | (seq & 31) << 3, p) for k, p in enumerate(parts)], seq + 1
    out = []                                    # larger than 720: plain byte stream, PX4 reparses it
    for i in range(0, len(block), BLOCK):
        out.append(((seq & 31) << 3, block[i:i + BLOCK]))
        seq += 1
    return out, seq


class SendQueue:
    """Whole frames in arrival order, joined into blocks of at most 180 B.

    A block never mixes part of a frame with another, so a lost radio packet costs only the
    frames inside it. Frames are never reordered (the MSM end-of-epoch flag depends on order).
    """

    def __init__(self, max_age=0.9):
        self.q = deque()                        # (t_rx, id, frame)
        self.max_age = max_age
        self.dropped = 0

    def push(self, t, mid, frame):
        # a newer frame of the same type makes an old unsent one useless
        keep = deque()
        for e in self.q:
            if e[1] == mid and t - e[0] > self.max_age:
                self.dropped += 1
            else:
                keep.append(e)
        keep.append((t, mid, frame))
        self.q = keep

    def full(self):
        """True when the first block cannot take any more queued frames."""
        n = 0
        for _, _, f in self.q:
            n += len(f)
            if n > BLOCK:
                return True
        return n == BLOCK

    def pop_block(self):
        if not self.q:
            return None
        t, mid, f = self.q.popleft()
        block, ids = f, [mid]
        while self.q and len(block) + len(self.q[0][2]) <= BLOCK:
            e = self.q.popleft()
            block += e[2]
            ids.append(e[1])
        return t, ids, block


def base_position(f):
    """ECEF metres from 1005/1006, else None."""
    if msg_id(f) not in KEEP_ALWAYS:
        return None
    v, nbits = int.from_bytes(f[3:-3], "big"), (len(f) - 6) * 8

    def sgn(off, n):
        x = (v >> (nbits - off - n)) & ((1 << n) - 1)
        return x - (1 << n) if x >> (n - 1) else x
    p = tuple(sgn(o, 38) * 1e-4 for o in (34, 74, 114))
    return p if any(p) else None


def ecef_to_lla(x, y, z):
    a, e2 = 6378137.0, 6.69437999014e-3
    p, lon = math.hypot(x, y), math.atan2(y, x)
    lat = math.atan2(z, p * (1 - e2))
    for _ in range(6):
        n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        h = p / math.cos(lat) - n
        lat = math.atan2(z, p * (1 - e2 * n / (n + h)))
    return math.degrees(lat), math.degrees(lon), h


def distance(lat1, lon1, lat2, lon2):
    k = math.radians(1) * 6371000
    return math.hypot((lat2 - lat1) * k, (lon2 - lon1) * k * math.cos(math.radians(lat1)))
