import json
import os
import subprocess
import threading

from swarmgcs import fleet

# Real probe output from a drone (2026-12-02), trimmed.
PROBE_OUT = """host=drone1
now=1796165175
uptime=2100
temp=51250
throttled=50000
load=0.21
mem=3000000 4000000
disk=41800000 60200000
wifi=castor-wifi:63
ip=10.136.96.12
tag=main
pin=
robot=1 drone1
fc=false
gate=allow 1796165172 IDLE
deploy=2026-10-04T11:48:52+05:30 drone1-pi tag=main deploy=9a04d92a7897 zenoh-bridge unchanged
docker=29.8.2
c=castor-zenoh-bridge-1|running|Up 31 minutes|ghcr.io/fyp-uav-entc-22/zenoh-bridge-ros2dds:1.10.1||2026-12-01 22:14:20 +0000 UTC
c=castor-planning-1|running|Up 31 minutes|ghcr.io/fyp-uav-entc-22/castor-planning:main|957c664865de|2026-12-01 22:14:20 +0000 UTC
c=castor-vehicle-1|running|Up 31 minutes|ghcr.io/fyp-uav-entc-22/castor-vehicle:main|957c664865de|2026-12-01 22:14:20 +0000 UTC
c=castor-zenoh-config-1|exited|Exited (0) 31 minutes ago|ghcr.io/fyp-uav-entc-22/castor-system:main|957c664865de|2026-12-01 22:14:19 +0000 UTC
c=castor-localization-1|running|Up 31 minutes|ghcr.io/fyp-uav-entc-22/castor-localization:main|cf39caa8ee7d|2026-12-01 22:14:20 +0000 UTC
c=castor-system-1|exited|Exited (1) 2 minutes ago|ghcr.io/fyp-uav-entc-22/castor-system:main|957c664865de|2026-12-01 22:14:20 +0000 UTC
"""


def test_probe_and_card():
    d = fleet.parse_probe(PROBE_OUT)
    assert [c["short"] for c in d["containers"]] == ["vehicle", "localization", "planning", "system", "zenoh-bridge"]
    c = fleet.summarize({"name": "drone1"}, d, 240)
    assert c["wifi"] == "63 %" and c["wifiState"] == "" and c["temp"] == "51 °C" and c["tempState"] == "good"
    assert c["throttled"] == "" and c["throttledPast"] == "under-voltage, throttled"     # 0x50000: earlier, not now
    assert c["stack"] == "4 of 5 running, old install" and c["stackState"] == "warn" and c["state"] == "warn"
    assert [x["version"] for x in c["containers"]] == ["", "", "", "", ""]      # images from before versions
    assert c["gate"] == "allow, IDLE" and c["gateState"] == "good"
    assert c["robot"] == "id 1, /drone1" and c["fc"] == "off" and c["deploy"] == "2026-10-04 11:48"


def test_card_edge_cases():
    base = fleet.parse_probe("now=100\ngate=allow 80 IDLE\ndocker=none\nthrottled=0\ntemp=82000\n")
    c = fleet.summarize({"name": "x"}, base, 10)
    assert c["gate"] == "allow, IDLE (20 s old)" and c["gateState"] == "off"          # stale gate never counts
    assert c["stack"] == "No Docker, not set up" and c["throttled"] == "" and c["state"] == "bad"     # 82 °C
    c = fleet.summarize({"name": "x"}, fleet.parse_probe("docker=29\nthrottled=4\nready=1\n"), 10)
    assert c["stack"] == "No CASTOR stack" and c["throttled"] == "throttled now" and c["state"] == "warn"


def test_log_lines():
    s, src, lv, t = fleet.parse_log("castor-system-1 2026-12-01T22:14:31.908977876Z [supervisor-2] [INFO] [1796] [drone1.system.supervisor]: WAIT_COMPONENTS -> IDLE")
    assert (src, lv) == ("system", "INFO") and t.endswith("-> IDLE") and s.startswith("2026-12-01T22:14:31")
    z = "castor-zenoh-bridge-1 2026-12-01T22:14:33.407516832Z \x1b[2m2026-12-01T22:14:33.407479Z\x1b[0m \x1b[33m WARN\x1b[0m tokio-rt-worker: Route Pub"
    _, src, lv, t = fleet.parse_log(z)
    assert src == "zenoh-bridge" and lv == "WARN" and t.startswith("WARN tokio") and "\x1b" not in t
    assert fleet.parse_log("castor-vehicle-1 2026-12-01T22:14:28Z [ERROR] [x]: boom")[2] == "ERROR"
    assert fleet.parse_log("castor-vehicle-1 2026-12-01T22:14:28Z plain line")[2] == ""
    assert fleet.order_key("2026-12-01T22:14:28.32Z") > fleet.order_key("2026-12-01T22:14:28.3199Z")


def test_ssh_errors():
    assert fleet.ssh_error("Host key verification failed.")[1] == "Host key not trusted yet"
    assert fleet.ssh_error("@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @")[0] == "bad"
    assert fleet.ssh_error("drone2@drone2.local: Permission denied (publickey,password).")[0] == "bad"
    assert fleet.ssh_error("ssh: Could not resolve hostname drone9.local: Name or service not known")[1] == "Not found on the network"
    assert fleet.ssh_error("timed out")[1] == "No answer"


def test_inventory(tmp_path):
    p = tmp_path / "fleet" / "fleet.json"
    hosts = fleet.inventory(str(p))
    assert [h["name"] for h in hosts] == ["drone1", "drone2", "drone3", "payload"] and p.exists()
    assert hosts[1]["host"] == "drone2.local" and hosts[1]["user"] == "drone2" and hosts[1]["title"] == "Drone 2"
    assert hosts[3]["title"] == "Payload" and hosts[3]["slot"] == 4 and hosts[3]["role"] == "payload"
    p.write_text(json.dumps({"hosts": [{"name": "raspberrypi", "user": "endeavor360", "role": "test"}]}))
    h = fleet.inventory(str(p))[0]
    assert h["host"] == "raspberrypi.local" and h["user"] == "endeavor360" and h["title"] == "Raspberrypi"
    cmd = fleet.ssh_cmd(h, "true")
    assert "HostKeyAlias=raspberrypi" in cmd and "StrictHostKeyChecking=yes" in cmd and cmd[-2:] == ["endeavor360@raspberrypi.local", "true"]


def test_fleet_key(tmp_path):
    key = str(tmp_path / "fleet" / "ssh" / "id_ed25519")
    pub = fleet.ensure_key(key)
    assert pub.startswith("ssh-ed25519 ") and pub.split()[2].startswith("castor-dashboard@")
    assert oct(os.stat(key).st_mode & 0o777) == "0o600" and fleet.ensure_key(key) == pub      # made once
    c = fleet.summarize({"name": "x"}, fleet.parse_probe(PROBE_OUT + "key=1\n"), 10)
    assert c["hasKey"] == "yes"
    assert fleet.summarize({"name": "x"}, fleet.parse_probe(PROBE_OUT), 10)["hasKey"] == ""


def test_key_install_and_check(tmp_path):
    """install_script and key_check run in a shell on the Pi; run them here against a temp home."""
    pub = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExample castor-dashboard@laptop"
    sh = lambda s: subprocess.run(["sh", "-c", s], env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]},
                                  capture_output=True, text=True).stdout.strip()
    ak = tmp_path / ".ssh" / "authorized_keys"
    assert sh(fleet.key_check(pub)) == "key=0"                      # no ~/.ssh yet
    assert sh(fleet.install_script(pub)) == "added"
    assert oct(os.stat(tmp_path / ".ssh").st_mode & 0o777) == "0o700" and oct(os.stat(ak).st_mode & 0o777) == "0o600"
    assert sh(fleet.install_script(pub)) == "present" and ak.read_text() == pub + "\n"
    assert sh(fleet.key_check(pub)) == "key=1"
    assert sh(fleet.key_check(pub.replace("laptop", "other"))) == "key=1"    # the key counts, not its comment
    ak.write_text("ssh-rsa AAAAB3other kiran@laptop")                       # last line without a newline
    assert sh(fleet.install_script(pub)) == "added"
    assert ak.read_text().splitlines() == ["ssh-rsa AAAAB3other kiran@laptop", pub]


def test_team_keys(tmp_path):
    """key_id/check_key, the team block written by team_script in a shell, and the card status."""
    sh = lambda s, stdin="": subprocess.run(["sh", "-c", s], input=stdin, env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]},
                                            capture_output=True, text=True).stdout.strip()
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "ana@laptop", "-f", str(tmp_path / "k")], check=True)
    ana = (tmp_path / "k.pub").read_text().strip()
    assert fleet.key_id('from="10.0.0.1" ' + ana) == ana.split()[1] and fleet.key_id("hello world") == ""
    line, fp, problem = fleet.check_key("  " + ana + "\n")
    assert line == ana and fp.startswith("SHA256:") and problem == ""
    assert fleet.check_key("-----BEGIN OPENSSH PRIVATE KEY-----\nabc")[2].startswith("That is a private key")
    assert fleet.check_key("ssh-ed25519 notbase64")[2] == "Not an SSH public key"
    assert fleet.check_key(ana + "\n" + ana)[2] == "Paste one public key line"
    own = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOwn castor-dashboard@laptop"
    ak = tmp_path / ".ssh" / "authorized_keys"
    ak.parent.mkdir()
    ak.write_text("ssh-rsa AAAAB3other kiran@x\n" + fleet.BEGIN + "\nssh-ed25519 AAAAgone gone@y\n" + fleet.END + "\nssh-rsa AAAAB3last z@w")
    assert sh(fleet.team_script(own), ana + "\n") == "team-written"
    assert ak.read_text().splitlines() == ["ssh-rsa AAAAB3other kiran@x", "ssh-rsa AAAAB3last z@w", own, fleet.BEGIN, ana, fleet.END]
    assert oct(os.stat(ak).st_mode & 0o777) == "0o600"
    assert sh(fleet.team_script(own), "") == "team-written"        # an empty list empties the block, keeps the rest
    assert ak.read_text().splitlines() == ["ssh-rsa AAAAB3other kiran@x", "ssh-rsa AAAAB3last z@w", own, fleet.BEGIN, fleet.END]
    # the probe reads the block back; the card compares it with this laptop's list
    d = fleet.parse_probe(PROBE_OUT + f"tk={ana}\n")
    assert d["team"] == [ana]
    f = fleet.Fleet.__new__(fleet.Fleet)
    f.team, f.cards = None, {"a": {"ms": 5, "teamLines": [ana]}, "b": {"ms": 5, "teamLines": []}}
    assert f.team_lines() == [ana]                                  # no list yet: adopt what the Pis hold
    for c in f.cards.values():
        f.team_status(c)
    assert (f.cards["a"]["team"], f.cards["a"]["teamState"]) == ("1, up to date", "good")
    assert (f.cards["b"]["team"], f.cards["b"]["teamState"]) == ("1 to add", "warn")
    f.team = []
    f.team_status(f.cards["a"])
    assert f.cards["a"]["team"] == "1 to remove"
    fleet.save_team([ana], str(tmp_path / "team_keys"))
    assert fleet.read_team(str(tmp_path / "team_keys")) == [ana] and fleet.read_team(str(tmp_path / "none")) is None


def test_fc_check_parser():
    """pi/fc-check's MAVLink framing, checksums, lost-message count and heartbeat decoding."""
    import importlib.util
    import struct
    from importlib.machinery import SourceFileLoader
    path = os.path.join(os.path.dirname(fleet.__file__), "pi", "fc-check")
    spec = importlib.util.spec_from_loader("fc_check", SourceFileLoader("fc_check", path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    def v2(mid, payload, seq):
        hdr = bytes([len(payload), 0, 0, seq, 1, 1, mid & 0xFF, mid >> 8 & 0xFF, mid >> 16])
        crc = m.crc16(hdr + payload + bytes([m.CRC_EXTRA[mid]])) if mid in m.CRC_EXTRA else 0x1234
        return b"\xfd" + hdr + payload + struct.pack("<H", crc)

    hb = struct.pack("<IBBBBB", 4 << 16 | 3 << 24, 2, 12, 0x51, 3, 3)       # PX4, AUTO.LOITER, disarmed, standby
    status = bytearray(31)
    struct.pack_into("<H", status, 14, 12150)
    bad = bytearray(v2(30, bytes(28), 3))
    bad[-1] ^= 0xFF
    stream = b"\x00junk" + v2(0, hb, 0) + v2(30, bytes(28), 1) + v2(9999, b"abc", 2) + bytes(bad) + v2(1, bytes(status), 5) + v2(0, hb.rstrip(b"\0"), 6)
    lis = m.Listener()
    for i in range(0, len(stream), 5):
        lis.feed(stream[i:i + 5])
    lis.feed(b"\xfd")
    assert (lis.frames, lis.bad, lis.lost) == (5, 1, 2) and lis.volt == 12.15
    assert lis.hb["sysid"] == 1 and lis.hb["autopilot"] == 12 and not lis.hb["base"] & 128 and m.mode(lis.hb) == "AUTO.LOITER"


def test_setup_fields():
    assert fleet.hardware("Raspberry Pi 5 Model B Rev 1.1") == "rpi5" and fleet.hardware("Raspberry Pi 4 Model B Rev 1.5") == "rpi4"
    assert fleet.hardware("") == "" and fleet.hardware("Raspberry Pi 3 Model B") == ""
    hosts = {h["name"]: h for h in map(fleet.normalize, fleet.DEFAULT)}
    y = fleet.robot_yaml(hosts["drone2"], "rpi5")
    for line in ("  id: 2 ", "  namespace: drone2\n", "  hardware: rpi5\n", "  size: 3 ", "  index: 1 ", "  enabled: false ", "  role: drone\n"):
        assert line in y, line
    y = fleet.robot_yaml(hosts["payload"], "rpi4")
    for line in ("  id: 4 ", "  namespace: payload\n", "  size: 1 ", "  index: 0 ", "  role: payload\n"):
        assert line in y, line
    assert "  enabled: true " in fleet.robot_yaml(dict(hosts["drone1"], fc=True), "rpi5")
    d = fleet.parse_probe(PROBE_OUT + "model=Raspberry Pi 5 Model B Rev 1.1\nready=1\nupdate=ok 986c805f6069 1796165100 deploy\n"
                          "deploy=2026-12-02T11:00:00+05:30 drone1 release=986c805f6069 zenoh-bridge unchanged  sha256:87c4\n")
    c = fleet.summarize({"name": "drone1"}, d, 10)
    assert c["ready"] and c["hardware"] == "rpi5" and c["update"] == ""                 # shown only while it runs or after it failed
    assert c["deploy"] == "2026-12-02 11:00" and c["stack"] == "4 of 5 running"
    for u, want in (("running x 1 pull", "running (pulling)"), ("failed x 1 deploy", "failed (restarting)")):
        assert fleet.summarize({"name": "drone1"}, fleet.parse_probe(PROBE_OUT + f"update={u}\n"), 10)["update"] == want
    c = fleet.summarize({"name": "drone1"}, fleet.parse_probe(PROBE_OUT + "ready=0\n"), 10)
    assert c["stack"] == "4 of 5 running, old install" and not c["ready"]
    assert fleet.summarize({"name": "x"}, fleet.parse_probe("docker=none\nready=0\n"), 10)["stack"] == "No Docker, not set up"


D = {c: "sha256:" + f"{i}" * 64 for i, c in enumerate(("vehicle", "localization", "planning", "system", "old", "bridge"), 1)}
V_OUT = "".join([
    "now=100\ngate=allow 99 IDLE\ndocker=29\nready=1\nrobot=1 drone1\n",
    "meta=" + json.dumps({"images": {"zenoh-bridge-ros2dds": {"digest": D["bridge"], "version": "1.10.1"}}}) + "\n",
    *(f"c=castor-{c}-1|running|Up 2 hours|ghcr.io/fyp-uav-entc-22/castor-{c}@{D[c]}|aaaaaaaaaaaa|x|1.0.{i}|m1\n"
      for i, c in enumerate(("vehicle", "localization", "planning", "system"))),
    f"c=castor-zenoh-bridge-1|running|Up 2 hours|ghcr.io/fyp-uav-entc-22/zenoh-bridge-ros2dds@{D['bridge']}||x||\n",
    f"i=sha256:aa|ghcr.io/fyp-uav-entc-22/castor-planning@{D['planning']}|1400000000|1.0.2|aaaaaaaaaaaa|m1\n",
    f"i=sha256:bb|ghcr.io/fyp-uav-entc-22/castor-planning@{D['old']}|1390000000|1.0.1|bbbbbbbbbbbb|m1\n",
    "i=sha256:cc||500|24.04||\n"])


def test_component_versions():
    """What runs, what to switch to and what is stored, per component; other ROS messages cannot be chosen."""
    d = fleet.parse_probe(V_OUT)
    assert [(c["short"], c["version"]) for c in d["containers"]] == [("vehicle", "1.0.0"), ("localization", "1.0.1"), ("planning", "1.0.2"),
                                                                     ("system", "1.0.3"), ("zenoh-bridge", "1.10.1")]
    assert [i["version"] for i in d["images"]["planning"]] == ["1.0.2", "1.0.1"] and set(d["images"]) == {"planning"}
    card = fleet.summarize({"name": "drone1"}, d, 10)
    offered = {"planning": [{"version": "1.10.0", "digest": "sha256:x", "interfaces": "m1"}, {"version": "1.9.0", "digest": "sha256:y", "interfaces": "m2"},
                            {"version": "1.0.2", "digest": D["planning"], "interfaces": "m1"}]}
    p = {x["name"]: x for x in fleet.parts(card, offered)}
    assert [(c["text"], c["ok"]) for c in p["planning"]["choices"]] == [("1.10.0", True), ("1.9.0, other messages", False), ("1.0.1, on the Pi", True)]
    assert p["planning"]["stored"] == [{"id": "sha256:bb", "version": "1.0.1", "size": "1390 MB"}] and p["vehicle"]["choices"] == []
    assert not p["zenoh-bridge"]["switchable"] and fleet.parts({"containers": []}, offered) == []
    # images from before versions carry no message set: nothing can be mixed with them
    card = fleet.summarize({"name": "drone1"}, fleet.parse_probe(V_OUT.replace("|1.0.0|m1", "|24.04|")), 10)
    assert not any(c["ok"] for x in fleet.parts(card, offered) for c in x["choices"])


def test_probe_script_lines(tmp_path):
    """The probe's own shell lines: the release file arrives whole, and docker is asked for digests
    (docker ps shortens an image to its name without --no-trunc; join fails on a raw inspect)."""
    (tmp_path / "release.json").write_text(json.dumps({"id": "a1", "images": {"zenoh-bridge-ros2dds": {"digest": "sha256:aa", "version": "1.10.1"}}}, indent=1) + "\n")
    line = next(x for x in fleet.PROBE.splitlines() if x.startswith('echo "meta=')).replace("/var/lib/castor/current", str(tmp_path))
    out = subprocess.run(["bash", "-c", line], capture_output=True, text=True).stdout
    c = "c=castor-zenoh-bridge-1|running|Up 1 hour|ghcr.io/x/zenoh-bridge-ros2dds@sha256:aa||2026-12-02||\n"
    d = fleet.parse_probe(out + c + "i=sha256:1|ghcr.io/x/castor-planning@sha256:" + "0" * 64 + " |5|<no value>|<no value>|<no value>\n")
    assert d["meta"]["id"] == "a1" and d["containers"][0]["version"] == "1.10.1"
    assert d["images"]["planning"][0]["interfaces"] == "" and d["images"]["planning"][0]["built_from"] == ""
    assert "docker ps -a --no-trunc" in fleet.PROBE and "{{join" not in fleet.PROBE


def test_releases_stay_listed(monkeypatch, tmp_path):
    """Making a release lists the ones made here again: those the registry offered stay."""
    f = fleet.Fleet.__new__(fleet.Fleet)
    f.lock, f.found, f.offered, f.rels = threading.Lock(), [], {}, []
    rows = [{"id": x * 12, "rev": x * 40, "title": "", "date": f"2026-12-0{n}T00:00:00Z", "versions": {}} for n, x in ((2, "b"), (1, "a"))]
    monkeypatch.setattr(fleet.release, "online", lambda: (rows, {}))
    monkeypatch.setattr(fleet.release, "local", lambda: rows[1:])
    f.releases()
    f.releases(online=False)
    assert [r["id"] for r in f.rels] == ["b" * 12, "a" * 12]


def test_list_of_pis(tmp_path):
    """The Add and Edit form: what it refuses, what it fills in, what it keeps; and fleet.json stays short."""
    hosts = fleet.inventory(str(tmp_path / "fleet.json"))
    form = lambda **k: dict({"name": "drone4", "role": "drone", "slot": "5", "host": "", "user": "", "title": ""}, **k)
    bad = lambda f, old="": fleet.check_host(f, hosts, old)[1]
    assert "Name" in bad(form(name="Drone 4")) and "already" in bad(form(name="drone1")) and "taken" in bad(form(slot="4")) and "Number" in bad(form(slot="0"))
    assert "Address" in bad(form(host="-oProxyCommand=x")) and "User" in bad(form(user="-l")) and "Role" in bad(form(role="x"))
    h, problem = fleet.check_host(form(), hosts)
    assert not problem and (h["host"], h["user"], h["title"], h["slot"]) == ("drone4.local", "drone4", "Drone 4", 5)
    hosts.append(h)
    assert fleet.check_host(form(slot="1", name="drone1"), hosts, "drone1")[1] == ""                   # its own name and number are free
    pi = fleet.normalize({"name": "raspberrypi", "user": "endeavor360", "role": "test", "slot": 9, "id": 9, "namespace": "test1", "title": "Test Pi 4"})
    e = fleet.check_host(form(name="bench", role="test", slot="9", user="endeavor360"), hosts + [pi], "raspberrypi")[0]
    assert (e["host"], e["id"], e["namespace"], e["title"]) == ("bench.local", 9, "test1", "Bench")
    fleet.save_inventory(hosts + [e], str(tmp_path / "fleet.json"))
    text = (tmp_path / "fleet.json").read_text()
    assert '{"name": "drone4", "role": "drone", "slot": 5}' in text and '"namespace": "test1"' in text and "drone4.local" not in text
    assert fleet.inventory(str(tmp_path / "fleet.json")) == hosts + [e]
    k = tmp_path / "known_hosts"
    fleet.save_known("drone1", "ssh-ed25519 AAAA1", str(k))
    fleet.save_known("drone10", "ssh-ed25519 AAAA2", str(k))
    fleet.save_known("drone1", "ssh-ed25519 AAAA3", str(k))                                           # a renamed Pi: the new key replaces the old
    assert k.read_text() == "drone10 ssh-ed25519 AAAA2\ndrone1 ssh-ed25519 AAAA3\n"


def test_connect(monkeypatch, tmp_path):
    """A Pi that answers is probed on and on; one that does not waits for Connect, and one that was
    connected gets TRIES tries first."""
    import time
    for k in ("INVENTORY", "TEAM", "LOGS", "KEY"):
        monkeypatch.setattr(fleet, k, str(tmp_path / k.lower()))
    monkeypatch.setattr(fleet, "POLL", 0.01)
    f = fleet.Fleet(None, [fleet.normalize({"name": "drone1", "slot": 1})])
    up, calls = [False], []

    def probe(h, last=True):
        calls.append(last)
        return up[0]
    f.probe = probe

    def until(cond):
        end = time.time() + 5
        while not cond():
            assert time.time() < end, calls
            time.sleep(.005)
    f.start(f.hosts[0])
    until(lambda: calls)
    time.sleep(.1)
    assert calls == [True]                              # offline: one try, then nothing
    up[0] = True
    f.connect("drone1")
    until(lambda: len(calls) > 5)                       # connected: it goes on
    up[0] = False
    n = len(calls)
    time.sleep(.2)
    assert calls[-3:] == [False, False, True] and len(calls) - n <= fleet.TRIES + 1
    f.remove_host("drone1")
    until(lambda: not any(t.is_alive() for t in threading.enumerate() if "poller" in t.name))
    assert f.cards == {} and f.hosts == []


def test_fleet_log_filter():
    from swarmgcs.app import FleetLog
    rows = [("1", "10:00:01", "vehicle", "INFO", "started"), ("2", "10:00:02", "system", "WARN", "gate stale"),
            ("3", "10:00:03", "system", "ERROR", "Boom"), ("4", "10:00:04", "zenoh-bridge", "", "route")]
    m = FleetLog()
    m.reset(rows)
    assert m.rowCount() == 4
    m.src = "system"; m.reset(rows); assert m.rowCount() == 2
    m.level = "error"; m.reset(rows); assert [r[4] for r in m.rows] == ["Boom"]
    m.src, m.level, m.find = "", "warn", "gate"; m.reset(rows); assert [r[4] for r in m.rows] == ["gate stale"]
    m.add([("5", "10:00:05", "system", "WARN", "gate stale again"), ("6", "10:00:06", "system", "INFO", "gate ok")])
    assert m.rowCount() == 2
