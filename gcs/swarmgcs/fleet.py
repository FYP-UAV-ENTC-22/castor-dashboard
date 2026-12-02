"""Fleet process: watches every CASTOR Pi over SSH and follows its container logs.

Runs beside the link process (its own process, its own pipe to the window), so a slow or dead
SSH connection can never stall the window or the RTK corrections. Watching is read-only. A Pi is
changed only on a button press: adding this laptop's fleet key, writing the team's keys, setting
the Pi up (sudo, once: Docker, robot.yaml, folders, the boot unit) and deploying a release
(release.py) through the release's castor-update and its update gate on the Pi. The FC check
only listens: pi/fc-check opens the FC's serial port read-only.

Hosts come from fleet.json in the state folder, created on first use with the naming
convention: drone N is host droneN.local, user droneN, dashboard slot N; the payload is
payload.local, slot 4. Each host's container logs are kept in a ring for the window and
appended to <state>/fleet/logs/<name>/<date>.log.

The fleet key (<state>/fleet/ssh/id_ed25519, no passphrase, one per laptop) lets the dashboard
reach the Pis without the desktop's SSH agent, so it works the same in the container and on
any laptop. A Pi learns it once, over a connection that already works or with the Pi's
password, which goes straight to ssh through SSH_ASKPASS and is never stored.

Team keys (<state>/fleet/team_keys, authorized_keys lines) are the people and laptops allowed in
besides this one. "Write to Pis" puts them in a marked block of each Pi's authorized_keys and
leaves every other line alone. Until this laptop has its own list it starts from the blocks it
finds on the Pis, so a new laptop never wipes the others' keys.
"""
import calendar
import collections
import io
import json
import os
import re
import select
import shlex
import socket
import subprocess
import tarfile
import threading
import time

from . import release

STATE = os.environ.get("CASTOR_STATE_DIR") or os.path.expanduser("~/.castor")
DIR = os.path.join(STATE, "fleet")
INVENTORY = os.path.join(DIR, "fleet.json")
KNOWN = os.path.join(DIR, "known_hosts")       # host keys trusted from the dashboard
KEY = os.path.join(DIR, "ssh", "id_ed25519")   # the fleet key, once it exists
LOGS = os.path.join(DIR, "logs")
TEAM = os.path.join(DIR, "team_keys")
BEGIN, END = "# castor-dashboard team keys: begin", "# castor-dashboard team keys: end"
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


KEY_TYPE = re.compile(r"(ssh-(ed25519|rsa|dss)|ecdsa-sha2-nistp\d+|sk-(ssh-ed25519|ecdsa-sha2-nistp256)@openssh\.com)")


def key_id(line):
    """The key itself (its base64) in an authorized_keys line, "" if the line holds none."""
    p = line.split()
    return next((p[i + 1] for i, x in enumerate(p[:-1]) if KEY_TYPE.fullmatch(x)), "")


def check_key(text):
    """(line, fingerprint, problem) for a public key pasted into the window."""
    t = text.strip()
    if "PRIVATE KEY" in t:
        return "", "", "That is a private key: paste the line of the .pub file"
    lines = [x for x in t.splitlines() if x.strip()]
    if len(lines) != 1:
        return "", "", "Paste one public key line"
    try:
        r = subprocess.run(["ssh-keygen", "-lf", "-"], input=lines[0] + "\n", capture_output=True, text=True, timeout=5)
        f = r.stdout.split()
    except (OSError, subprocess.SubprocessError):
        return "", "", "ssh-keygen is missing"
    if r.returncode != 0 or len(f) < 2 or not key_id(lines[0]):
        return "", "", "Not an SSH public key"
    return lines[0].strip(), f[1], ""


def read_team(path=TEAM):
    """This laptop's team key lines, or None while it has no list of its own."""
    try:
        with open(path) as f:
            return [x.strip() for x in f if x.strip() and not x.startswith("#")]
    except FileNotFoundError:
        return None


def save_team(lines, path=TEAM):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w") as f:
        f.write("# Team keys the CASTOR dashboard writes to every Pi (Fleet page, Write to Pis).\n")
        f.writelines(x + "\n" for x in lines)
    os.replace(path + ".new", path)


def team_script(pub):
    """Replace the marked block of ~/.ssh/authorized_keys with the lines on stdin. Every other line
    stays, and this laptop's own key is kept outside the block, so a write never locks it out."""
    own = f"grep -qsF {shlex.quote(key_id(pub))} $t || printf '%s\\n' {shlex.quote(pub)} >> $t\n" if key_id(pub) else ""
    return ("umask 077; mkdir -p ~/.ssh && f=~/.ssh/authorized_keys && touch $f && t=$(mktemp ~/.ssh/.authorized_keys.XXXXXX) || exit 1\n"
            f"awk -v b={shlex.quote(BEGIN)} -v e={shlex.quote(END)} '$0 == b {{s = 1; next}} $0 == e {{s = 0; next}} !s' $f > $t || exit 1\n"
            f"{own}{{ echo {shlex.quote(BEGIN)}; cat; echo {shlex.quote(END)}; }} >> $t && chmod 600 $t && mv -f $t $f && echo team-written\n")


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
echo "model=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null)"
echo "release=$(sed -n 's/^CASTOR_RELEASE=//p' /var/lib/castor/current/release.env 2>/dev/null)"
echo "update=$(cat /var/lib/castor/update.status 2>/dev/null)"
echo "ready=$([ -w /var/lib/castor/releases ] && grep -qs /var/lib/castor/current /etc/systemd/system/castor-stack.service && echo 1 || echo 0)"
sed -n '/^# castor-dashboard team keys: begin$/,/^# castor-dashboard team keys: end$/p' ~/.ssh/authorized_keys 2>/dev/null | grep -v '^#' | sed 's/^/tk=/'
docker ps -a --filter label=com.docker.compose.project=castor --format '{{.Names}}|{{.State}}|{{.Status}}|{{.Image}}|{{.Label "org.opencontainers.image.revision"}}|{{.CreatedAt}}' 2>/dev/null | sed 's/^/c=/'
"""


def parse_probe(out):
    """PROBE's output -> dict; containers as a list of dicts (the one-shot zenoh-config dropped)."""
    d, cs, tk = {}, [], []
    for line in out.splitlines():
        k, _, v = line.partition("=")
        if k == "tk":
            if v.strip():
                tk.append(v.strip())
        elif k == "c":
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
    d["team"] = tk
    return d


def hardware(model):
    """robot.yaml's hardware value from /proc/device-tree/model ("" if not a Pi 4 or 5)."""
    m = re.match(r"Raspberry Pi ([45])\b", model or "")
    return f"rpi{m.group(1)}" if m else ""


def robot_yaml(h, hw):
    """robot.yaml for a host, from the naming convention (fleet.json may override id, namespace,
    team_size, team_index, fc). The FC link stays off unless fc: true: nothing talks to a flight
    controller until someone decides it should."""
    payload = h.get("role") == "payload"
    slot = h.get("slot") or 1
    rid = h.get("id", slot)
    ns = h.get("namespace", h["name"])
    size = h.get("team_size", 1 if payload else 3)
    idx = h.get("team_index", 0 if payload else slot - 1)
    fc = "true" if h.get("fc") else "false"
    role = "payload" if payload else "drone"
    return f"""# /etc/castor/robot.yaml: who this host is, written by the CASTOR dashboard's "Set up".
# Every CASTOR container mounts it read-only. `castor-config check` (in any CASTOR
# container) validates it; unknown keys are errors.

robot:
  id: {rid}                  # unique in the fleet, >= 1; should match the FC's MAV_SYS_ID
  namespace: {ns}
  hardware: {hw}

team:
  size: {size}                # agents the deployed policy was trained for
  index: {idx}               # this robot's slot, 0..size-1

ros:
  domain_id: 20

fc:
  enabled: {fc}         # true once the FC link is wanted
  transport: serial
  device: /dev/ttyAMA0
  baud: 921600
  udp_port: 8888
  px4_namespace: ""

mavlink:
  enabled: false
  device: ""
  baud: 921600
  gcs_endpoints:
    - 127.0.0.1:14550

uwb:
  enabled: false
  device: /dev/ttyACM0

zenoh:
  role: {role}
  connect: []
  listen_address: 0.0.0.0
  listen_port: 7447
  multicast_scouting: true
"""


def now_stamp():
    """Now as a docker-style UTC stamp, so dashboard lines sort with container lines."""
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t % 1 * 1e9):09d}Z"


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
        c["disk"] = f"{int(free) / 1048576:.1f} of {gb(tot)} free"
        c["diskState"] = "bad" if int(free) < 2 * 1048576 else "warn" if int(free) < 5 * 1048576 else "good"
    except (KeyError, ValueError):
        c["disk"], c["diskState"] = "--", "off"
    try:
        c["uptime"] = dur(d["uptime"])
    except (KeyError, ValueError):
        c["uptime"] = "--"
    ssid, _, sig = d.get("wifi", "").rpartition(":")
    c["wifi"] = f"{ssid}, {sig} %" if ssid else "--"
    c["release"] = d.get("release", "")
    c["tag"] = c["release"] or d.get("pin") or d.get("tag") or ""
    c["hardware"] = hardware(d.get("model", ""))
    c["ready"] = d.get("ready") == "1" and d.get("docker", "none") != "none"
    u = d.get("update", "").split()          # castor-update's status: running|ok|failed <release> <time> <phase>
    c["update"] = f"{u[0]} ({u[3] if len(u) > 3 else 'deploy'} of {u[1]})" if len(u) >= 2 else ""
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
        c["stack"], c["stackState"] = "No Docker, not set up", "off"
    elif not cs:
        c["stack"], c["stackState"] = "No CASTOR stack" + ("" if c["ready"] else ", not set up"), "off"
    else:
        c["stack"] = f"{up} of {len(cs)} running" + ("" if c["ready"] else ", old install")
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
    if dep and dep[2:3] and dep[2].startswith("release="):
        c["deploy"] = dep[0][:16].replace("T", " ") + "  release " + dep[2][8:]
    else:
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
        self.rels, self.changed_rels = [], True     # releases for the window
        self.deploy_note, self.changed_deploy = ("", ""), False
        self.busy = threading.Lock()                # one deploy at a time
        self.fcs = {}                               # name -> (FC check summary, state)
        self.team = read_team()                     # None until this laptop has its own list
        self.team_note, self.changed_team, self.fps = ("", ""), True, {}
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
            card = dict(h, **summarize(h, d, ms), checked=time.time(), teamLines=d["team"])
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
            if h["name"] in self.fcs:
                card["fcCheck"], card["fcCheckState"] = self.fcs[h["name"]]
            self.team_status(card)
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

    def host(self, name):
        return next((x for x in self.hosts if x["name"] == name), None)

    # ---- set up a Pi (sudo, once) and deploy releases; output goes into the host's log
    def setup(self, name, password, replace=False):
        """Copy setup, robot.yaml and castor-stack.service to the Pi and run setup with sudo.
        The password goes to sudo on stdin and is not kept."""
        h, c = self.host(name), self.cards.get(name, {})
        if not h:
            return
        hw = h.get("hardware") or c.get("hardware", "")
        if c.get("ms") is None:
            return self.set_note(name, "Set up needs the Pi online", "bad")
        if not hw:
            return self.set_note(name, "Not a Pi 4 or 5: give it \"hardware\" in fleet.json", "bad")
        self.set_note(name, "Setting up...", "warn")
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for fname, data, mode in (("robot.yaml", robot_yaml(h, hw).encode(), 0o644),
                                      ("castor-stack.service", open(os.path.join(release.PI, "castor-stack.service"), "rb").read(), 0o644),
                                      ("setup", open(os.path.join(release.PI, "setup"), "rb").read(), 0o755)):
                ti = tarfile.TarInfo(fname)
                ti.size, ti.mode, ti.mtime = len(data), mode, int(time.time())
                tar.addfile(ti, io.BytesIO(data))
        self.say(name, "setup", f"Set up {h['title']} ({hw}){', replacing robot.yaml' if replace else ''}")
        r = subprocess.run(ssh_cmd(h, 'd=$(mktemp -d) && tar -xzf - -C "$d" && echo "$d"'), input=buf.getvalue(),
                           capture_output=True, timeout=30)
        d = r.stdout.decode().strip()
        if r.returncode != 0 or not d.startswith("/"):
            self.say(name, "setup", "Could not copy the setup files: " + ssh_error(r.stderr.decode())[1], "ERROR")
            return self.set_note(name, "Set up failed: see the log", "bad")
        uart = h.get("role", "drone") == "drone" and hw == "rpi5"     # the FC's TELEM port on GPIO 14/15
        run = (f"sudo -S -p '' bash {d}/setup --user {shlex.quote(h['user'])} --dir {d}"
               f"{' --replace-robot' if replace else ''}{' --uart' if uart else ''} 2>&1; rc=$?; rm -rf {d}; echo setup-exit=$rc")
        p = subprocess.Popen(ssh_cmd(h, run), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, errors="replace")
        try:
            p.stdin.write(password + "\n")
            p.stdin.close()
        except OSError:
            pass
        rc, wrong, reboot = None, False, False
        for line in p.stdout:
            if line.startswith("setup-exit="):
                rc = int(line.split("=", 1)[1] or 1)
                continue
            wrong = wrong or "incorrect password" in line or "Sorry, try again" in line
            reboot = reboot or "reboot the Pi" in line
            self.say(name, "setup", line)
        p.wait()
        # The docker group applies to new logins only: close the shared connection.
        subprocess.run(["ssh", "-o", f"ControlPath={control_dir()}/%C", "-O", "exit", f"{h['user']}@{h['host']}"],
                       capture_output=True, timeout=10)
        if rc == 0 and reboot:
            self.set_note(name, "Set up done: reboot the Pi for the FC port", "warn")
        elif rc == 0:
            self.set_note(name, "Set up done", "good")
        else:
            self.set_note(name, "Wrong password" if wrong else "Set up failed: see the log", "bad")
        self.probe(h)

    # ---- FC check: listens on the FC's serial port, read-only (pi/fc-check)
    def set_fc(self, name, text, state):
        with self.lock:
            self.fcs[name] = (text, state)
            if name in self.cards:
                self.cards[name] = dict(self.cards[name], fcCheck=text, fcCheckState=state)
            self.changed = True

    def fc_check(self, name):
        h, c = self.host(name), self.cards.get(name, {})
        if not h:
            return
        if c.get("ms") is None:
            return self.set_fc(name, "Pi offline", "off")
        self.set_fc(name, "listening...", "warn")
        self.say(name, "fc", f"FC check on {h['title']}: listening on the FC port, read-only")
        try:
            with open(os.path.join(release.PI, "fc-check"), "rb") as f:
                r = subprocess.run(ssh_cmd(h, "python3 - --seconds 5"), input=f.read(), capture_output=True, timeout=60)
            out, err = r.stdout.decode(errors="replace"), r.stderr.decode(errors="replace")
        except subprocess.TimeoutExpired:
            out, err = "", "timed out"
        res = None
        for line in out.splitlines():
            if line.startswith("result="):
                try:
                    res = json.loads(line[7:])
                except ValueError:
                    pass
            elif line.strip():
                self.say(name, "fc", line, "WARN" if line.startswith(("warning", "note")) else "")
        if not res:
            self.say(name, "fc", "FC check did not finish: " + ((err.strip().splitlines() or ["no output"])[-1]), "ERROR")
            return self.set_fc(name, "check failed: see the log", "bad")
        self.set_fc(name, res.get("summary", "?"), res.get("state", "off"))

    # ---- team keys: one list on this laptop, written to a marked block on every Pi
    def team_lines(self):
        """This laptop's list; until it has one, every key found in the Pis' blocks."""
        if self.team is not None:
            return list(self.team)
        seen, out = set(), []
        for c in list(self.cards.values()):
            for line in c.get("teamLines", []):
                k = key_id(line)
                if k and k not in seen:
                    seen.add(k)
                    out.append(line)
        return out

    def team_status(self, card):
        """The card's "Team keys" row (caller holds the lock)."""
        if card.get("ms") is None:
            return
        have = {key_id(x) for x in card.get("teamLines", [])}
        want = {key_id(x) for x in self.team_lines()}
        if not have and not want:
            card["team"], card["teamState"] = "", ""
        elif have == want:
            card["team"], card["teamState"] = f"{len(want)}, up to date", "good"
        else:
            add, rem = len(want - have), len(have - want)
            card["team"] = ", ".join(x for x in (f"{add} to add" if add else "", f"{rem} to remove" if rem else "") if x)
            card["teamState"] = "warn"

    def team_view(self):
        """The list for the window: [{key, title, fp}]."""
        rows = []
        for line in self.team_lines():
            k = key_id(line)
            if k not in self.fps:
                f = subprocess.run(["ssh-keygen", "-lf", "-"], input=line + "\n", capture_output=True, text=True).stdout.split()
                self.fps[k] = f[1] if len(f) > 1 else ""
            comment = line.split(k, 1)[1].strip()
            rows.append({"key": k, "title": comment or self.fps[k][7:19], "fp": self.fps[k]})
        return rows

    def set_team(self, lines, text, state):
        with self.lock:
            if lines is not None:
                self.team = lines
                for c in self.cards.values():
                    self.team_status(c)
                self.changed = True
            self.team_note, self.changed_team = (text, state), True
        if lines is not None:
            try:
                save_team(lines)
            except OSError as e:
                self.set_team(None, f"Could not save the list: {e}", "bad")

    def team_add(self, text):
        line, fp, problem = check_key(text)
        if problem:
            return self.set_team(None, problem, "bad")
        lines = self.team_lines()
        if key_id(line) in {key_id(x) for x in lines}:
            return self.set_team(None, "That key is in the list already", "warn")
        self.set_team(lines + [line], f"Added {line.split(key_id(line), 1)[1].strip() or fp}: Write to Pis to apply it", "warn")

    def team_remove(self, kid):
        lines = self.team_lines()
        self.set_team([x for x in lines if key_id(x) != kid], "Removed: Write to Pis to apply it", "warn")

    def team_write(self):
        """Write the list to every Pi that answers; the others keep theirs until the next write."""
        lines = self.team_lines()
        hosts = [h for h in self.hosts if self.cards.get(h["name"], {}).get("ms") is not None]
        if not hosts:
            return self.set_team(None, "No Pi answers", "bad")
        self.set_team(None, f"Writing {len(lines)} keys...", "warn")
        res = {}

        def one(h):
            try:
                r = subprocess.run(ssh_cmd(h, team_script(self.pub)), input="".join(x + "\n" for x in lines),
                                   capture_output=True, text=True, timeout=25)
                res[h["name"]] = "team-written" in r.stdout
            except subprocess.TimeoutExpired:
                res[h["name"]] = False
            self.probe(h)
        ts = [threading.Thread(target=one, args=(h,)) for h in hosts]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        ok = [h["title"] for h in hosts if res.get(h["name"])]
        bad = [h["title"] for h in self.hosts if not res.get(h["name"])]
        if self.team is None:
            self.set_team(lines, "", "")        # the list this laptop adopted is its own from now on
        self.set_team(None, f"Written to {', '.join(ok) or 'no Pi'}" + (f"; not to {', '.join(bad)}" if bad else ""),
                      "good" if not bad else "warn")

    def set_deploy(self, text, state):
        with self.lock:
            self.deploy_note, self.changed_deploy = (text, state), True

    def releases(self, online=True):
        """Releases made here plus (online) the complete builds on the registry."""
        rows, err = {r["id"]: r for r in release.local()}, ""
        if online:
            try:
                for r in release.available():
                    rows.setdefault(r["id"], r)
            except (OSError, ValueError, KeyError) as e:
                err = f"Could not list releases online ({e.__class__.__name__}); showing the ones made here"
        lst = [{"id": r["id"], "rev": r["rev"], "title": r.get("title", ""), "date": r.get("date", ""),
                "made": os.path.exists(release.bundle_path(r["id"]))}
               for r in sorted(rows.values(), key=lambda r: r.get("date", ""), reverse=True)]
        with self.lock:
            self.rels, self.changed_rels = lst, True
        if err:
            self.set_deploy(err, "warn")

    def run_update(self, h, rid, path, pull_only):
        """Copy the release to the Pi (if not there) and run its castor-update there, detached
        (setsid), so a Wi-Fi drop does not stop it; its output is followed until it ends."""
        phase = "pull" if pull_only else "deploy"
        # The release is copied every time (a few KB): its scripts may be newer than the Pi's copy.
        remote = (f"d=/var/lib/castor/releases/{rid}; t=$(mktemp -d /var/lib/castor/releases/.new-XXXXXX) "
                  f"&& tar -xzmf - -C $t && rm -rf $d && mv -T $t/{rid} $d && rmdir $t || exit 3; "
                  f"log=/var/log/castor/update-$(date +%Y%m%d-%H%M%S)-{phase}.log; : > $log; "
                  f"nohup setsid $d/castor-update {'--pull ' if pull_only else ''}{rid} >> $log 2>&1 < /dev/null & pid=$!; "
                  f"tail -n +1 -f --pid=$pid $log; wait $pid; echo castor-update-exit=$?")
        rc = None
        with open(path, "rb") as f:
            p = subprocess.Popen(ssh_cmd(h, remote), stdin=f, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, errors="replace")
            for line in p.stdout:
                if line.startswith("castor-update-exit="):
                    rc = int(line.split("=", 1)[1] or 1)
                    continue
                self.say(h["name"], "deploy", line)
            p.wait()
        if rc is None:
            self.say(h["name"], "deploy", "Could not copy the release to the Pi" if p.returncode == 3 else
                     "Connection lost: castor-update goes on on the Pi; the card shows how it ended", "ERROR")
        return rc == 0

    def deploy(self, names, rid):
        """All or nothing at the start: every chosen Pi must be online, set up and (if its stack
        runs) allow updates; every Pi pulls first, and only if all pulls succeed do they restart."""
        hosts = [h for h in self.hosts if h["name"] in names]
        if not hosts or self.busy.locked():
            return
        with self.busy:
            path = release.bundle_path(rid)
            if not os.path.exists(path):
                r = next((x for x in self.rels if x["id"] == rid), None)
                if not r:
                    return self.set_deploy(f"Unknown release {rid}", "bad")
                self.set_deploy(f"Making release {rid}...", "warn")
                try:
                    release.make(r["rev"], r.get("title", ""), r.get("date", ""))
                except (OSError, ValueError, KeyError) as e:
                    return self.set_deploy(f"Could not make release {rid}: {e}", "bad")
                self.releases(online=False)
            try:
                release.repack(rid)             # this dashboard's current Pi scripts
            except (OSError, KeyError, tarfile.TarError) as e:
                return self.set_deploy(f"Release {rid} is unreadable: {e}", "bad")
            bad = []
            for h in hosts:
                c = self.cards.get(h["name"], {})
                if h.get("role") == "payload":
                    bad.append(f"{h['title']} has no stack of its own yet (the drone stack would run the policy there)")
                elif c.get("ms") is None:
                    bad.append(f"{h['title']} is offline")
                elif not c.get("ready"):
                    bad.append(f"{h['title']} is not set up")
                elif any(x["state"] == "running" for x in c.get("containers", [])) and c.get("gateState") != "good":
                    bad.append(f"{h['title']}'s update gate does not allow it")
            if bad:
                return self.set_deploy("Not deployed: " + "; ".join(bad), "bad")
            who = ", ".join(h["title"] for h in hosts)
            for phase, pull in (("Pulling", True), ("Restarting", False)):
                self.set_deploy(f"{phase} release {rid} on {who}...", "warn")
                res = {}
                ts = [threading.Thread(target=lambda h=h: res.__setitem__(h["name"], self.run_update(h, rid, path, pull)))
                      for h in hosts]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
                failed = [h["title"] for h in hosts if not res.get(h["name"])]
                if failed and pull:
                    return self.set_deploy(f"Pull failed on {', '.join(failed)}: nothing was restarted (see its log)", "bad")
                if failed:
                    return self.set_deploy(f"Deploy failed on {', '.join(failed)} (see its log)", "bad")
            self.set_deploy(f"Release {rid} deployed on {who}", "good")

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
        self.emit(host, stamp, short, level, text)

    def emit(self, host, stamp, short, level, text):
        """One log line: to the host's file and to the window."""
        try:
            d = os.path.join(LOGS, host)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, time.strftime("%Y-%m-%d") + ".log"), "a") as fh:
                fh.write(f"{stamp} {short} {text}\n")
        except OSError:
            pass
        with self.lock:
            self.new_logs.append((host, order_key(stamp), local_clock(stamp), short, level, text))

    def say(self, host, src, text, level=""):
        """A line from the dashboard's own work on a host (setup, deploy) into its log."""
        text = ANSI.sub("", text.rstrip("\n"))
        if not level:
            lv = LEVEL.search(text[:120])
            level = lv.group(1).replace("WARNING", "WARN") if lv else ""
            if re.match(r"(castor-update|setup|sudo|tar|mv):", text) or "incorrect password" in text:
                level = "ERROR"
        self.emit(host, now_stamp(), src, level, text)

    # ---- process loop
    def run(self):
        for i, h in enumerate(self.hosts):
            threading.Thread(target=self.poller, args=(h, i * 0.7), daemon=True).start()
        self.releases(online=False)
        threading.Thread(target=self.releases, daemon=True).start()
        actions = {"trust": self.trust, "access": self.access, "setup": self.setup, "deploy": self.deploy, "releases": self.releases,
                   "fc": self.fc_check, "team_add": self.team_add, "team_remove": self.team_remove, "team_write": self.team_write}
        try:
            while True:
                if select.select([self.conn], [], [], 0.3)[0]:
                    try:
                        cmd = self.conn.recv()
                    except EOFError:
                        break
                    if cmd[0] == "quit":
                        break
                    if cmd[0] in actions:
                        threading.Thread(target=actions[cmd[0]], args=cmd[1:], daemon=True).start()
                with self.lock:
                    logs, self.new_logs = self.new_logs, []
                    cards = [dict(self.cards[h["name"]]) for h in self.hosts] if self.changed else None
                    rels = list(self.rels) if self.changed_rels else None
                    dep = self.deploy_note if self.changed_deploy else None
                    team = cards is not None or self.changed_team
                    note = self.team_note
                    self.changed = self.changed_rels = self.changed_deploy = self.changed_team = False
                # the key list follows the cards: until this laptop has its own, it comes from the Pis
                team = {"keys": self.team_view(), "note": note, "own": self.team is not None} if team else None
                if cards is not None or logs or rels is not None or dep is not None or team is not None:
                    try:
                        self.conn.send({"hosts": cards, "logs": logs, "dir": DIR, "key": self.key_info,
                                        "releases": rels, "deploy": dep, "team": team})
                    except (OSError, BrokenPipeError):
                        break
        finally:
            self.stop.set()
            for f in list(self.followers.values()):
                f.stop()


def fleet_main(conn):
    Fleet(conn).run()
