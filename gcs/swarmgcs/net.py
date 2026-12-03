"""This laptop's network interfaces: which there are, what they are connected to, and which one
reaches the Pis."""
import fcntl
import os
import re
import socket
import struct
import subprocess

SYS = "/sys/class/net"
NONE = {"dev": "", "kind": "", "ssid": "", "signal": "--", "ip": "", "state": "off"}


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
