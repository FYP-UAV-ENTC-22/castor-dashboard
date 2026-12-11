"""Fleet process: watches every CASTOR Pi over SSH and follows its container logs.

Runs beside the link process (its own process, its own pipe to the window), so a slow or dead
SSH connection can never stall the window or the RTK corrections. Watching is read-only. A Pi is
changed only on a button press: adding this laptop's fleet key, writing the team's keys, setting
the Pi up (sudo, once: Docker, robot.yaml, folders, the boot unit), deploying a release
(release.py) or switching one component's version through the release's castor-update and its
update gate on the Pi, deleting a stored image, and restarting or shutting down the Pi (never while
its update gate says the drone may be armed). The FC check only listens: pi/fc-check opens
the FC's serial port read-only.

Release images are downloaded from GHCR once, to this laptop (store.py), and every Pi copies them
from here over the same SSH it is watched with: a Pi needs no internet for a deploy.

A Pi that answers is probed every POLL seconds. One that does not (after TRIES tries, if it was
connected) is left alone until Connect or Refresh is pressed.

What the team shares is in the checkout, tracked by git: castor-dashboard/fleet/ (CONF) holds
fleet.json (the Pis), team_keys (public keys) and known_hosts (the Pis' public host keys). The
window's Add, Edit and Remove write fleet.json; commit it to share it. Naming convention: drone N
is host droneN.local, user droneN, dashboard slot N. The payload has no Pi: its ESP32 is on the
Control page (lora.py). What belongs to this laptop stays in the state folder: the fleet key's
private half, and the container logs (a ring for the window, appended to
<state>/fleet/logs/<name>/<date>.log).

The fleet key (<state>/fleet/ssh/id_ed25519, no passphrase, one per laptop) lets the dashboard
reach the Pis without the desktop's SSH agent, so it works the same in the container and on
any laptop. A Pi learns it once, over a connection that already works or with the Pi's
password, which goes straight to ssh through SSH_ASKPASS and is never stored.

Team keys (fleet/team_keys, authorized_keys lines) are the people and laptops allowed in besides
this one. "Write to Pis" puts them in a marked block of each Pi's authorized_keys and leaves every
other line alone. Until there is a list it starts from the blocks found on the Pis, so a new
laptop never wipes the others' keys.
"""
import calendar
import io
import json
import os
import random
import re
import select
import shlex
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time

from . import net, release, store

STATE = os.environ.get("CASTOR_STATE_DIR") or os.path.expanduser("~/.castor")
DIR = os.path.join(STATE, "fleet")             # this laptop's own: never in git
KEY = os.path.join(DIR, "ssh", "id_ed25519")   # the fleet key, once it exists
LOGS = os.path.join(DIR, "logs")


def conf_dir():
    """The checkout's fleet/ folder: handed in by the launcher, or next to this source tree."""
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "fleet")
    return os.environ.get("CASTOR_FLEET_DIR") or (os.path.normpath(d) if os.path.isdir(d) else DIR)


CONF = conf_dir()                              # what the team shares, tracked by git
INVENTORY = os.path.join(CONF, "fleet.json")
KNOWN = os.path.join(CONF, "known_hosts")      # host keys trusted from the dashboard
TEAM = os.path.join(CONF, "team_keys")
BEGIN, END = "# castor-dashboard team keys: begin", "# castor-dashboard team keys: end"
POLL = 5.0          # s between status probes of a connected host
SAVED = 20.0        # s between asks for the saved Wi-Fi profiles: the list almost never changes
TRIES = 3           # failed probes in a row before a connected host counts as gone
TIMEOUT = 12.0      # s before a probe counts as no answer
PULLS = 6           # tries to copy a release's images to a Pi over a connection that breaks
GONE = 300.0        # s a Pi may be away from the network in the middle of that
BACK = 240.0        # s a Pi gets to come back after a restart
RING = 5000         # log lines kept per host in memory
VIA = ""            # the network interface that reaches the Pis; "": the kernel's routes decide

DEFAULT = [{"name": f"drone{i}", "slot": i, "role": "drone"} for i in (1, 2, 3)]
COMPONENTS = release.COMPONENTS + ("zenoh-bridge",)
ROLES = ("drone", "test")
PAYLOAD = 4         # the MAV_SYS_ID of the payload's flight controller, which has no Pi: no Pi takes it (team.py sets it)
TEAM_IDS = (1, 2, 3)    # the drones' MAV_SYS_IDs in the team's order (team.py sets it): robot.yaml's team part


def normalize(h):
    """Fill the convention: host <name>.local, user <name>, title "Drone N"."""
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
            save_inventory(hosts, path)
        except OSError:
            pass
    return [normalize(h) for h in hosts if isinstance(h, dict) and h.get("name")]


def save_inventory(hosts, path=INVENTORY):
    """Write fleet.json: one host per line, without what normalize() fills in again."""
    rows = []
    for h in hosts:
        d = {"name": h["name"], "role": h.get("role", "drone"), "slot": h.get("slot", 0)}
        conv = normalize(d)
        d.update((k, v) for k, v in h.items() if v != conv.get(k))
        rows.append("  " + json.dumps(d, ensure_ascii=False))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w") as f:
        f.write('{"hosts": [\n' + ",\n".join(rows) + "\n]}\n")
    os.replace(path + ".new", path)


def check_host(new, hosts, old=""):
    """(host, problem) for the Add and Edit form: name, role, slot, host, user, title (text).
    What the form leaves empty follows the convention; fields it does not show are kept."""
    d = {k: str(new.get(k, "")).strip() for k in ("name", "role", "slot", "host", "user", "title")}
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", d["name"]):
        return None, "Name: small letters, digits and - (like drone4)"
    if d["name"] != old and any(h["name"] == d["name"] for h in hosts):
        return None, f"{d['name']} is in the list already"
    if d["role"] not in ROLES:
        return None, "Role: " + ", ".join(ROLES)
    if not re.fullmatch(r"[1-9]\d?", d["slot"]):
        return None, "Number: 1 to 99, the flight controller's MAV_SYS_ID"
    if int(d["slot"]) == PAYLOAD:
        return None, f"Number {PAYLOAD} is the payload's flight controller"
    if any(h["name"] != old and h.get("slot") == int(d["slot"]) for h in hosts):
        return None, f"Number {d['slot']} is taken"
    if d["host"] and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", d["host"]):
        return None, "Address: a host name or an IPv4 address"
    if d["user"] and not re.fullmatch(r"[a-z_][a-z0-9_-]*", d["user"]):
        return None, "User: a Linux user name"
    before = next((h for h in hosts if h["name"] == old), {})
    keep = {k: v for k, v in before.items() if k not in d}
    return normalize(dict(keep, **dict({k: v for k, v in d.items() if v}, slot=int(d["slot"])))), ""


def control_dir():
    d = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "castor-ssh")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def control_path():
    """One shared connection per Pi and interface."""
    return f"ControlPath={control_dir()}/{VIA}{'-' if VIA else ''}%C"


def via_opts():
    """ssh through the chosen interface only (via.py), if one is chosen."""
    if not VIA:
        return []
    cmd = [sys.executable, "-IS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "via.py"), VIA]
    return ["-o", f"ProxyCommand={shlex.join(cmd)} %h %p", "-o", "ProxyUseFdpass=yes"]


def host_opts(h):
    """The host key checked under the host's name (HostKeyAlias), so a new address on a new
    network needs nothing; through the chosen interface."""
    return via_opts() + ["-o", "ConnectTimeout=6", "-o", f"HostKeyAlias={h['name']}", "-o", "StrictHostKeyChecking=yes",
            "-o", f"UserKnownHostsFile={KNOWN} ~/.ssh/known_hosts", "-o", "LogLevel=ERROR"]


def ssh_cmd(h, remote, forward=None):
    """ssh with keys only (the fleet key, then the agent's) and one shared connection per host
    (ControlMaster). forward: (port on the Pi, port here) opens this laptop's port to the Pi's
    own 127.0.0.1 for as long as the command runs, over a connection of its own."""
    if forward:     # patient: the images this connection carries may hold its keepalives up
        o = ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=4", "-o", "ControlPath=none",
             "-o", "ExitOnForwardFailure=yes", "-R", f"127.0.0.1:{forward[0]}:127.0.0.1:{forward[1]}"] + host_opts(h)
    else:
        o = ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2",
             "-o", "ControlMaster=auto", "-o", control_path(), "-o", "ControlPersist=60"] + host_opts(h)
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


def power_rule(user):
    """The sudo rule that lets the Pi's login restart it and shut it down without a password, and nothing
    else. Set up installs it, or the first restart that had to ask for the password."""
    return f"# Written by the CASTOR dashboard: its Restart and Shut down.\n{user} ALL=(root) NOPASSWD: /usr/bin/systemctl reboot, /usr/bin/systemctl poweroff\n"


POWER = "/etc/sudoers.d/zz-castor-power"        # zz: for sudo the last rule that fits counts


def power_script(what, user, password):
    """Restart (reboot) or shut down (poweroff) a Pi, unless its update gate says no at this moment.
    With a password (the first line on stdin) also install the rule, so it is not asked for again."""
    do = f"/usr/bin/systemctl {what}"
    # a name with a dot is ignored by sudo until it is checked and renamed
    root = (f"umask 337; t={POWER}.new; printf %s {shlex.quote(power_rule(user))} > $t && visudo -cqf $t && mv -f $t {POWER} || rm -f $t; {do}")
    return ("set -- $(cat /run/castor/update_gate 2>/dev/null)\n"
            'case "$2" in ""|*[!0-9]*) ;; *) [ $(($(date +%s) - $2)) -gt 5 ] || [ "$1" = allow ] || { echo "gate=$*"; exit 9; } ;; esac\n'
            "echo boot=$(cat /proc/sys/kernel/random/boot_id)\n"
            + (f"sudo -S -p '' sh -c {shlex.quote(root)}" if password else f"sudo -n {do}") + " && echo power-ok\n")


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
    """The team key lines, or None while there is no list."""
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


def save_known(name, key, path=KNOWN):
    """The one host key trusted for a name, in known_hosts form."""
    try:
        with open(path) as f:
            lines = [x for x in f.read().splitlines() if x.split()[:1] != [name]]
    except FileNotFoundError:
        lines = []
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w") as f:
        f.write("".join(x + "\n" for x in lines + [f"{name} {key}"]))
    os.replace(path + ".new", path)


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
        return "bad", "Host key changed"
    if "Host key verification failed" in e or "host key is known" in e:
        return "warn", "Host key not trusted yet"
    if "Permission denied" in e:
        return "bad", "Login refused (no key accepted)"
    if "Could not resolve" in e:
        return "off", "Not found on the network"
    if "proxy dialer" in e:             # via.py failed; what it said is lost when ssh shares the connection
        return "off", "No answer" if net.address(VIA) else f"{VIA} is not connected"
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
echo "robot=$(grep -sE '^  (id|namespace):' /etc/castor/robot.yaml | awk '{print $2}' | tr '\n' ' ')"
echo "fc=$(awk '/^fc:/{f=1} f&&/^  enabled:/{print $2; exit}' /etc/castor/robot.yaml 2>/dev/null)"
echo "gate=$(cat /run/castor/update_gate 2>/dev/null)"
echo "deploy=$(tail -n 1 /var/log/castor/deployments.log 2>/dev/null)"
echo "docker=$(docker info --format '{{.ServerVersion}}' 2>/dev/null || echo none)"
echo "model=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null)"
echo "update=$(cat /var/lib/castor/update.status 2>/dev/null)"
echo "ready=$([ -w /var/lib/castor/releases ] && grep -qs /var/lib/castor/current /etc/systemd/system/castor-stack.service && echo 1 || echo 0)"
sed -n '/^# castor-dashboard team keys: begin$/,/^# castor-dashboard team keys: end$/p' ~/.ssh/authorized_keys 2>/dev/null | grep -v '^#' | sed 's/^/tk=/'
echo "meta=$(tr -d '\n' < /var/lib/castor/current/release.json 2>/dev/null)"
docker ps -a --no-trunc --filter label=com.docker.compose.project=castor --format '{{.Names}}|{{.State}}|{{.Status}}|{{.Image}}|{{.Label "org.opencontainers.image.revision"}}|{{.CreatedAt}}|{{.Label "org.opencontainers.image.version"}}|{{.Label "org.castor.interfaces"}}' 2>/dev/null | sed 's/^/c=/'
docker ps -aq --filter label=com.docker.compose.project=castor 2>/dev/null | xargs -r docker inspect --format 'ci={{.Name}}|{{.Config.Image}}' 2>/dev/null
docker image ls --no-trunc --format '{{.ID}} {{.Repository}}' 2>/dev/null | awk '$2 ~ /\/castor-/ {print $1}' | sort -u | xargs -r docker image inspect --format 'i={{.Id}}|{{range .RepoDigests}}{{.}} {{end}}|{{.Size}}|{{index .Config.Labels "org.opencontainers.image.version"}}|{{index .Config.Labels "org.opencontainers.image.revision"}}|{{index .Config.Labels "org.castor.interfaces"}}' 2>/dev/null
"""


def parse_probe(out):
    """PROBE's output -> dict; containers as a list of dicts (the one-shot zenoh-config dropped),
    stored images as {component: [...]}, the deployed release's metadata as "release"."""
    d, cs, tk, imgs, names = {}, [], [], {}, {}
    for line in out.splitlines():
        k, _, v = line.partition("=")
        if k == "tk":
            if v.strip():
                tk.append(v.strip())
        elif k == "c":
            p = (v.split("|") + [""] * 8)[:8]
            short = re.sub(r"^castor-|-\d+$", "", p[0])
            if short == "zenoh-config":
                continue
            cs.append({"name": p[0], "short": short, "state": p[1], "status": p[2], "image": p[3],
                       "rev": p[4][:12], "created": p[5], "version": release.number(p[6]), "interfaces": p[7]})
        elif k == "ci":                     # docker ps shows an id where the image is known by a tag
            n, _, image = v.strip().lstrip("/").partition("|")
            names[n] = image
        elif k == "i":
            p = (v.replace("<no value>", "").split("|") + [""] * 6)[:6]       # docker's word for a missing label
            m = re.search(r"/castor-([a-z]+)@(sha256:[0-9a-f]{64})", p[1])
            if m and m.group(1) in release.COMPONENTS:
                imgs.setdefault(m.group(1), []).append({"id": p[0], "digest": m.group(2), "size": int(p[2] or 0),
                                                        "version": release.number(p[3]), "built_from": p[4][:12], "interfaces": p[5]})
        elif k:
            d[k] = v.strip()
    order = {c: i for i, c in enumerate(COMPONENTS)}
    d["containers"] = sorted(cs, key=lambda c: order.get(c["short"], 99))
    d["team"], d["images"] = tk, imgs
    try:
        d["meta"] = json.loads(d.get("meta") or "{}")
    except ValueError:
        d["meta"] = {}
    for c in cs:                            # the zenoh bridge has no version label: the release knows it
        c["image"] = names.get(c["name"]) or c["image"]
        repo, _, digest = c["image"].rpartition("/")[2].partition("@")
        known = (d["meta"].get("images") or {}).get(repo) or {}
        if not c["version"] and digest and known.get("digest") == digest:
            c["version"] = release.number(known.get("version"))
    return d


def hardware(model):
    """robot.yaml's hardware value from /proc/device-tree/model ("" if not a Pi 4 or 5)."""
    m = re.match(r"Raspberry Pi ([45])\b", model or "")
    return f"rpi{m.group(1)}" if m else ""


def robot_yaml(h, hw):
    """robot.yaml for a host, from the naming convention (fleet.json may override id, namespace,
    team_size, team_index, fc, control). The FC link stays off unless fc: true: nothing talks to a flight
    controller until someone decides it should. control: true (with fc) lets the Pi fly the drone
    (setpoints and mode commands, e.g. the Control page's RAPTOR switch); the line is only written
    then, so a Pi on a release from before fc.control (castor-main PR #17) still reads the file."""
    slot = h.get("slot") or 1
    rid = h.get("id", slot)
    ns = h.get("namespace", h["name"])
    # The team part from the setup (team.py): its size, and this drone's place among its IDs
    size = h.get("team_size", len(TEAM_IDS))
    idx = h.get("team_index", TEAM_IDS.index(slot) if slot in TEAM_IDS else slot - 1)
    fc = "true" if h.get("fc") else "false"
    control = "\n  control: true          # the Pi may fly the drone (setpoints + mode commands to PX4)" if h.get("fc") and h.get("control") else ""
    # the name Set up gives the UART on GPIO 14/15 of a Pi 5 drone (its --uart condition)
    dev = "/dev/castor-fc" if h.get("role", "drone") == "drone" and hw == "rpi5" else "/dev/ttyAMA0"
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
  device: {dev}
  baud: 921600
  udp_port: 8888
  px4_namespace: ""{control}

mavlink:
  enabled: false
  device: ""
  baud: 921600
  gcs_endpoints:
    - 127.0.0.1:14550

zenoh:
  role: drone
  connect: []
  listen_address: 0.0.0.0
  listen_port: 7447
  multicast_scouting: true
"""


def local_date(iso):
    """GitHub's UTC date as local "2 Dec 14:10"."""
    try:
        t = time.localtime(calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S")))
        return f"{t.tm_mday} " + time.strftime("%b %H:%M", t)
    except ValueError:
        return ""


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
    sig = d.get("wifi", "").rpartition(":")[2]       # the network's name says nothing: it is the one we reach it on
    c["wifi"] = f"{sig} %" if sig else "--"
    c["wifiState"] = "warn" if sig.isdigit() and int(sig) < 40 else ""
    c["hardware"] = hardware(d.get("model", ""))
    c["ready"] = d.get("ready") == "1" and d.get("docker", "none") != "none"
    u = d.get("update", "").split()          # castor-update's status: running|ok|failed <release> <time> <phase>
    c["update"] = {"running": "running", "failed": "failed"}.get(u[0], "") if len(u) >= 2 else ""
    if c["update"]:
        c["update"] += " (pulling)" if u[3:] == ["pull"] else " (restarting)"
    rid = d.get("robot", "").split()
    c["robot"] = f"id {rid[0]}, /{rid[1]}" if len(rid) == 2 else ""
    c["fc"] = {"true": "on", "false": "off"}.get(d.get("fc", ""), "")
    c["hasKey"] = {"1": "yes", "0": "no"}.get(d.get("key", ""), "")
    cs = d["containers"]
    c["containers"] = cs
    c["images"] = d["images"]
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
    c["deploy"] = d.get("deploy", "")[:16].replace("T", " ") or "--"
    if c["stackState"] == "bad" or c["tempState"] == "bad":
        c["state"] = "bad"
    elif c["stackState"] == "warn" or c["diskState"] in ("warn", "bad") or c["tempState"] == "warn" or c["throttled"]:
        c["state"] = "warn"
    return c


def parts(card, offered):
    """The component table of a Pi's own view: for every component what runs, the versions to
    switch to (offered by the registry, or stored on the Pi) and the stored images not in use.
    A version built with other ROS messages than its neighbours is named but cannot be chosen:
    the containers would no longer understand each other."""
    cs = {c["short"]: c for c in card.get("containers", [])}
    out = []
    for comp in COMPONENTS:
        c = cs.get(comp)
        if not c:
            continue
        others = {x["interfaces"] for k, x in cs.items() if k in release.COMPONENTS and k != comp}
        digest = c["image"].partition("@")[2]
        stored = card.get("images", {}).get(comp, [])
        here = {i["digest"] for i in stored}
        rows = {}
        for i in list(offered.get(comp, [])) + stored:
            if i.get("version"):
                rows.setdefault(i["version"], i)
        choices = []
        for v in sorted(rows, key=release.order, reverse=True):
            i = rows[v]
            if i["digest"] == digest or v == c["version"]:
                continue
            ok = bool(i.get("interfaces")) and others == {i["interfaces"]}
            choices.append({"value": v, "ok": ok, "text": v + (", on the Pi" if i["digest"] in here else ", on this laptop" if i.get("laptop") else "")
                                                        + ("" if ok else ", other messages")})
        out.append({"name": comp, "state": c["state"], "status": c["status"], "version": c["version"], "switchable": comp in release.COMPONENTS,
                    "choices": choices, "stored": [{"id": i["id"], "version": i["version"] or "no version", "size": f"{i['size'] / 1e6:.0f} MB"}
                                                   for i in stored if i["digest"] != digest]})
    return out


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
        self.cards = {h["name"]: dict(h, state="off", status="Connecting", containers=[]) for h in self.hosts}
        self.wake = {h["name"]: threading.Event() for h in self.hosts}      # set: probe now (Connect, Refresh)
        self.net_note = ("", "")        # what the Wi-Fi button is doing, or why it failed
        self.saved, self.saved_at = [], 0.0        # the saved Wi-Fi profiles, for the two dropdowns
        self.wifi, self.changed_wifi = dict(net.NONE, chosen=VIA, all=[], saved=[], note="", noteState=""), True
        self.new_logs, self.last = [], {}          # last docker timestamp seen per (host, container)
        self.followers, self.sigs = {}, {}
        self.notes = {}                             # name -> (text, state, time) after an access attempt
        self.rels, self.changed_rels = [], True     # releases for the window
        self.found = []                             # the ones the registry offered last
        self.offered = {}                           # component -> its versions on the registry, newest first
        self.deploy_note, self.changed_deploy = ("", ""), False
        self.busy = threading.Lock()                # one deploy or download at a time
        self.store, self.server = store.Store(), None       # the images on this laptop, and the registry the Pis see
        self.fcs = {}                               # name -> (FC check summary, state)
        self.asks = {}                              # name -> reboot | poweroff that waits for the Pi's password
        self.down = {}                              # name -> what is said while it does not answer after a shutdown or restart
        self.team = read_team()                     # None while there is no fleet/team_keys
        self.team_note, self.changed_team, self.fps = ("", ""), True, {}
        self.changed, self.stop = True, threading.Event()
        os.makedirs(LOGS, exist_ok=True)
        self.pub = ensure_key()
        f = subprocess.run(["ssh-keygen", "-lf", "-"], input=self.pub, capture_output=True, text=True).stdout.split() if self.pub else []
        self.key_info = f"{self.pub.split()[-1]}  {f[1]}" if len(f) > 1 else ""
        self.script = PROBE + key_check(self.pub)

    # ---- status
    def probe(self, h, last=True):
        """One status probe. True if the Pi answered; if not and it is not the last try, the card
        keeps what it showed and says so."""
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
        elif not last:
            with self.lock:
                if h["name"] in self.cards:
                    self.cards[h["name"]] = dict(self.cards[h["name"]], state="warn", status="No answer, trying again")
                    self.changed = True
            return False
        else:
            state, text = ssh_error(err)
            if state == "off" and h["name"] in self.down:
                text = self.down[h["name"]]
            card = dict(h, state=state, status=text, containers=[], checked=time.time(), needsPassword="Permission denied" in err)
            if text.startswith("Host key"):
                card["fingerprint"], card["keyChanged"] = self.print_of(self.host_key(h)), state == "bad"
            d = None
        with self.lock:
            if self.host(h["name"]) is not h:
                return False                    # edited or removed while the probe ran
            note = self.notes.get(h["name"])
            if note and (time.time() - note[2] < 60 or note[0].endswith("...")):
                card["note"], card["noteState"] = note[0], note[1]
            if h["name"] in self.fcs:
                card["fcCheck"], card["fcCheckState"] = self.fcs[h["name"]]
            self.team_status(card)
            if ok and self.down.get(h["name"], "").startswith("Shut down"):
                self.down.pop(h["name"])            # somebody started it again
            if h["name"] in self.asks:
                card["powerAsk"] = self.asks[h["name"]]
            self.cards[h["name"]] = card
            self.changed = True
        self.follow(h, d)
        return ok

    def connect(self, name=""):
        """Probe a Pi now, or every Pi (""): Connect, Refresh, and after work on a Pi."""
        with self.lock:
            for n, w in self.wake.items():
                if name in ("", n):
                    if self.cards[n].get("ms") is None:
                        self.cards[n] = dict(self.cards[n], state="off", status="Connecting")
                    w.set()
            self.changed = True

    # ---- the list of Pis (fleet.json)
    def save_host(self, form, old=""):
        """Add a Pi, or change the one called old (form: see check_host, which the window has run)."""
        new, problem = check_host(form, self.hosts, old)
        if problem:
            return self.set_deploy(problem, "bad")
        self.set_hosts([new if h["name"] == old else h for h in self.hosts] + ([] if old else [new]), [old] if old else [])
        self.start(new)

    def remove_host(self, name):
        """Take a Pi off the list. Nothing on the Pi changes."""
        self.set_hosts([h for h in self.hosts if h["name"] != name], [name])

    def set_hosts(self, hosts, gone):
        try:
            save_inventory(hosts, INVENTORY)
        except OSError as e:
            self.set_deploy(f"Could not save fleet.json: {e.strerror}", "bad")
        with self.lock:
            self.hosts = hosts
            for n in gone:
                self.cards.pop(n, None)
                w = self.wake.pop(n, None)
                if w:
                    w.set()
                f = self.followers.pop(n, None)
                if f:
                    threading.Thread(target=f.stop, daemon=True).start()
            for h in hosts:
                self.cards.setdefault(h["name"], dict(h, state="off", status="Connecting", containers=[]))
                self.wake.setdefault(h["name"], threading.Event())
            self.changed = True

    def start(self, h, delay=0.0):
        threading.Thread(target=self.poller, args=(h, delay), daemon=True).start()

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
        self.connect(name)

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
                                      ("castor-power", power_rule(h["user"]).encode(), 0o440),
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
               f"{' --replace-robot' if replace else ''}{' --uart' if uart else ''}"
               f"{' --payload-time' if h.get('role', 'drone') == 'drone' else ''} 2>&1; rc=$?; rm -rf {d}; echo setup-exit=$rc")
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
        subprocess.run(["ssh", "-o", control_path(), "-O", "exit", f"{h['user']}@{h['host']}"],
                       capture_output=True, timeout=10)
        if rc == 0 and reboot:
            self.set_note(name, "Set up done: reboot the Pi for the FC port", "warn")
        elif rc == 0:
            self.set_note(name, "Set up done", "good")
        else:
            self.set_note(name, "Wrong password" if wrong else "Set up failed: see the log", "bad")
        self.connect(name)

    # ---- restart and shut down
    def ask_power(self, name, what):
        with self.lock:
            self.asks.pop(name, None) if not what else self.asks.__setitem__(name, what)
            if name in self.cards:
                self.cards[name] = dict(self.cards[name], powerAsk=what)
            self.changed = True

    def power(self, name, what, password=""):
        """Restart (reboot) or shut down (poweroff) one Pi. It asks for the Pi's password only if sudo
        does; "" as what takes that question back."""
        h, c = self.host(name), self.cards.get(name, {})
        if not h or what not in ("", "reboot", "poweroff"):
            return
        if not what:
            return self.ask_power(name, "")
        word, done = ("Restart", "Restarting") if what == "reboot" else ("Shutdown", "Shutting down")
        if c.get("ms") is None:
            return self.set_note(name, f"{word} needs the Pi online", "bad")
        if c.get("update", "").startswith("running") or self.busy.locked():
            return self.set_note(name, f"No {word.lower()} while a deploy runs", "bad")
        self.set_note(name, f"{done}...", "warn")
        self.say(name, "power", f"{word} of {h['title']}")
        try:
            r = subprocess.run(ssh_cmd(h, power_script(what, h["user"], password)), input=password + "\n" if password else "",
                               capture_output=True, text=True, timeout=25, errors="replace")
            out, err = r.stdout, r.stderr
        except subprocess.TimeoutExpired:
            out, err = "", "timed out"
        boot = next((x[5:] for x in out.splitlines() if x.startswith("boot=")), "")
        if "gate=" in out:
            self.say(name, "power", f"Refused, the update gate says: {out.split('gate=', 1)[1].strip()}", "ERROR")
            return self.set_note(name, f"No {word.lower()}: the update gate says the drone may be armed or flying", "bad")
        if "power-ok" not in out and ("password is required" in err or "a terminal is required" in err):
            self.set_note(name, "", "")
            return self.ask_power(name, what)
        if "power-ok" not in out and ("incorrect password" in err or "try again" in err or "no password was provided" in err):
            self.set_note(name, "Wrong password", "bad")
            return self.ask_power(name, what)
        # the connection may end before it can say that all went well
        if "power-ok" not in out and not (boot and ("closed" in err or "timed out" in err or not err.strip())):
            self.say(name, "power", f"{word} failed: " + (err.strip().splitlines() or ["no answer"])[-1], "ERROR")
            return self.set_note(name, f"{word} failed: see the log", "bad")
        self.ask_power(name, "")
        self.down[name] = "Restarting" if what == "reboot" else "Shut down"
        # the shared connection would only notice after its keepalives
        subprocess.run(["ssh", "-o", control_path(), "-O", "exit", f"{h['user']}@{h['host']}"], capture_output=True, timeout=10)
        self.went(h, what, boot)

    def went(self, h, what, boot):
        """Follow a Pi that was told to restart or to shut down, until it is back or gone."""
        name, t0, end = h["name"], time.monotonic(), time.monotonic() + (BACK if what == "reboot" else 60)
        cmd = ["-o", "ControlPath=none", "-o", "ConnectTimeout=4"]
        missing = 0
        while time.monotonic() < end and not self.stop.is_set() and self.host(name) is h:
            self.stop.wait(2)
            try:
                full = ssh_cmd(h, "cat /proc/sys/kernel/random/boot_id")
                r = subprocess.run(full[:1] + cmd + full[1:], capture_output=True, text=True, timeout=TIMEOUT)
                now_ = r.stdout.strip() if r.returncode == 0 else ""
            except subprocess.TimeoutExpired:
                now_ = ""
            s = int(time.monotonic() - t0)
            missing = 0 if now_ else missing + 1
            if what == "reboot" and now_ and now_ != boot:
                self.down.pop(name, None)
                self.say(name, "power", f"Back after {s} s")
                self.set_note(name, f"Back after {s} s", "good")
                return self.connect(name)
            if what == "poweroff" and missing >= 2:
                self.say(name, "power", f"No longer answers after {s} s")
                self.set_note(name, "Wait until its green light stays off before you take its power away. To start it: its button (Pi 5), or power off and on.", "")
                return self.connect(name)
            self.set_note(name, f"{'Restarting' if what == 'reboot' else 'Shutting down'}, {s} s...", "warn")
        self.down.pop(name, None)
        self.set_note(name, f"Not back after {BACK:.0f} s: look at it, then press Connect" if what == "reboot" else "It still answers: see the log", "bad")
        self.connect(name)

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

    # ---- team keys: one list (fleet/team_keys), written to a marked block on every Pi
    def team_lines(self):
        """The list in fleet/team_keys; until there is one, every key found in the Pis' blocks."""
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
            self.connect(h["name"])
        ts = [threading.Thread(target=one, args=(h,)) for h in hosts]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        ok = [h["title"] for h in hosts if res.get(h["name"])]
        bad = [h["title"] for h in self.hosts if not res.get(h["name"])]
        if self.team is None:
            self.set_team(lines, "", "")        # the list found on the Pis is the tracked one from now on
        self.set_team(None, f"Written to {', '.join(ok) or 'no Pi'}" + (f"; not to {', '.join(bad)}" if bad else ""),
                      "good" if not bad else "warn")

    def set_deploy(self, text, state):
        with self.lock:
            self.deploy_note, self.changed_deploy = (text, state), True

    def releases(self, online=True):
        """Releases made here plus (online) the complete builds on the registry, and the versions
        of every component to switch to: those the registry offers, or without internet those
        whose image is on this laptop."""
        rows, err, offered = {r["id"]: r for r in release.local()}, "", None
        if online:
            try:
                self.found, offered = release.online()
            except (OSError, ValueError, KeyError) as e:
                err = f"Could not list releases online ({e.__class__.__name__}); showing the ones known here"
        for r in self.found:
            rows.setdefault(r["id"], r)
        lst = []
        for r in sorted(rows.values(), key=lambda r: r.get("date", ""), reverse=True):
            mine = list((r.get("digests") or {}).values())
            here = bool(mine) and all(self.store.has(d) for d in mine)
            lst.append({"id": r["id"], "rev": r["rev"], "title": r.get("title", ""), "date": r.get("date", ""),
                        "here": here, "size": store.mb(self.store.size(mine)) if here else "",
                        "text": local_date(r.get("date", "")) + "   " + (release.text(r.get("versions") or {}) or "from before versions")})
        if offered is None:
            offered = self.offered if self.found else release.known()
        offered = {c: [dict(i, laptop=self.store.has(i["digest"])) for i in l] for c, l in offered.items()}
        if not self.found:
            offered = {c: [i for i in l if i["laptop"]] for c, l in offered.items()}
        with self.lock:
            self.rels, self.changed_rels = lst, True
            self.offered, self.changed = offered, True
        if err:
            self.set_deploy(err, "warn")

    # ---- images: from GHCR to this laptop once, from here to every Pi
    def bring(self, images, what, say):
        """Download to this laptop what it lacks of images {repository: digest}. True if all is here."""
        last = [0.0]

        def note(done, total):
            if time.monotonic() - last[0] > 0.5:
                last[0] = time.monotonic()
                say(f"Downloading {what} to this laptop: {done / 1e6:.0f} of {store.mb(total)}...", "warn")
        missing = {r: d for r, d in images.items() if not self.store.has(d)}
        if not missing:
            return True
        say(f"Downloading {what} to this laptop...", "warn")
        try:
            self.store.fetch(release.Registry(), missing, note)
            return True
        except store.ERRORS as e:
            say(f"Could not download {what} to this laptop: {getattr(e, 'reason', None) or e}", "bad")
            return False

    def release_files(self, rid):
        """The files of a release, made now if it was not yet. None (and a note) if that fails."""
        if not os.path.exists(release.bundle_path(rid)):
            r = next((x for x in self.rels if x["id"] == rid), None)
            if not r:
                return self.set_deploy(f"Unknown release {rid}", "bad")
            self.set_deploy("Making the release...", "warn")
            try:
                release.make(r["rev"], r.get("title", ""), r.get("date", ""))
            except (OSError, ValueError, KeyError) as e:
                return self.set_deploy(f"Could not make the release: {e}", "bad")
            self.releases(online=False)
        try:
            release.repack(rid)             # this dashboard's current Pi scripts
            return release.unpack(rid)
        except (OSError, KeyError, tarfile.TarError) as e:
            return self.set_deploy(f"The release is unreadable: {e}", "bad")

    def download(self, rid):
        """Download a release's images to this laptop, so it can be deployed without internet."""
        if not self.busy.acquire(blocking=False):
            return
        try:
            files = self.release_files(rid)
            if not files:
                return
            meta = json.loads(files["release.json"])
            what = release.text(release.versions(meta)) or rid
            if self.bring(meta["digests"], what, self.set_deploy):
                self.releases(online=False)
                self.set_deploy(f"On this laptop: {what}", "good")
        finally:
            self.busy.release()

    def forget(self, rid):
        """Delete a release's images from this laptop, except what other releases here share."""
        if not self.busy.acquire(blocking=False):
            return
        try:
            keep, loose, mine = set(), set(), set()
            for m in release.bundles():
                here = {d for d in m["digests"].values() if self.store.has(d)}
                if m["id"] == rid:
                    mine = here
                elif "-" not in m["id"]:
                    keep |= here if len(here) == len(set(m["digests"].values())) else set()
                elif m["rev"][:12] != rid:          # switches: those made from this release go with it
                    loose |= here
            keep |= loose - mine
            freed = self.store.prune(keep)
            self.releases(online=False)
            self.set_deploy(f"Deleted from this laptop: {store.mb(freed)} freed", "")
        except OSError as e:
            self.set_deploy(f"Could not delete it: {e}", "bad")
        finally:
            self.busy.release()

    def lacks(self, h, meta, compose):
        """{repository: digest} of a release that a Pi does not have."""
        c = self.cards.get(h["name"], {})
        here = {i["digest"] for l in c.get("images", {}).values() for i in l} | {x["image"].partition("@")[2] for x in c.get("containers", [])}
        return {r: meta["digests"][r] for r in release.service_images(compose).values() if meta["digests"][r] not in here}

    def run_update(self, h, rid, path, pull_only):
        """Copy the release to the Pi and run its castor-update there. The restart runs detached
        (setsid), so a Wi-Fi drop does not stop it; a pull lives as long as the connection that
        brings the images, so one that broke is started again."""
        if not pull_only:
            return self.once(h, rid, path, False) is True
        if not self.server:
            self.server = store.Server(self.store)
        for i in range(PULLS):
            if i:
                self.say(h["name"], "deploy", "The connection broke: waiting for the Pi, then the pull goes on", "WARN")
                if not self.back(h):
                    self.say(h["name"], "deploy", "The Pi did not come back", "ERROR")
                    return False
            ok = self.once(h, rid, path, True)
            if ok is not None:
                return ok
        return False

    def back(self, h):
        """Wait for a Pi that left the network. True once it answers."""
        end = time.monotonic() + GONE
        while time.monotonic() < end and not self.stop.is_set():
            try:
                if subprocess.run(ssh_cmd(h, "true"), capture_output=True, timeout=TIMEOUT).returncode == 0:
                    return True
            except subprocess.TimeoutExpired:
                pass
            self.stop.wait(3)
        return False

    def once(self, h, rid, path, pull_only):
        """One run of castor-update on a Pi: True, False, or None if the connection broke."""
        phase = "pull" if pull_only else "deploy"
        # The release is copied every time (a few KB): its scripts may be newer than the Pi's copy.
        remote = (f"d=/var/lib/castor/releases/{rid}; t=$(mktemp -d /var/lib/castor/releases/.new-XXXXXX) "
                  f"&& tar -xzmf - -C $t && rm -rf $d && mv -T $t/{rid} $d && rmdir $t || exit 3; "
                  f"log=/var/log/castor/update-$(date +%Y%m%d-%H%M%S)-{phase}.log; : > $log; "
                  f"nohup setsid $d/castor-update OPTIONS {rid} >> $log 2>&1 < /dev/null & pid=$!; "
                  f"tail -n +1 -f --pid=$pid $log; wait $pid; echo castor-update-exit=$?")
        for _ in range(5):
            port = random.randrange(20000, 32000)       # below what a Pi hands out to its own connections
            opts = f"--pull --from 127.0.0.1:{port}/{h['name']}" if pull_only else ""
            rc, taken = None, False
            with open(path, "rb") as f:
                p = subprocess.Popen(ssh_cmd(h, remote.replace("OPTIONS", opts), (port, self.server.port) if pull_only else None), stdin=f,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
                for line in p.stdout:
                    if line.startswith("castor-update-exit="):
                        rc = int(line.split("=", 1)[1] or 1)
                    elif "remote port forwarding failed" in line:
                        taken = True
                    else:
                        self.say(h["name"], "deploy", line)
                p.wait()
            if not taken:
                break
        if taken:
            self.say(h["name"], "deploy", "The Pi does not let this laptop open a port on it: its sshd needs AllowTcpForwarding (yes is the default)", "ERROR")
            return False
        if rc is None and p.returncode == 3:
            self.say(h["name"], "deploy", "Could not copy the release to the Pi", "ERROR")
            return False
        if rc is None and not pull_only:
            self.say(h["name"], "deploy", "Connection lost: castor-update goes on on the Pi; the card shows how it ended", "ERROR")
        return None if rc is None else rc == 0

    def deploy(self, names, rid):
        """All or nothing at the start: every chosen Pi must be online, set up and (if its stack
        runs) allow updates; the images are brought to this laptop; every Pi pulls them from here,
        and only if all pulls succeed do they restart."""
        hosts = [h for h in self.hosts if h["name"] in names]
        if not hosts or not self.busy.acquire(blocking=False):
            return
        try:
            files = self.release_files(rid)
            if not files:
                return
            path, compose, meta = release.bundle_path(rid), files["docker-compose.yml"], json.loads(files["release.json"])
            what = release.text(release.versions(meta)) or rid
            bad = []
            for h in hosts:
                c = self.cards.get(h["name"], {})
                if c.get("ms") is None:
                    bad.append(f"{h['title']} is offline")
                elif not c.get("ready"):
                    bad.append(f"{h['title']} is not set up")
                elif any(x["state"] == "running" for x in c.get("containers", [])) and c.get("gateState") != "good":
                    bad.append(f"{h['title']}'s update gate does not allow it")
            if bad:
                return self.set_deploy("Not deployed: " + "; ".join(bad), "bad")
            if any(self.lacks(h, meta, compose) for h in hosts):        # else it needs nothing from here, nor internet
                if not self.bring(meta["digests"], what, self.set_deploy):
                    return
                self.releases(online=False)
            who = ", ".join(h["title"] for h in hosts)
            for phase, pull in (("Copying", True), ("Restarting", False)):
                note = f"{phase} {what} to {who}..." if pull else f"{phase} {who} with {what}..."
                self.set_deploy(note, "warn")
                res = {}
                before = dict(self.server.sent) if self.server else {}
                ts = [threading.Thread(target=lambda h=h: res.__setitem__(h["name"], self.run_update(h, rid, path, pull)))
                      for h in hosts]
                for t in ts:
                    t.start()
                while any(t.is_alive() for t in ts):
                    ts[0].join(0.5) if ts[0].is_alive() else time.sleep(0.5)
                    if pull and self.server:
                        got = [(h["title"], self.server.sent.get(h["name"], 0) - before.get(h["name"], 0)) for h in hosts]
                        self.set_deploy("Copying from this laptop: " + ", ".join(f"{t} {store.mb(n)}" for t, n in got) + "...", "warn")
                failed = [h["title"] for h in hosts if not res.get(h["name"])]
                if failed and pull:
                    return self.set_deploy(f"Pull failed on {', '.join(failed)}: nothing was restarted (see its log)", "bad")
                if failed:
                    return self.set_deploy(f"Deploy failed on {', '.join(failed)} (see its log)", "bad")
            self.set_deploy(f"Deployed on {who}: {what}", "good")
            for h in hosts:
                self.connect(h["name"])
        finally:
            self.busy.release()

    # ---- one component on one Pi
    def switch(self, name, comp, version):
        """Run another version of one component on one Pi: the Pi's release with that image
        exchanged (release.derive), deployed like any release: gate, pull, then restart."""
        h, c = self.host(name), self.cards.get(name, {})
        part = next((p for p in parts(c, self.offered) if p["name"] == comp), None)
        choice = next((x for x in (part or {}).get("choices", []) if x["value"] == version), None)
        if not h or not choice:
            return self.set_note(name, f"No {comp} {version} to switch to", "bad")
        if not choice["ok"]:
            return self.set_note(name, f"{comp} {version} was built with other ROS messages than the rest: deploy a whole release", "bad")
        if c.get("gateState") != "good":
            return self.set_note(name, "The update gate does not allow it", "bad")
        if not self.busy.acquire(blocking=False):
            return self.set_note(name, "Another deploy is running", "warn")
        try:
            image = next(i for i in self.offered.get(comp, []) + c.get("images", {}).get(comp, []) if i.get("version") == version)
            image = {k: image.get(k, "") for k in ("digest", "version", "built_from", "interfaces")}
            if image["digest"] not in {i["digest"] for i in c.get("images", {}).get(comp, [])}:
                if not self.bring({f"castor-{comp}": image["digest"]}, f"{comp} {version}", lambda text, state: self.set_note(name, text, state)):
                    return
                self.releases(online=False)
            self.set_note(name, f"Switching {comp} to {version}...", "warn")
            self.say(name, "deploy", f"Switch {comp} on {h['title']} from {part['version'] or 'no version'} to {version}")
            r = subprocess.run(ssh_cmd(h, "cd -P /var/lib/castor/current && cat release.json && echo && echo ===compose=== && cat docker-compose.yml"),
                               capture_output=True, text=True, timeout=20)
            head, _, compose = r.stdout.partition("===compose===\n")
            meta = release.derive(json.loads(head), compose, comp, image)
            release.repack(meta["id"])
            path = release.bundle_path(meta["id"])
            ok = self.run_update(h, meta["id"], path, True) and self.run_update(h, meta["id"], path, False)
            self.set_note(name, f"{comp} {version} is running" if ok else f"Switching {comp} failed: see the log", "good" if ok else "bad")
        except (OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError, tarfile.TarError) as e:
            self.say(name, "deploy", f"Switch failed: {e}", "ERROR")
            self.set_note(name, f"Switching {comp} failed: see the log", "bad")
        finally:
            self.busy.release()
        self.connect(name)

    def delete_image(self, name, iid):
        """Remove a stored image from a Pi. Docker refuses if any container uses it."""
        h = self.host(name)
        img = next(((k, i) for k, l in self.cards.get(name, {}).get("images", {}).items() for i in l if i["id"] == iid), None)
        if not h or not img:
            return
        what = f"{img[0]} {img[1]['version'] or 'without a version'}"
        self.set_note(name, f"Deleting {what}...", "warn")
        try:
            r = subprocess.run(ssh_cmd(h, f"docker image rm {shlex.quote(iid)}"), capture_output=True, text=True, timeout=60)
            ok, err = r.returncode == 0, (r.stderr.strip().splitlines() or [""])[-1]
        except subprocess.TimeoutExpired:
            ok, err = False, "no answer"
        self.say(name, "deploy", f"Deleted the stored image {what}" if ok else f"Could not delete {what}: {err}", "" if ok else "ERROR")
        self.set_note(name, f"Deleted {what}" if ok else f"Could not delete {what}: see the log", "good" if ok else "bad")
        self.connect(name)

    def poller(self, h, delay):
        """Probe a host while it answers. One that does not answer waits for Connect or Refresh."""
        name, fails, up = h["name"], 0, False
        with self.lock:
            wake = self.wake.get(name)
        self.stop.wait(delay)
        while wake and not self.stop.is_set() and self.host(name) is h:
            wake.clear()
            ok = self.probe(h, last=not up or fails >= TRIES - 1)
            fails = 0 if ok else fails + 1
            up = ok or (up and fails < TRIES)
            wake.wait(POLL if up else None)

    # ---- which of this laptop's network interfaces reaches the Pis
    def watch_net(self):
        while not self.stop.is_set():
            self.look_net()
            self.stop.wait(POLL)

    def saved_wifi(self):
        """The saved Wi-Fi profiles, for the two dropdowns. nmcli is asked at most every SAVED
        seconds: the list almost never changes, and this runs on every poll."""
        now = time.time()
        if now - self.saved_at > SAVED:
            self.saved, self.saved_at = [n for n, _ in net.profiles()], now
        return self.saved

    def look_net(self):
        rows = net.interfaces()
        pi = next((c["ip"] for c in list(self.cards.values()) if c.get("ms") is not None and c.get("ip")), "")
        w = dict(net.used(rows, VIA, pi), chosen=VIA, all=rows, saved=self.saved_wifi(),
                 note=self.net_note[0], noteState=self.net_note[1])
        if w != self.wifi:
            with self.lock:
                self.wifi, self.changed_wifi = w, True

    def wifi_set(self, name, what):
        """The top bar's Wi-Fi button and its two network dropdowns, in this process because nmcli
        takes seconds to answer.

        `what`: "up" or "down" with an interface name (the button under the interface list), or
        "profile" / "off" with a saved network's name (a dropdown), or "castor" for the drones'
        default network. A dropdown only ever names a profile NetworkManager already holds."""
        self.net_note = ({"down": f"Disconnecting {name}...", "off": f"Disconnecting {name}...",
                          "castor": f"Connecting {net.CASTOR}..."}.get(what, f"Connecting {name}..."), "")
        self.look_net()
        if what in ("castor", "profile"):
            want = net.CASTOR if what == "castor" else name
            done, why = net.profile_up(want)
            self.net_note = (why, "warn" if why else "") if not done else (f"On {want}", "good")
        elif what == "off":
            why = net.profile_down(name)
            self.net_note = (why, "bad") if why else ("", "")
        else:
            why = net.down(name) if what == "down" else net.up(name)
            self.net_note = (why, "bad") if why else ("", "")
        self.saved_at = 0.0                 # bringing a profile up or down can change the list
        self.look_net()

    def interface(self, dev):
        """Reach the Pis through this interface from now on ("": as the kernel routes), and look for
        them there. A copy or restart that runs keeps the connection it has."""
        global VIA
        VIA = dev
        self.look_net()
        with self.lock:
            old, self.followers, self.sigs = list(self.followers.values()), {}, {}
            for n, c in self.cards.items():
                self.cards[n] = dict(c, state="off", status="Connecting")
                self.cards[n].pop("ms", None)
        for f in old:
            threading.Thread(target=f.stop, daemon=True).start()
        self.connect("")

    @staticmethod
    def host_key(h):
        """The ed25519 key line a Pi answers with now ("" if it does not), asked of it by ssh itself,
        so through the chosen interface. Nothing is trusted and nobody is logged in by this."""
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "key")
            cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "ControlPath=none", "-o", "LogLevel=ERROR", "-o", f"HostKeyAlias={h['name']}",
                   "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={f}", "-o", "GlobalKnownHostsFile=/dev/null", "-o", "HashKnownHosts=no",
                   "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "PreferredAuthentications=none"] + via_opts() + [f"{h['user']}@{h['host']}", "true"]
            try:
                subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
                with open(f) as k:
                    return k.read().strip()
            except (OSError, subprocess.TimeoutExpired):
                return ""

    @staticmethod
    def print_of(line):
        f = subprocess.run(["ssh-keygen", "-lf", "-"], input=line + "\n", capture_output=True, text=True, timeout=4).stdout.split() if line else []
        return f[1] if len(f) > 1 else ""

    def trust(self, name, fp):
        """Trust the host key the card showed (the fingerprint must still match). It replaces the
        key this name had before, if any (a renamed or reinstalled Pi)."""
        h = self.host(name)
        if not h:
            return
        k = self.host_key(h)
        if not k or self.print_of(k) != fp:
            return self.set_note(name, "The key changed again: look at it once more" if k else "The Pi does not answer", "bad")
        save_known(name, " ".join(k.split()[1:3]))
        self.connect(name)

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
            self.start(h, i * 0.7)
        threading.Thread(target=self.watch_net, daemon=True).start()
        self.releases(online=False)
        threading.Thread(target=self.releases, daemon=True).start()
        actions = {"trust": self.trust, "access": self.access, "setup": self.setup, "deploy": self.deploy, "download": self.download, "forget": self.forget, "releases": self.releases,
                   "connect": self.connect, "save_host": self.save_host, "remove_host": self.remove_host,
                   "interface": self.interface, "switch": self.switch, "delete_image": self.delete_image, "power": self.power, "note": self.set_note, "fc": self.fc_check, "team_add": self.team_add, "team_remove": self.team_remove, "team_write": self.team_write,
                   "wifi": self.wifi_set}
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
                    cards = [dict(self.cards[h["name"]], parts=parts(self.cards[h["name"]], self.offered))
                             for h in self.hosts] if self.changed else None
                    wifi = self.wifi if self.changed_wifi else None
                    rels = list(self.rels) if self.changed_rels else None
                    dep = self.deploy_note if self.changed_deploy else None
                    team = cards is not None or self.changed_team
                    note = self.team_note
                    self.changed = self.changed_rels = self.changed_deploy = self.changed_team = self.changed_wifi = False
                # the key list follows the cards: while there is no fleet/team_keys, it comes from the Pis
                team = {"keys": self.team_view(), "note": note, "own": self.team is not None} if team else None
                if cards is not None or logs or rels is not None or dep is not None or team is not None or wifi is not None:
                    try:
                        self.conn.send({"hosts": cards, "logs": logs, "dir": DIR, "conf": CONF, "key": self.key_info,
                                        "releases": rels, "deploy": dep, "team": team, "wifi": wifi})
                    except (OSError, BrokenPipeError):
                        break
        finally:
            self.stop.set()
            for f in list(self.followers.values()):
                f.stop()
            if self.server:
                self.server.stop()


def fleet_main(conn, via="", payload=None, team_ids=None):
    global VIA, PAYLOAD, TEAM_IDS
    VIA = via
    PAYLOAD = PAYLOAD if payload is None else payload
    TEAM_IDS = TEAM_IDS if team_ids is None else tuple(team_ids)
    Fleet(conn).run()
