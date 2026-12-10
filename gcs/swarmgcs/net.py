"""This laptop's network interfaces: which there are, what they are connected to, which one
reaches the Pis, and bringing a Wi-Fi interface up or down.

Connecting never needs a password from us: NetworkManager already holds the saved connections, so
we only ask it to bring a device up (`nmcli device connect`), bring a saved profile up by name
(`nmcli connection up`), or take one down. A name alone cannot connect anything that is not
already saved, so nothing here can leak a key.

Two of those profiles are chosen in the app and kept in its settings: the one the base station is
reached on, and the one the drones are on (`castor-wifi` by default, the access point of the
ESP32-S3 on the payload). With two adapters both are up at once, each on its own adapter.
"""
import fcntl
import os
import re
import socket
import struct
import subprocess

SYS = "/sys/class/net"
NONE = {"dev": "", "kind": "", "ssid": "", "signal": "--", "ip": "", "state": "off"}
CASTOR = "castor-wifi"          # the field network: the access point of the ESP32-S3 on the payload


def address(dev):
    """The interface's IPv4 address, "" without one."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as k:
            return socket.inet_ntoa(fcntl.ioctl(k.fileno(), 0x8915, struct.pack("256s", dev.encode()[:15]))[20:24])      # SIOCGIFADDR
    except OSError:
        return ""


def source(to="192.0.2.1"):
    """The address this laptop would use to reach another (nothing is sent): by default, the internet."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as k:
            k.connect((to, 9))
            return k.getsockname()[0]
    except OSError:
        return ""


def wifi(dev):
    """(network name, signal in %) of a Wi-Fi interface."""
    try:
        o = subprocess.run(["iw", "dev", dev, "link"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return "", None
    ssid, dbm = re.search(r"SSID: (.*)", o), re.search(r"signal: (-?\d+) dBm", o)
    return ssid.group(1).strip() if ssid else "", max(0, min(100, 2 * (int(dbm.group(1)) + 100))) if dbm else None


def describe(dev):
    has = lambda n: os.path.exists(os.path.join(SYS, dev, n))
    usb = "/usb" in os.path.realpath(os.path.join(SYS, dev, "device"))
    kind = "Wi-Fi" if has("wireless") or has("phy80211") else "Wired"
    ssid, pct = wifi(dev) if kind == "Wi-Fi" else ("", None)
    ip = address(dev)
    return {"dev": dev, "kind": ("USB " if usb else "") + kind, "ssid": ssid, "signal": "--" if pct is None else f"{pct} %", "ip": ip,
            "state": "off" if not ip else "warn" if pct is not None and pct < 40 else "norm"}


def interfaces():
    """The real adapters (built in, or plugged in over USB), connected ones first. What Docker, VPNs
    and virtual machines add has no device behind it."""
    try:
        names = sorted(os.listdir(SYS))
    except OSError:
        return []
    return sorted((describe(d) for d in names if os.path.exists(os.path.join(SYS, d, "device"))), key=lambda i: (not i["ip"], "Wi-Fi" not in i["kind"], i["dev"]))


def nmcli(args, timeout=30):
    """Run nmcli. Returns (ok, text): its output when it worked, else the reason it did not."""
    try:
        r = subprocess.run(["nmcli"] + args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, "NetworkManager (nmcli) is not installed"
    except subprocess.TimeoutExpired:
        return False, "NetworkManager did not answer in time"
    except (OSError, subprocess.SubprocessError):
        return False, "NetworkManager could not be asked"
    out = (r.stdout if r.returncode == 0 else r.stderr or r.stdout).strip().splitlines()
    return r.returncode == 0, (out[-1] if out else "")


def fields(line, n):
    """One line of `nmcli -t` split into n fields, with nmcli's backslash escaping undone."""
    parts, cur = [], ""
    it = iter(line)
    for ch in it:
        if ch == "\\":
            cur += next(it, "")
        elif ch == ":" and len(parts) < n - 1:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts + [""] * (n - len(parts))


def profiles():
    """Saved Wi-Fi connections as a list of (name, device): device is "" when it is bound to none."""
    rows = []
    for line in _lines(["-t", "-f", "NAME,TYPE,DEVICE", "connection", "show"]):
        name, kind, dev = fields(line, 3)
        if kind == "802-11-wireless":
            rows.append((name, dev))
    return rows


def _lines(args, timeout=10):
    """nmcli's whole output as lines ([] if it failed): nmcli() keeps only the last one."""
    try:
        r = subprocess.run(["nmcli"] + args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return []
    return r.stdout.splitlines() if r.returncode == 0 else []


def wifi_devices():
    """Real Wi-Fi interfaces, connected ones first."""
    return [i for i in interfaces() if "Wi-Fi" in i["kind"]]


def up(dev):
    """Bring this Wi-Fi interface up with whichever saved connection NetworkManager picks for it.
    Returns "" when it worked, else why not. No network name or password is given here."""
    if not dev:
        return "no interface chosen"
    ok, text = nmcli(["device", "connect", dev])
    return "" if ok else (text or f"{dev} did not connect")


def down(dev):
    """Disconnect this Wi-Fi interface. Its saved connection is kept, so Connect brings it back."""
    if not dev:
        return "no interface chosen"
    ok, text = nmcli(["device", "disconnect", dev])
    return "" if ok else (text or f"{dev} did not disconnect")


def profile_up(name):
    """Bring a saved Wi-Fi profile up on an interface that has no address. Returns (done, text).
    An interface that is already connected is never taken over, so this cannot drop the network
    the app itself is reached on, and it cannot move a network the other dropdown put there.

    Only a saved profile can be named, so there is no password to hold and none to leak."""
    if not name:
        return False, ""
    if not any(n == name for n, _ in profiles()):
        return False, f"no saved {name} connection on this computer"
    if any(i["ssid"] == name and i["ip"] for i in wifi_devices()):
        return False, ""                            # already on it
    free = [i["dev"] for i in wifi_devices() if not i["ip"]]
    if not free:
        return False, f"every Wi-Fi interface is in use, so {name} was left alone"
    ok, text = nmcli(["connection", "up", name, "ifname", free[0]])
    return ok, "" if ok else (text or f"{name} did not connect")


def profile_down(name):
    """Take a saved Wi-Fi profile down, whichever interface it is on. "" when it worked."""
    if not name:
        return "no network chosen"
    ok, text = nmcli(["connection", "down", name])
    return "" if ok else (text or f"{name} did not disconnect")


def castor_up():
    """The drones' default network, for a caller that names no profile."""
    return profile_up(CASTOR)


def used(rows, chosen, pi=""):
    """The interface that reaches the Pis: the chosen one (also if it is gone), else the one the
    kernel uses for a Pi that answers (pi: its address), else for the internet, else the first Wi-Fi."""
    if chosen:
        return next((i for i in rows if i["dev"] == chosen), dict(NONE, dev=chosen, state="bad"))
    for ip in [source(pi)] * bool(pi) + [source()]:
        for i in rows:
            if ip and i["ip"] == ip:
                return i
    return next((i for i in rows if i["ip"]), NONE)
