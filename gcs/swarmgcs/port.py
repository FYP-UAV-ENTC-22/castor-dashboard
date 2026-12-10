"""Where a link's bytes come from: a serial port on this computer, or TCP to a simulator.

A port in the settings is either a device path (`/dev/ttyUSB0`, or `auto` to search) or
`tcp://host:port`. The TCP form is how the dashboard reaches a simulator's mock base radio and
mock LoRa receiver (`components/simulation/stack_sim/ground_link.py` in castor-main), which may
run on another computer; the dashboard is always the side that connects out, so pressing Connect
means the same thing for real hardware and for a simulator.

`Tcp` offers exactly what link.py and lora.py use of a serial port: fileno, read, write, close.
"""
import socket

TCP = "tcp://"


def is_tcp(spec):
    return str(spec).startswith(TCP)


def split(spec):
    """(host, port) of a `tcp://host:port` setting. Raises ValueError if it is not one."""
    host, _, p = str(spec)[len(TCP):].rpartition(":")
    if not host or not p.isdigit() or not 0 < int(p) < 65536:
        raise ValueError(f"{spec} is not tcp://host:port")
    return host, int(p)


def text(spec):
    """How a port is named in the window: a device without /dev/, a simulator with its address."""
    s = str(spec)
    return s if is_tcp(s) else s.replace("/dev/", "")


class Tcp:
    """A TCP connection that behaves like the serial ports the links open. `timeout` is for read:
    None blocks (link.py selects on the descriptor instead), a number returns b"" when nothing
    came in that long (lora.py polls)."""

    def __init__(self, spec, timeout=None, connect_timeout=5.0):
        host, port = split(spec)
        self.s = socket.create_connection((host, port), timeout=connect_timeout)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.s.settimeout(timeout)

    def fileno(self):
        return self.s.fileno()

    def read(self, n):
        try:
            return self.s.recv(n)
        except socket.timeout:
            return b""

    def write(self, b):
        self.s.sendall(b)
        return len(b)

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass
