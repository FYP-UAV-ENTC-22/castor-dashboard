"""Spoken callouts for several drones.

Announcer decides what is worth saying (pure logic, testable). Speaker runs `python -m swarmgcs.voice`
as a separate low-priority process, so speech can never delay the window or the corrections.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import time

CRIT, WARN, INFO = 0, 1, 2
LEVELS = ["Off", "Critical", "Important", "All"]           # how much is spoken
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = os.environ.get("CASTOR_VOICE_MODEL") or os.path.join(HERE, "voice", "en_US-ljspeech-medium.onnx")

# kind: (priority, seconds before the same callout may repeat, how long the cause must hold, text for drones)
KINDS = {
    "battery":   (CRIT, 45, 2.0, "battery critical"),
    "lost":      (CRIT, 30, 0.0, "link lost"),
    "rtk_lost":  (WARN, 20, 3.0, "R T K lost"),
    "rtk_float": (WARN, 30, 4.0, "R T K float"),
    "rtk_fixed": (WARN, 30, 3.0, "R T K fixed"),
    "restored":  (WARN, 20, 1.0, "link restored"),
    "joined":    (WARN, 60, 0.0, "connected"),
    "armed":     (WARN, 3, 0.0, "armed"),
    "disarmed":  (WARN, 3, 0.0, "disarmed"),
    "failsafe":  (CRIT, 30, 0.5, "failsafe"),
    "mode":      (INFO, 3, 1.5, ""),
}
GROUND = {"rtcm_stop": (CRIT, 30, "Corrections stopped"), "rtcm_run": (WARN, 20, "Corrections running"),
          "link_dead": (CRIT, 30, "Ground link stopped")}


def names_text(names):
    """['Drone 1','Drone 3'] -> 'Drones 1 and 3'; other names are read out."""
    nums = [n[6:] for n in names if n.startswith("Drone ") and n[6:].isdigit()]
    if len(names) > 1 and len(nums) == len(names):
        return "Drones " + ", ".join(nums[:-1]) + " and " + nums[-1]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


class Announcer:
    """Collects events, joins the same event from several drones, limits repeats and drops old news."""
    JOIN = 1.2          # wait this long so drones can share one sentence
    STALE = {CRIT: 20, WARN: 8, INFO: 4}
    GRACE = 8           # a drone that just appeared reports only that it is connected

    def __init__(self, clock=time.monotonic):
        self.clock, self.level, self.n = clock, 2, 0
        self.pending, self.said, self.joined = [], {}, {}

    def event(self, kind, drone=None, name="", extra=""):
        t = self.clock()
        if drone is not None:
            prio, gap, hold, text = KINDS[kind]
            if kind == "joined":
                self.joined[drone] = t
            elif t - self.joined.get(drone, -99) < self.GRACE and prio != CRIT:
                return
            key = (kind, drone, extra)
            text = extra or text
        else:
            prio, gap, text = GROUND[kind]
            hold, key = 0.0, (kind, None, "")
        if any(p["key"] == key for p in self.pending) or t - self.said.get(key, -999) < gap:
            return
        self.n += 1
        self.pending.append({"key": key, "t": t, "due": t + max(hold, self.JOIN if drone is not None else 0.2),
                             "prio": prio, "name": name, "text": text, "kind": kind, "drone": drone, "n": self.n})

    def cancel(self, kind, drone=None):
        """The cause is over before it was spoken."""
        self.pending = [p for p in self.pending if not (p["kind"] == kind and p["drone"] == drone)]

    def next(self):
        """Sentence to speak now, or None. Call only when the speaker is idle."""
        t = self.clock()
        keep = []
        for p in self.pending:
            if t - p["due"] <= self.STALE[p["prio"]] and p["prio"] < self.level:
                keep.append(p)
        self.pending = keep
        due = [p for p in keep if p["due"] <= t]
        # another drone is about to report the same thing: wait a moment and say it once
        due = [p for p in due if t - p["due"] > 1.2 or not any(
            q["kind"] == p["kind"] and q["text"] == p["text"] and t < q["due"] <= t + 0.8 for q in keep)]
        if not due:
            return None
        first = min(due, key=lambda p: (p["prio"], p["n"]))
        group = [p for p in due if p["kind"] == first["kind"] and p["text"] == first["text"]] if first["drone"] is not None else [first]
        group.sort(key=lambda p: p["drone"] or 0)
        for p in group:
            self.pending.remove(p)
            self.said[p["key"]] = t
        if first["drone"] is None:
            return first["text"] + "."
        return f"{names_text([p['name'] for p in group])}, {first['text']}."


def player():
    for c in (["pw-play"], ["paplay"], ["aplay", "-q"]):
        if shutil.which(c[0]):
            return c
    return None


class Speaker:
    """Non-blocking handle on the speech process."""

    def __init__(self):
        self.p, self.busy, self.failed = None, False, False

    def start(self):
        if self.p or self.failed:
            return
        try:
            self.p = subprocess.Popen([sys.executable, "-m", "swarmgcs.voice"], cwd=HERE, stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
            os.set_blocking(self.p.stdout.fileno(), False)
        except OSError:
            self.p, self.failed = None, True

    def poll(self):
        """True when ready for a sentence."""
        if not self.p:
            return False
        if self.p.poll() is not None:
            self.p, self.failed, self.busy = None, True, False
            return False
        try:
            if self.p.stdout.read():
                self.busy = False
        except (OSError, TypeError):
            pass
        return not self.busy

    def say(self, text, volume):
        try:
            self.p.stdin.write(f"{max(0, min(100, int(volume)))} {text}\n")
            self.p.stdin.flush()
            self.busy = True
        except (OSError, AttributeError):
            self.failed = True

    def stop(self):
        if self.p:
            try:
                self.p.stdin.close()
                self.p.wait(1)
            except (OSError, subprocess.TimeoutExpired):
                self.p.kill()
            self.p = None


def _voice_process():
    os.nice(10)
    state = os.environ.get("CASTOR_STATE_DIR")
    cache = os.path.join(state, "dashboard", "cache", "voice") if state else os.path.expanduser("~/.cache/castor_ground/voice")
    os.makedirs(cache, exist_ok=True)
    play, voice = player(), None
    if os.path.exists(MODEL):
        try:
            from piper import PiperVoice
            voice = PiperVoice.load(MODEL)
        except Exception:
            voice = None
    import wave
    for line in sys.stdin:
        vol, _, text = line.strip().partition(" ")
        try:
            if voice and play:
                f = os.path.join(cache, hashlib.sha1(text.encode()).hexdigest() + ".wav")
                if not os.path.exists(f):
                    with wave.open(f + ".tmp", "wb") as w:
                        voice.synthesize_wav(text, w)
                    os.replace(f + ".tmp", f)
                cmd = list(play)
                if play[0] == "pw-play":
                    cmd.append(f"--volume={int(vol) / 100}")
                elif play[0] == "paplay":
                    cmd.append(f"--volume={int(vol) * 65536 // 100}")
                subprocess.run(cmd + [f], timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif shutil.which("spd-say"):
                subprocess.run(["spd-say", "-w", "-i", str(int(vol) * 2 - 100), text], timeout=15)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        print("done", flush=True)


if __name__ == "__main__":
    _voice_process()
