"""The laptop's copy of release images, and the registry the Pis pull them from.

Store downloads an image from GHCR once and keeps it in <state>/images/blobs/sha256/<hex>: the
image's index exactly as published, and for the Pis' architecture its manifest, its config and its
compressed layers. Every file is named by its hash and checked against it, so a layer two images
share is kept once, a broken download is never used, and an interrupted one goes on where it stopped.

Server hands the store out as a container registry, read-only, on 127.0.0.1 of this laptop and
nowhere else. A Pi reaches it through the SSH connection of a deploy (fleet.py: pull) and needs no
internet, no address of this laptop and no setting in its Docker: Docker speaks plain HTTP to a
registry on its own 127.0.0.1. The first part of a repository name is the Pi that asks
(127.0.0.1:PORT/drone1/castor-vehicle), so the window can show how much each one got.
"""
import concurrent.futures
import hashlib
import http.client
import http.server
import json
import os
import re
import shutil
import socket
import threading
import time

from . import release

DIR = os.path.join(release.STATE, "images")
ARCH = "arm64"                      # what a Pi runs
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
CHUNK = 1 << 18
SPARE = 1 << 30                     # bytes a download leaves free on the disk
ERRORS = (OSError, ValueError, KeyError, http.client.HTTPException)     # what fetch raises


def mb(n):
    return f"{n / 1e6:.0f} MB"


class Store:
    def __init__(self, root=None, arch=None):
        self.root, self.arch = root or DIR, arch or ARCH
        self.blobs = os.path.join(self.root, "blobs", "sha256")

    def path(self, digest):
        if not DIGEST.fullmatch(digest or ""):
            raise ValueError(f"not a digest: {digest}")
        return os.path.join(self.blobs, digest[7:])

    def doc(self, digest):
        """A stored index or manifest, or None."""
        try:
            with open(self.path(digest), "rb") as f:
                return json.loads(f.read())
        except (OSError, ValueError):
            return None

    def child(self, index):
        """The digest of the Pis' manifest in an index."""
        for m in index["manifests"]:
            if (m.get("platform") or {}).get("architecture") == self.arch:
                return m["digest"]
        raise ValueError(f"the image has no {self.arch} build")

    def files(self, digest):
        """{digest: size} of everything that makes up an image, or None while its index or manifest
        is not here. Size 0 stands for a document, whose size nothing states."""
        out, doc = {digest: 0}, self.doc(digest)
        if doc and "manifests" in doc:
            m = self.child(doc)
            out[m], doc = 0, self.doc(m)
        if not doc:
            return None
        for b in [doc["config"]] + doc["layers"]:
            out[b["digest"]] = b["size"]
        return out

    def stored(self, digest, size=0):
        try:
            n = os.path.getsize(self.path(digest))
        except OSError:
            return False
        return n == size if size else True

    def has(self, digest):
        """Whether an image is here completely."""
        try:
            files = self.files(digest)
        except (ValueError, KeyError):
            return False
        return bool(files) and all(self.stored(d, n) for d, n in files.items())

    def size(self, digests):
        """Bytes the images take here together; shared layers count once."""
        files = {}
        for d in digests:
            files.update(self.files(d) or {})
        return sum(os.path.getsize(self.path(d)) for d in files if self.stored(d))

    def save(self, digest, data):
        if hashlib.sha256(data).hexdigest() != digest[7:]:
            raise OSError("the registry sent something else than asked for")
        os.makedirs(self.blobs, exist_ok=True)
        tmp = self.path(digest) + ".new"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, self.path(digest))

    def fetch(self, reg, images, note=lambda done, total: None):
        """Download what is missing of {repository: digest}. note(done, total) is told the bytes
        as they come. Raises one of ERRORS."""
        want = {}                               # blob -> (repository, size)
        for repo, digest in images.items():
            if not self.doc(digest):
                self.save(digest, reg.raw(repo, digest)[1])
            doc = self.doc(digest)
            if "manifests" in doc:
                m = self.child(doc)
                if not self.doc(m):
                    self.save(m, reg.raw(repo, m)[1])
            for d, n in self.files(digest).items():
                if n and not self.stored(d, n):
                    want[d] = (repo, n)
        total = sum(n for _, n in want.values())
        if not total:
            return
        have = sum(os.path.getsize(p) for p in (self.path(d) + ".part" for d in want) if os.path.exists(p))
        free = shutil.disk_usage(self.blobs).free
        if total - have + SPARE > free:
            raise OSError(f"it needs {mb(total - have)} and this laptop's disk has {mb(free)} free")
        done, lock = [0], threading.Lock()

        def count(n):
            with lock:
                done[0] += n
            note(done[0], total)
        # big layers first, a few at a time: the last one to finish is then a small one
        with concurrent.futures.ThreadPoolExecutor(4) as ex:
            jobs = [ex.submit(self.blob, reg, repo, d, n, count) for d, (repo, n) in sorted(want.items(), key=lambda x: -x[1][1])]
            try:
                for j in concurrent.futures.as_completed(jobs):
                    j.result()
            except BaseException:
                ex.shutdown(wait=False, cancel_futures=True)
                raise

    def blob(self, reg, repo, digest, size, count, tries=5):
        """Download one file into <hash>.part, going on where an earlier try stopped, and give it its
        name once the hash is right."""
        tmp = self.path(digest) + ".part"
        counted = 0
        for i in range(tries):
            try:
                h, at = hashlib.sha256(), 0
                if os.path.exists(tmp) and os.path.getsize(tmp) <= size:
                    with open(tmp, "rb") as f:
                        while b := f.read(CHUNK):
                            h.update(b)
                            at += len(b)
                if at < size:
                    with reg.open(repo, f"blobs/{digest}", headers={"Range": f"bytes={at}-"} if at else {}) as r:
                        if r.status != 206:
                            h, at = hashlib.sha256(), 0
                        count(at - counted)
                        counted = at
                        with open(tmp, "r+b" if at else "wb") as f:
                            f.seek(at)
                            while b := r.read(CHUNK):
                                f.write(b)
                                h.update(b)
                                at += len(b)
                                count(len(b))
                                counted = at
                if at < size:
                    raise OSError("the connection broke")
                if h.hexdigest() != digest[7:]:
                    os.unlink(tmp)              # complete and wrong: start over
                    raise OSError("a download was damaged")
                count(size - counted)
                os.replace(tmp, self.path(digest))
                return
            except (OSError, http.client.HTTPException):
                if i == tries - 1:
                    raise
                time.sleep(min(8, 2 ** i))

    def prune(self, keep):
        """Delete every file that no image in keep (digests) needs. Returns the bytes freed."""
        need, freed = set(), 0
        for d in keep:
            need |= set(self.files(d) or {d})
        need = {d[7:] for d in need}
        for n in os.listdir(self.blobs) if os.path.isdir(self.blobs) else []:
            if n not in need:
                p = os.path.join(self.blobs, n)
                freed += os.path.getsize(p)
                os.unlink(p)
        return freed


class Server:
    """The store as a registry on 127.0.0.1:port. sent: {Pi: bytes of layers it got}."""

    URL = re.compile(r"/v2/([a-z0-9][a-z0-9-]*)/[a-z0-9._-]+/(manifests|blobs)/(sha256:[0-9a-f]{64})")

    def __init__(self, store, port=0):
        self.store, self.sent, self.lock = store, {}, threading.Lock()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            timeout = 120

            def handle(self):
                """Docker tries HTTPS first, also on 127.0.0.1, and goes on with plain HTTP only if
                its TLS greeting is answered in HTTP."""
                if self.connection.recv(1, socket.MSG_PEEK) == b"\x16":
                    self.connection.recv(65536)
                    self.wfile.write(b"HTTP/1.0 400 Bad Request\r\nConnection: close\r\n\r\nThis is an HTTP server.\n")
                else:
                    super().handle()

            def do_GET(self):
                outer.answer(self, True)

            def do_HEAD(self):
                outer.answer(self, False)

            def log_message(self, *a):
                pass

        class Http(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client):
                pass                            # a Pi that went away in the middle of a layer

        self.http = Http(("127.0.0.1", port), Handler)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def stop(self):
        self.http.shutdown()
        self.http.server_close()

    @staticmethod
    def head(r, code, size, kind, **more):
        r.send_response(code)
        r.send_header("Docker-Distribution-Api-Version", "registry/2.0")
        r.send_header("Content-Type", kind)
        r.send_header("Content-Length", str(size))
        for k, v in more.items():
            r.send_header(k.replace("_", "-"), v)
        r.end_headers()

    def answer(self, r, body):
        if r.path in ("/v2", "/v2/"):
            self.head(r, 200, 2, "application/json")
            return body and r.wfile.write(b"{}")
        m = self.URL.fullmatch(r.path.partition("?")[0])
        try:
            f = open(self.store.path(m.group(3)), "rb") if m else None
        except OSError:
            f = None
        if not f:
            data = b'{"errors":[{"code":"NOT_FOUND","message":"not on the ground station"}]}'
            self.head(r, 404, len(data), "application/json")
            return body and r.wfile.write(data)
        with f:
            pi, what, digest = m.groups()
            size = os.fstat(f.fileno()).st_size
            if what == "manifests":
                data = f.read()
                try:
                    doc = json.loads(data)
                    kind = doc.get("mediaType") or (INDEX if "manifests" in doc else MANIFEST)
                except (ValueError, AttributeError):
                    kind = "application/octet-stream"
                self.head(r, 200, size, kind, Docker_Content_Digest=digest)
                return body and r.wfile.write(data)
            rng = re.fullmatch(r"bytes=(\d+)-(\d*)", r.headers.get("Range", ""))
            a, b = (int(rng.group(1)), min(int(rng.group(2) or size), size - 1)) if rng else (0, size - 1)
            if rng and a > b:
                return self.head(r, 416, 0, "application/octet-stream", Content_Range=f"bytes */{size}")
            more = {"Content_Range": f"bytes {a}-{b}/{size}"} if rng else {}
            self.head(r, 206 if rng else 200, b - a + 1, "application/octet-stream", Docker_Content_Digest=digest, Accept_Ranges="bytes", **more)
            if not body:
                return
            f.seek(a)
            left = b - a + 1
            while left > 0 and (data := f.read(min(CHUNK, left))):
                r.wfile.write(data)
                left -= len(data)
                with self.lock:
                    self.sent[pi] = self.sent.get(pi, 0) + len(data)
