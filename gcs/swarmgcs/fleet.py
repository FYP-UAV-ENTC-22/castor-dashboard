"""Fleet process: watches every CASTOR Pi over SSH and follows its container logs.

Runs beside the link process (its own process, its own pipe to the window), so a slow or dead
SSH connection can never stall the window or the RTK corrections. Read-only, apart from one
thing done only on a button press: adding this laptop's fleet key to a Pi's authorized_keys. It
never restarts, updates or configures the stack. Deploying comes later, through castor-update and
its update gate on the Pi.

Hosts come from fleet.json in the state folder, created on first use with the naming
convention: drone N is host droneN.local, user droneN, dashboard slot N; the payload is
payload.local, slot 4. Each host's container logs are kept in a ring for the window and
appended to <state>/fleet/logs/<name>/<date>.log.

The fleet key (<state>/fleet/ssh/id_ed25519, no passphrase, one per laptop) lets the dashboard
reach the Pis without the desktop's SSH agent, so it works the same in the container and on
any laptop. A Pi learns it once, over a connection that already works or with the Pi's
password, which goes straight to ssh through SSH_ASKPASS and is never stored.
"""
import calendar
import collections
import json
import os
import re
import select
import shlex
import socket
import subprocess
import threading
import time

STATE = os.environ.get("CASTOR_STATE_DIR") or os.path.expanduser("~/.castor")
DIR = os.path.join(STATE, "fleet")
INVENTORY = os.path.join(DIR, "fleet.json")
KNOWN = os.path.join(DIR, "known_hosts")       # host keys trusted from the dashboard
KEY = os.path.join(DIR, "ssh", "id_ed25519")   # the fleet key, once it exists
LOGS = os.path.join(DIR, "logs")
POLL = 5.0          # s between status probes of one host
TIMEOUT = 12.0      # s before a probe counts as no answer
RING = 5000         # log lines kept per host in memory

DEFAULT = [{"name": f"drone{i}", "slot": i, "role": "drone"} for i in (1, 2, 3)] + [{"name": "payload", "slot": 4, "role": "payload"}]
COMPONENTS = ("vehicle", "localization", "planning", "system", "zenoh-bridge")


def normalize(h):
    """Fill the convention: host <name>.local, user <name>, title "Drone N" / "Payload"."""
    h = dict(h)
    n = h["name"]
    h.setdefault("host", f"{n}.local")
    h.setdefault("user", n)
    h.setdefault("role", "drone")
    h.setdefault("slot", 0)
    m = re.fullmatch(r"drone(\d+)", n)
    h.setdefault("title", f"Drone {m.group(1)}" if m else n.capitalize())
    return h


def inventory(path=INVENTORY):
    """The hosts in fleet.json; the file is created with the convention on first use."""
    try:
        with open(path) as f:
            hosts = json.load(f)["hosts"]
    except FileNotFoundError:
        hosts = DEFAULT
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                json.dump({"hosts": DEFAULT}, f, indent=1)
        except OSError:
            pass
    return [normalize(h) for h in hosts if isinstance(h, dict) and h.get("name")]


def control_dir():
    d = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "castor-ssh")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def host_opts(h):
    """The host key checked under the host's name (HostKeyAlias), so a new address on a new
    network needs nothing."""
    return ["-o", "ConnectTimeout=6", "-o", f"HostKeyAlias={h['name']}", "-o", "StrictHostKeyChecking=yes",
            "-o", f"UserKnownHostsFile={KNOWN} ~/.ssh/known_hosts", "-o", "LogLevel=ERROR"]


def ssh_cmd(h, remote):
    """ssh with keys only (the fleet key, then the agent's) and one shared connection per host
    (ControlMaster)."""
    o = ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2",
         "-o", "ControlMaster=auto", "-o", f"ControlPath={control_dir()}/%C", "-o", "ControlPersist=60"] + host_opts(h)
    if os.path.exists(KEY):
        o += ["-i", KEY]
    return o + [f"{h['user']}@{h['host']}", remote]


def ensure_key(path=KEY):
    """This laptop's fleet public key line, the key pair created on first use ("" if ssh-keygen
    fails). The comment names the laptop, so a Pi's key list shows whose key it is."""
    try:
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"castor-dashboard@{socket.gethostname()}",
                            "-f", path], check=True, capture_output=True, timeout=20)
        with open(path + ".pub") as f:
            return f.read().strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def key_check(pub):
    """A probe line telling whether the Pi already holds the fleet key (matched on the key
    itself, not its comment)."""
    k = pub.split()
    if len(k) < 2:
        return ""
    return f"grep -qsF {shlex.quote(k[1])} ~/.ssh/authorized_keys && echo key=1 || echo key=0\n"


def install_script(pub):
    """Add the key to ~/.ssh/authorized_keys once; a last line without a newline is ended first."""
    k = shlex.quote(pub)
    b = shlex.quote(pub.split()[1])
    return ("umask 077; mkdir -p ~/.ssh && f=~/.ssh/authorized_keys && touch $f && "
            f"if grep -qsF {b} $f; then echo present; else "
            '{ [ -z "$(tail -c 1 $f)" ] || echo >> $f; } && '
            f"printf '%s\\n' {k} >> $f && echo added; fi")


def askpass():
    """A helper ssh runs for the password (SSH_ASKPASS); it prints the variable it is given."""
    p = os.path.join(control_dir(), "askpass")
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write('#!/bin/sh\nprintf \'%s\\n\' "$CASTOR_FLEET_PASSWORD"\n')
        os.chmod(p, 0o700)
    return p


def ssh_error(err):
    """(state, text) for an ssh failure."""
    e = err or ""
    if "IDENTIFICATION HAS CHANGED" in e:
        return "bad", "Host key changed: not the machine trusted before"
    if "Host key verification failed" in e or "host key is known" in e:
        return "warn", "Host key not trusted yet"
    if "Permission denied" in e:
        return "bad", "Login refused (no key accepted)"
    if "Could not resolve" in e:
        return "off", "Not found on the network"
    if "timed out" in e or "No route" in e or "refused" in e or "unreachable" in e:
        return "off", "No answer"
    return "off", (e.strip().splitlines() or ["No answer"])[-1][:80]


# One ssh call per probe. key=value lines, then one c=... line per container of the stack.
PROBE = r"""
echo "host=$(hostname)"
echo "now=$(date +%s)"
echo "uptime=$(cut -d. -f1 /proc/uptime)"
echo "temp=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null)"
echo "throttled=$(cat /sys/devices/platform/soc/soc:firmware/get_throttled 2>/dev/null)"
echo "load=$(cut -d' ' -f1 /proc/loadavg)"
echo "mem=$(awk '/MemTotal/{t=$2}/MemAvailable/{a=$2}END{print a" "t}' /proc/meminfo)"
echo "disk=$(df -Pk / | awk 'NR==2{print $4" "$2}')"
echo "wifi=$(nmcli -t -f IN-USE,SSID,SIGNAL dev wifi list --rescan no 2>/dev/null | grep '^\*' | head -1 | cut -d: -f2-)"
echo "ip=$(hostname -I 2>/dev/null | cut -d' ' -f1)"
echo "tag=$(grep -s '^CASTOR_TAG=' /etc/castor/stack.env | cut -d= -f2)"
echo "pin=$(grep -s '^CASTOR_TAG=' /var/lib/castor/stack-tag.env | cut -d= -f2)"
echo "robot=$(grep -sE '^  (id|namespace):' /etc/castor/robot.yaml | awk '{print $2}' | tr '\n' ' ')"
echo "fc=$(awk '/^fc:/{f=1} f&&/^  enabled:/{print $2; exit}' /etc/castor/robot.yaml 2>/dev/null)"
echo "gate=$(cat /run/castor/update_gate 2>/dev/null)"
echo "deploy=$(tail -n 1 /var/log/castor/deployments.log 2>/dev/null)"
echo "docker=$(docker info --format '{{.ServerVersion}}' 2>/dev/null || echo none)"
docker ps -a --filter label=com.docker.compose.project=castor --format '{{.Names}}|{{.State}}|{{.Status}}|{{.Image}}|{{.Label "org.opencontainers.image.revision"}}|{{.CreatedAt}}' 2>/dev/null | sed 's/^/c=/'
"""


def parse_probe(out):
    """PROBE's output -> dict; containers as a list of dicts (the one-shot zenoh-config dropped)."""
    d, cs = {}, []
    for line in out.splitlines():
        k, _, v = line.partition("=")
        if k == "c":
            p = (v.split("|") + [""] * 6)[:6]
            short = re.sub(r"^castor-|-\d+$", "", p[0])
            if short == "zenoh-config":
                continue
            cs.append({"name": p[0], "short": short, "state": p[1], "status": p[2], "image": p[3],
                       "rev": p[4][:12], "created": p[5]})
        elif k:
            d[k] = v.strip()
    order = {c: i for i, c in enumerate(COMPONENTS)}
    d["containers"] = sorted(cs, key=lambda c: order.get(c["short"], 99))
    return d


def gb(kib):
    return f"{int(kib) / 1048576:.1f} GB"


def dur(s):
    s = int(s)
    return f"{s // 86400} d {s % 86400 // 3600} h" if s >= 86400 else f"{s // 3600} h {s % 3600 // 60} min" if s >= 3600 else f"{s // 60} min"


def summarize(h, d, ms):
    """The card the window shows for one answering host."""
    c = {"state": "good", "status": "Online", "ms": ms, "ip": d.get("ip", ""), "hostname": d.get("host", "")}
    try:
        c["temp"] = f"{int(d['temp']) / 1000:.0f} °C"
        c["tempState"] = "bad" if int(d["temp"]) >= 80000 else "warn" if int(d["temp"]) >= 70000 else "good"
    except (KeyError, ValueError):
        c["temp"], c["tempState"] = "--", "off"
    try:        # firmware bit field, hex: bits 0-3 happening now, bits 16-19 happened since boot
        th = int(d.get("throttled", ""), 16)
        now_ = [n for b, n in ((1, "under-voltage"), (2, "frequency capped"), (4, "throttled"), (8, "soft temp limit")) if th & b]
        past = [n for b, n in ((1, "under-voltage"), (2, "frequency capped"), (4, "throttled"), (8, "soft temp limit")) if th >> 16 & b]
        c["throttled"] = ", ".join(now_) + (" now" if now_ else "")
        c["throttledPast"] = ", ".join(past)
    except ValueError:
        c["throttled"], c["throttledPast"] = "", ""
    try:
        free, tot = d["disk"].split()
        c["disk"] = f"{gb(free)} free of {gb(tot)}"
        c["diskState"] = "bad" if int(free) < 2 * 1048576 else "warn" if int(free) < 5 * 1048576 else "good"
    except (KeyError, ValueError):
        c["disk"], c["diskState"] = "--", "off"
    try:
        c["uptime"] = dur(d["uptime"])
    except (KeyError, ValueError):
        c["uptime"] = "--"
    ssid, _, sig = d.get("wifi", "").rpartition(":")
    c["wifi"] = f"{ssid}, {sig} %" if ssid else "--"
    c["tag"] = d.get("pin") or d.get("tag") or ""
    rid = d.get("robot", "").split()
    c["robot"] = f"id {rid[0]}, /{rid[1]}" if len(rid) == 2 else ""
    c["fc"] = {"true": "on", "false": "off"}.get(d.get("fc", ""), "")
    c["hasKey"] = {"1": "yes", "0": "no"}.get(d.get("key", ""), "")
    cs = d["containers"]
    c["containers"] = cs
    # castor-update restarts only what changed, so components can carry different revisions
    revs = collections.Counter(x["rev"] for x in cs if x["rev"])
    c["rev"] = ", ".join(r for r, _ in revs.most_common())
    up = sum(x["state"] == "running" for x in cs)
    if d.get("docker") == "none":
        c["stack"], c["stackState"] = "No Docker", "off"
    elif not cs:
        c["stack"], c["stackState"] = "No CASTOR stack", "off"
    else:
        c["stack"] = f"{up} of {len(cs)} running"
        c["stackState"] = "good" if up == len(cs) else "warn" if up else "bad"
    g = d.get("gate", "").split()
    try:
        a = int(d["now"]) - int(g[1])
        fresh = a <= 5
        c["gate"] = f"{g[0]}, {' '.join(g[2:])}" + ("" if fresh else f" ({a} s old)")
        c["gateState"] = ("good" if g[0] == "allow" else "warn") if fresh else "off"
    except (KeyError, IndexError, ValueError):
        c["gate"], c["gateState"] = ("--", "off")
    dep = d.get("deploy", "").split()
    c["deploy"] = (dep[0][:16].replace("T", " ") + "  " + " ".join(x for x in dep[2:4])) if dep else "--"
    if c["stackState"] == "bad" or c["tempState"] == "bad":
        c["state"] = "bad"
    elif c["stackState"] == "warn" or c["diskState"] in ("warn", "bad") or c["tempState"] == "warn" or c["throttled"]:
        c["state"] = "warn"
    return c


ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
LEVEL = re.compile(r"\b(DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL)\b")
STAMP = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z)\s?")
INNER = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z?\s+")


def parse_log(line):
    """'<container> <docker timestamp> <text>' -> (stamp, short container, level, text) or None."""
    name, _, rest = line.rstrip("\n").partition(" ")
    if not name:
        return None
    rest = ANSI.sub("", rest)
    m = STAMP.match(rest)
    stamp = m.group(1) if m else ""
    text = rest[m.end():] if m else rest
    text = INNER.sub("", text, count=1)      # zenoh repeats its own timestamp
    lv = LEVEL.search(text[:120])
    level = lv.group(1).replace("WARNING", "WARN") if lv else ""
    return stamp, re.sub(r"^castor-|-\d+$", "", name), level, text


def order_key(stamp):
    """Docker trims trailing zeros of the nanoseconds; pad them so stamps sort as text."""
    if not stamp:
        return ""
    base, _, frac = stamp.rstrip("Z").partition(".")
    return f"{base}.{frac:0<9}"


def local_clock(stamp):
    """Docker's UTC stamp -> local HH:MM:SS (or '' if missing)."""
    try:
        return time.strftime("%H:%M:%S", time.localtime(calendar.timegm(time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S"))))
    except ValueError:
        return ""


class Follower:
    """One ssh per host following every stack container's log, each line prefixed with its
    container. The remote side stops when our stdin closes (read gets EOF, kill 0)."""

    def __init__(self, h, since, out):
        self.h, self.out = h, out
        parts = []
        for c, s in since.items():
            opt = f"--since {shlex.quote(s)}" if s else "--tail 100"
            parts.append(f"docker logs -f --timestamps {opt} {shlex.quote(c)} 2>&1 </dev/null | sed -u 's|^|{c} |' &")
        remote = " ".join(parts) + " read _; kill 0"
        self.p = subprocess.Popen(ssh_cmd(h, remote), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, bufsize=1, errors="replace")
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.p.stdout:
            self.out(self.h["name"], line)

    def alive(self):
        return self.p.poll() is None

    def stop(self):
        try:
            self.p.stdin.close()
            self.p.wait(3)
        except (OSError, subprocess.TimeoutExpired):
            self.p.kill()


class Fleet:
    def __init__(self, conn, hosts=None):
        self.conn, self.lock = conn, threading.Lock()
        self.hosts = hosts if hosts is not None else inventory()
        self.cards = {h["name"]: dict(h, state="off", status="Checking", containers=[]) for h in self.hosts}
        self.new_logs, self.last = [], {}          # last docker timestamp seen per (host, container)
        self.followers, self.sigs = {}, {}
        self.notes = {}                             # name -> (text, state, time) after an access attempt
        self.changed, self.stop = True, threading.Event()
        os.makedirs(LOGS, exist_ok=True)
        self.pub = ensure_key()
        f = subprocess.run(["ssh-keygen", "-lf", "-"], input=self.pub, capture_output=True, text=True).stdout.split() if self.pub else []
        self.key_info = f"{self.pub.split()[-1]}  {f[1]}" if len(f) > 1 else ""
        self.script = PROBE + key_check(self.pub)

    # ---- status
    def probe(self, h):
        t0 = time.monotonic()
        try:
            r = subprocess.run(ssh_cmd(h, self.script), capture_output=True, text=True, timeout=TIMEOUT, errors="replace")
            ok, out, err = r.returncode == 0, r.stdout, r.stderr
        except subprocess.TimeoutExpired:
            ok, out, err = False, "", "timed out"
        ms = int((time.monotonic() - t0) * 1000)
        if ok:
            d = parse_probe(out)
            card = dict(h, **summarize(h, d, ms), checked=time.time())
        else:
            state, text = ssh_error(err)
            card = dict(h, state=state, status=text, containers=[], checked=time.time(), needsPassword="Permission denied" in err)
            if state == "warn" and "not trusted" in text:
                card["fingerprint"] = self.fingerprint(h)
            d = None
        with self.lock:
            note = self.notes.get(h["name"])
            if note and time.time() - note[2] < 60:
                card["note"], card["noteState"] = note[0], note[1]
            self.cards[h["name"]] = card
            self.changed = True
        self.follow(h, d)

    def set_note(self, name, text, state):
        with self.lock:
            self.notes[name] = (text, state, time.time())
            if name in self.cards:
                self.cards[name] = dict(self.cards[name], note=text, noteState=state)
            self.changed = True

    def access(self, name, password=""):
        """Add the fleet key to a Pi: over the connection that already works (an agent key), or
        with the Pi's password (it reaches ssh only through SSH_ASKPASS and is not kept)."""
        h = next((x for x in self.hosts if x["name"] == name), None)
        if not h or not self.pub:
            return
        self.set_note(name, "Adding this laptop's key...", "warn")
        script = install_script(self.pub)
        if password:
            cmd = ["ssh", "-o", "BatchMode=no", "-o", "PubkeyAuthentication=no", "-o", "ControlPath=none",
                   "-o", "PreferredAuthentications=password,keyboard-interactive", "-o", "NumberOfPasswordPrompts=1"] + host_opts(h)
            cmd += [f"{h['user']}@{h['host']}", script]
            env = dict(os.environ, SSH_ASKPASS=askpass(), SSH_ASKPASS_REQUIRE="force", CASTOR_FLEET_PASSWORD=password)
        else:
            cmd, env = ssh_cmd(h, script), None
        try:
            r = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=25, errors="replace")
            ok, out, err = r.returncode == 0, r.stdout, r.stderr
        except subprocess.TimeoutExpired:
            ok, out, err = False, "", "timed out"
        if ok and ("added" in out or "present" in out):
            self.set_note(name, "This laptop's key is on the Pi", "good")
        elif "Permission denied" in err:
            self.set_note(name, "Wrong password" if password else "Login refused", "bad")
        elif "Host key verification failed" in err or "IDENTIFICATION HAS CHANGED" in err:
            self.set_note(name, "Trust the Pi's host key first", "bad")
        else:
            self.set_note(name, ssh_error(err)[1], "bad")
        self.probe(h)

    def poller(self, h, delay):
        self.stop.wait(delay)
        while not self.stop.is_set():
            self.probe(h)
            self.stop.wait(POLL)

    @staticmethod
    def fingerprint(h):
        try:
            k = subprocess.run(["ssh-keyscan", "-T", "4", "-t", "ed25519", h["host"]], capture_output=True, text=True, timeout=8).stdout
            f = subprocess.run(["ssh-keygen", "-lf", "-"], input=k, capture_output=True, text=True, timeout=4).stdout.split()
            return f[1] if len(f) > 1 else ""
        except (OSError, subprocess.TimeoutExpired):
            return ""

    def trust(self, name, fp):
        """Trust the host key the card showed (the fingerprint must still match)."""
        h = next((x for x in self.hosts if x["name"] == name), None)
        if not h:
            return
        k = subprocess.run(["ssh-keyscan", "-T", "4", "-t", "ed25519", h["host"]], capture_output=True, text=True, timeout=8).stdout
        f = subprocess.run(["ssh-keygen", "-lf", "-"], input=k, capture_output=True, text=True, timeout=4).stdout.split()
        if not k.strip() or len(f) < 2 or f[1] != fp:
            return
        line = k.strip().splitlines()[-1].split()
        os.makedirs(DIR, exist_ok=True)
        with open(KNOWN, "a") as fh:
            fh.write(f"{name} {line[1]} {line[2]}\n")
        threading.Thread(target=self.probe, args=(h,), daemon=True).start()

    # ---- logs
    def follow(self, h, d):
        """(Re)start the host's log follower when its set of containers changes or it died."""
        n = h["name"]
        sig = tuple((c["name"], c["created"], c["state"]) for c in d["containers"]) if d else None
        f = self.followers.get(n)
        if f and (sig != self.sigs.get(n) or not f.alive()):
            f.stop()
            self.followers.pop(n, None)
            f = None
        self.sigs[n] = sig
        if not f and sig:
            since = {c["name"]: self.last.get((n, c["name"]), "") for c in d["containers"]}
            self.followers[n] = Follower(h, since, self.on_line)

    def on_line(self, host, line):
        p = parse_log(line)
        if not p:
            return
        stamp, short, level, text = p
        full = line.split(" ", 1)[0]
        if stamp:
            k = order_key(stamp)
            if k <= order_key(self.last.get((host, full), "")):
                return                  # already seen: a restarted follower overlaps by its --since
            self.last[(host, full)] = stamp
        try:
            d = os.path.join(LOGS, host)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, time.strftime("%Y-%m-%d") + ".log"), "a") as fh:
                fh.write(f"{stamp} {short} {text}\n")
        except OSError:
            pass
        with self.lock:
            self.new_logs.append((host, order_key(stamp), local_clock(stamp), short, level, text))

    # ---- process loop
    def run(self):
        for i, h in enumerate(self.hosts):
            threading.Thread(target=self.poller, args=(h, i * 0.7), daemon=True).start()
        try:
            while True:
                if select.select([self.conn], [], [], 0.3)[0]:
                    try:
                        cmd = self.conn.recv()
                    except EOFError:
                        break
                    if cmd[0] == "quit":
                        break
                    if cmd[0] == "trust":
                        threading.Thread(target=self.trust, args=cmd[1:], daemon=True).start()
                    elif cmd[0] == "access":
                        threading.Thread(target=self.access, args=cmd[1:], daemon=True).start()
                with self.lock:
                    logs, self.new_logs = self.new_logs, []
                    cards = [dict(self.cards[h["name"]]) for h in self.hosts] if self.changed else None
                    self.changed = False
                if cards is not None or logs:
                    try:
                        self.conn.send({"hosts": cards, "logs": logs, "dir": DIR, "key": self.key_info})
                    except (OSError, BrokenPipeError):
                        break
        finally:
            self.stop.set()
            for f in list(self.followers.values()):
                f.stop()


def fleet_main(conn):
    Fleet(conn).run()
