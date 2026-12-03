"""ssh's ProxyCommand when an interface is chosen: connect through that network interface only.

    via.py INTERFACE HOST PORT

ssh's own BindInterface sets no more than the source address; with two adapters the kernel's routes
would still decide. SO_BINDTODEVICE pins the connection to the adapter and needs no root (Linux 5.7
and later). ssh takes the connected socket over (ProxyUseFdpass), so nothing runs in between. The
words of an error are ssh's own: fleet.ssh_error reads them.
"""
import array
import socket
import sys


def connect(dev, host, port, timeout=6.0):
    err = OSError("No route to host")
    for family, kind, proto, _, addr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        k = socket.socket(family, kind, proto)
        try:
            k.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode() + b"\0")
            k.settimeout(timeout)
            k.connect(addr)
            k.settimeout(None)
            return k
        except OSError as e:
            err = e
            k.close()
    raise err


if __name__ == "__main__":
    dev, host, port = sys.argv[1:4]
    try:
        k = connect(dev, host, port)
    except socket.gaierror:
        sys.exit(f"ssh: Could not resolve hostname {host}")
    except OSError as e:
        sys.exit(f"ssh: connect to host {host} port {port} through {dev}: {'timed out' if isinstance(e, TimeoutError) else e.strerror or e}")
    with socket.socket(fileno=1) as out:
        out.sendmsg([b"\0"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [k.fileno()]))])
