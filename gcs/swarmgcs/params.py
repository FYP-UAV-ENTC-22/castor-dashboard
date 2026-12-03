"""The dashboard's copy of every drone's parameters, so that QGroundControl never loads them by radio.

QGroundControl asks a drone for all parameters at once and again for each that is late. Over a radio
with time slots that fills the drone's send buffer: the telemetry of the whole swarm stops for
minutes. So the copy is loaded from here, a few at a time and as fast as the answers come, next to
the telemetry. It is kept on disk and checked with one question: PX4's hash over all parameters. A
few (calibration) are not part of that hash; they are read again after each check.
"""
import json
import os
import re
import struct
import threading
import zlib

VALUE = struct.Struct("<4sHH16sB")          # PARAM_VALUE: value, count, index, name, type
HASH = "_HASH_CHECK"
NOT_HASHED = re.compile(r"CAL_(ACC|GYRO|MAG|BARO)\d+_([XYZ]?OFF|[XYZ](SCALE|COMP|ODIAG))|COM_FLIGHT_UUID|COM_MODE\d_HASH|EKF2_MAG_DECL|LND_FLIGHT_T_(HI|LO)|SENS_DPRES_OFF")
AGAIN = 2.5                                 # s without an answer until a parameter is asked for again
FRESH = 60                                  # s a check is trusted
WINDOW = 6                                  # parameters asked for and not answered yet, at most


def name_of(p):
    return VALUE.unpack(p)[3].rstrip(b"\0").decode("ascii", "replace")


class Copy:
    """One drone's parameters: {name: PARAM_VALUE payload as the drone sent it}."""

    def __init__(self, path):
        self.path, self.vals, self.hash, self.exact = path, {}, None, True
        self.good = self.asked = self.changed = -1e9
        self.check = self.dirty = False     # the hash is to be asked for; the file is old
        self.new = None                     # {name: payload} while all are loaded
        self.first = None                   # the drone's hash when that began
        self.todo, self.out, self.win, self.count = [], {}, 1.0, 0
        try:
            d = json.load(open(path))
            self.vals = {name_of(p): p for p in map(bytes.fromhex, d["vals"])}
            self.hash, self.exact, self.count = d["hash"], d["exact"], len(self.vals)
        except (OSError, ValueError, KeyError, TypeError, struct.error):
            self.vals, self.hash = {}, None

    def sum(self):
        """PX4's hash of the copy."""
        c = 0
        for n in sorted(self.vals):
            if not NOT_HASHED.fullmatch(n):
                c = crc(self.vals[n][:4], crc(n.encode(), c))
        return c

    def want(self, t):
        """Someone needs the parameters. True if the copy is right."""
        ok = self.new is None and self.hash is not None and t - self.good < FRESH
        self.check = self.check or not (ok or self.new is not None)
        return ok

    def next(self, t):
        """What to ask the drone now: (name, index), or None."""
        if self.check:
            if t - self.asked < AGAIN:
                return None
            self.asked = t
            return HASH, -1
        late = [i for i, x in self.out.items() if t - x > AGAIN]
        if late:
            self.win = max(1.0, self.win / 2)
            for i in late:
                del self.out[i]
            self.todo = late + self.todo
        if not self.todo or len(self.out) >= int(self.win):
            return None
        i = self.todo.pop(0)
        self.out[i] = t
        return "", i

    def heard(self, p, t):
        """A PARAM_VALUE of the drone. "loaded" when all have come, "right" when the copy was checked, else ""."""
        raw, count, index, _, _ = VALUE.unpack(p)
        n = name_of(p)
        if n == HASH:
            return self.compare(struct.unpack("<I", raw)[0], count, t)
        if index < 65535 and (index in self.out or index in self.todo):
            if self.out.pop(index, None) is None:
                self.todo.remove(index)
            self.win = min(WINDOW, self.win + 1 / self.win)
            self.dirty = self.dirty or not self.todo and not self.out and self.new is None
        if self.new is not None:
            self.new[n] = p
            if not self.todo and not self.out:
                self.vals, self.check, self.asked = self.new, True, -1e9    # all here: is it what the drone has?
        elif self.hash is not None and self.vals.get(n, b"")[:4] != raw:
            self.vals[n], self.changed = p, t
            if not NOT_HASHED.fullmatch(n):
                self.check, self.asked = True, t - AGAIN + .5               # it was changed, here or elsewhere
        return ""

    def compare(self, h, count, t):
        if self.new is not None and not self.check:
            return ""                       # still loading
        self.check, done = False, self.new is not None
        mine = self.sum() if self.vals and len(self.vals) == count else None
        # right: the hash is that of the copy, or has not changed since the copy was made. The second
        # holds for a PX4 that leaves other parameters out of its hash than NOT_HASHED.
        if mine is None or h != mine and h != (self.first if done else self.hash) and (done or self.exact or t - self.changed > 10):
            self.new, self.out, self.win, self.count, self.first, self.todo = {}, {}, 1.0, count, h, list(range(count))
            return ""
        if not done and t - self.good > FRESH:
            self.todo = [VALUE.unpack(p)[2] for n, p in self.vals.items() if NOT_HASHED.fullmatch(n)]
        self.exact, self.new, self.good = h == mine, None, t
        if h != self.hash or done:
            self.hash, self.dirty = h, True
        return "loaded" if done else "right"

    def answer(self):
        """The hash as the drone would state it."""
        return VALUE.pack(struct.pack("<I", self.hash), len(self.vals), 65535, HASH.encode(), 5)

    def all(self):
        """Every parameter, numbered anew: a change can shift the drone's own numbers."""
        n = len(self.vals)
        return [VALUE.pack(v, n, i, b, ty) for i, (v, _, _, b, ty) in enumerate(VALUE.unpack(self.vals[k]) for k in sorted(self.vals))]


def crc(b, c):
    """zlib's, without its inversions: what PX4 uses."""
    return zlib.crc32(b, c ^ 0xFFFFFFFF) ^ 0xFFFFFFFF


class Params:
    def __init__(self, folder, ids):
        self.lock, self.turn = threading.Lock(), 0
        self.d = {i: Copy(os.path.join(folder, f"drone{i}.json")) for i in ids}

    def next(self, t, alive):
        """(drone, name, index) to ask for now, the drones in turn, or None."""
        with self.lock:
            ids = sorted(self.d)
            for k in range(len(ids)):
                i = ids[(self.turn + k) % len(ids)]
                if not alive(i):
                    self.d[i].good = -1e9       # who knows what it does meanwhile
                    continue
                q = self.d[i].next(t)
                if q:
                    self.turn = ids.index(i) + 1
                    return i, *q
        return None

    def save(self):
        """Write the copies that changed."""
        for c in self.d.values():
            with self.lock:
                d = c.dirty and c.hash is not None and {"hash": c.hash, "exact": c.exact, "vals": [p.hex() for p in c.vals.values()]}
                c.dirty = False
            if d:
                os.makedirs(os.path.dirname(c.path), exist_ok=True)
                with open(c.path + ".new", "w") as f:
                    json.dump(d, f)
                os.replace(c.path + ".new", c.path)

    def state(self):
        """{drone: (loaded, of, right)} of those anyone asked for."""
        with self.lock:
            return {i: (len(c.vals if c.new is None else c.new), c.count if c.new is not None else len(c.vals), c.new is None)
                    for i, c in self.d.items() if c.good > 0 or c.new is not None}
