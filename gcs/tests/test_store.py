"""The laptop's image store and the registry it shows the Pis, against a small GHCR: a token that
runs out, layers behind a redirect to another host, connections that break, damaged data."""
import hashlib
import http.server
import json
import socket
import threading
import urllib.error
import urllib.request

import pytest

from swarmgcs import release, store


def sha(b):
    return "sha256:" + hashlib.sha256(b).hexdigest()


def image(seed, shared):
    """({digest: bytes}, index digest, arm64 layer digest) of an image with an arm64 and an amd64 build."""
    blobs, builds = {}, []

    def put(b):
        blobs[sha(b)] = b
        return {"digest": sha(b), "size": len(b)}
    for arch in ("amd64", "arm64"):
        layer = put((seed + arch).encode() * 60000)
        m = {"schemaVersion": 2, "mediaType": store.MANIFEST, "config": put(json.dumps({"architecture": arch, "x": seed}).encode()),
             "layers": [put(shared), layer]}
        builds.append(dict(put(json.dumps(m).encode()), platform={"architecture": arch, "os": "linux"}))
    note = put(json.dumps({"mediaType": store.MANIFEST, "config": put(b"{}"), "layers": []}).encode())
    idx = json.dumps({"schemaVersion": 2, "mediaType": store.INDEX, "manifests": builds + [dict(note, platform={"architecture": "unknown", "os": "unknown"})]}).encode()
    return dict(blobs, **{sha(idx): idx}), sha(idx), layer["digest"]


class Ghcr:
    """Two servers: the registry, and the file store it redirects layers to."""

    def __init__(self, blobs):
        self.blobs, self.asked, self.breaks, self.damage, self.token, self.leaks = blobs, [], {}, set(), 0, []
        up = self

        class Base(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body=b"", **h):
                self.send_response(code)
                for k, v in dict({"Content-Length": len(body)}, **h).items():
                    self.send_header(k.replace("_", "-"), str(v))
                self.end_headers()
                self.wfile.write(body)

        class Reg(Base):
            def do_GET(self):
                if self.path.startswith("/token"):
                    up.token += 1
                    return self.send(200, json.dumps({"token": f"t{up.token}"}).encode())
                if self.headers.get("Authorization") != f"Bearer t{up.token}" or not up.token:
                    return self.send(401, WWW_Authenticate=f'Bearer realm="http://127.0.0.1:{self.server.server_port}/token",service="x"')
                what, d = self.path.split("/")[-2:]
                up.asked.append((what, d, self.headers.get("Range")))
                if d not in up.blobs:
                    return self.send(404)
                if what == "blobs":
                    return self.send(307, Location=f"http://127.0.0.1:{up.files.server_port}/{d}")
                self.send(200, up.blobs[d], Docker_Content_Digest=d)

        class Files(Base):
            def do_GET(self):
                if self.headers.get("Authorization"):
                    up.leaks.append(self.path)
                d = self.path[1:]
                data, a = up.blobs[d], int((self.headers.get("Range") or "bytes=0-")[6:-1])
                if d in up.damage:
                    up.damage.discard(d)
                    data = b"x" * len(data)
                self.send_response(206 if a else 200)
                self.send_header("Content-Length", str(len(data) - a))
                self.end_headers()
                stop = up.breaks.pop(d, None)
                self.wfile.write(data[a:stop])
        self.reg, self.files = (http.server.ThreadingHTTPServer(("127.0.0.1", 0), x) for x in (Reg, Files))
        for s in (self.reg, self.files):
            threading.Thread(target=s.serve_forever, daemon=True).start()

    def registry(self):
        return release.Registry(f"127.0.0.1:{self.reg.server_port}", "org", "http")

    def close(self):
        self.reg.shutdown()
        self.files.shutdown()


@pytest.fixture
def two(tmp_path, monkeypatch):
    monkeypatch.setattr(store.time, "sleep", lambda s: None)
    shared = b"base" * 50000
    a, ia, la = image("a", shared)
    b, ib, lb = image("b", shared)
    up = Ghcr(dict(a, **b))
    yield store.Store(str(tmp_path / "images")), up, (ia, la), (ib, lb), sha(shared)
    up.close()


def test_download_once(two):
    """Only the Pis' build comes, a shared layer once, broken and damaged downloads end up right."""
    st, up, (ia, la), (ib, lb), shared = two
    up.breaks[la], up.damage = 100000, {shared}
    seen = []
    assert not st.has(ia)
    st.fetch(up.registry(), {"castor-a": ia}, lambda done, total: seen.append((done, total)))
    assert st.has(ia) and not st.has(ib) and seen[-1][0] == seen[-1][1] == sum(len(up.blobs[d]) for d, n in st.files(ia).items() if n)
    assert ("blobs", la, "bytes=100000-") in up.asked and not up.leaks       # went on where it broke; the token stayed with the registry
    assert all(sha(open(st.path(d), "rb").read()) == d for d in st.files(ia))
    amd = next(m["digest"] for m in st.doc(ia)["manifests"] if m["platform"]["architecture"] == "amd64")
    assert not st.stored(amd)
    n = len(up.asked)
    st.fetch(up.registry(), {"castor-a": ia})
    assert len(up.asked) == n                                               # all here: the registry is not even asked
    reg = up.registry()
    reg.tokens["castor-b"] = "old"                                          # a token that ran out is renewed
    st.fetch(reg, {"castor-b": ib})
    assert st.has(ib) and [d for w, d, _ in up.asked[n:] if w == "blobs"].count(shared) == 0
    assert st.size([ia, ib]) < st.size([ia]) + st.size([ib])
    # deleting a keeps what b needs
    freed = st.prune({ib})
    assert freed and st.has(ib) and not st.has(ia) and not st.stored(la)


def test_download_fails(two, monkeypatch):
    st, up, (ia, la), _, _ = two
    data = up.blobs.pop(la)
    with pytest.raises(OSError):
        st.fetch(up.registry(), {"castor-a": ia})
    assert not st.has(ia)
    up.blobs[la] = data
    monkeypatch.setattr(store.shutil, "disk_usage", lambda p: type("U", (), {"free": store.SPARE}))
    with pytest.raises(OSError, match="disk"):
        st.fetch(up.registry(), {"castor-a": ia})
    monkeypatch.undo()
    st.fetch(up.registry(), {"castor-a": ia})
    assert st.has(ia)
    st.arch = "riscv64"
    assert not st.has(ia)


def test_server(two):
    """What Docker on a Pi asks: the API, manifests and layers by digest, a part of a layer."""
    st, up, (ia, la), (ib, _), _ = two
    st.fetch(up.registry(), {"castor-a": ia})
    s = store.Server(st)

    def get(path, method="GET", **h):
        r = urllib.request.Request(f"http://127.0.0.1:{s.port}{path}", method=method, headers=h)
        with urllib.request.urlopen(r, timeout=5) as a:
            return a.status, a.headers, a.read()
    try:
        assert get("/v2/")[0] == 200
        with socket.create_connection(("127.0.0.1", s.port), 5) as k:           # Docker's HTTPS try: without this answer it never tries HTTP
            k.sendall(b"\x16\x03\x01\x00\x05hello")
            assert k.recv(100).startswith(b"HTTP/")
        code, h, body = get(f"/v2/drone1/castor-a/manifests/{ia}")
        assert body == up.blobs[ia] and h["Content-Type"] == store.INDEX and h["Docker-Content-Digest"] == ia
        code, h, body = get(f"/v2/drone1/castor-a/manifests/{ia}", "HEAD")
        assert body == b"" and int(h["Content-Length"]) == len(up.blobs[ia]) and s.sent == {}
        assert get(f"/v2/drone1/castor-a/blobs/{la}")[2] == up.blobs[la] and s.sent == {"drone1": len(up.blobs[la])}
        code, h, body = get(f"/v2/payload/castor-a/blobs/{la}", Range="bytes=1000-")
        assert code == 206 and body == up.blobs[la][1000:] and h["Content-Range"] == f"bytes 1000-{len(up.blobs[la]) - 1}/{len(up.blobs[la])}"
        assert get(f"/v2/payload/castor-a/blobs/{la}", Range="bytes=5-9")[2] == up.blobs[la][5:10]
        for path in (f"/v2/drone1/castor-a/manifests/{ib}", "/v2/drone1/castor-a/manifests/main", "/v2/drone1/castor-a/blobs/../../../x", "/etc/passwd"):
            with pytest.raises(urllib.error.HTTPError) as e:
                get(path)
            assert e.value.code == 404
        with pytest.raises(urllib.error.HTTPError) as e:
            get(f"/v2/payload/castor-a/blobs/{la}", Range="bytes=99999999-")
        assert e.value.code == 416
    finally:
        s.stop()
