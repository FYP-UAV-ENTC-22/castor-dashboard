"""Releases: one name for exactly what the fleet runs.

A release is one castor-main revision R that CI built images for (every push to main tags all
four components sha-<R12>, rebuilt or not): the component images and the zenoh bridge, each by
digest (a multi-arch index, so a Pi gets arm64), the stack's compose file at R, and this
dashboard's Pi scripts. It is kept as <state>/releases/castor-release-<R12>.tar.gz and unpacked
on a Pi in /var/lib/castor/releases/<R12>/, where castor-update deploys it.

Made here from the public registry and GitHub, so CI needs nothing new; a release made while
online is usable offline. Registry is plain HTTP API calls (anonymous pull tokens), so the same
code later reads the ground station's own registry.
"""
import io
import json
import os
import re
import shlex
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request

STATE = os.environ.get("CASTOR_STATE_DIR") or os.path.expanduser("~/.castor")
DIR = os.path.join(STATE, "releases")
REGISTRY = "ghcr.io"
ORG = "fyp-uav-entc-22"
REPO = "FYP-UAV-ENTC-22/castor-main"
COMPOSE = "docker/docker-compose.prod.yml"
COMPONENTS = ("vehicle", "localization", "planning", "system")
ZENOH = "zenoh-bridge-ros2dds"
PI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pi")
UA = {"User-Agent": "castor-dashboard"}
MANIFESTS = ", ".join(("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
                       "application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"))


class Registry:
    """The few registry API calls a release needs: tags, manifest digests, image labels."""

    def __init__(self, host=REGISTRY, org=ORG, scheme="https", timeout=20):
        self.base, self.org, self.timeout, self.tokens = f"{scheme}://{host}", org, timeout, {}

    def open(self, repo, path, accept=None):
        h = dict(UA, **({"Accept": accept} if accept else {}))
        if repo in self.tokens:
            h["Authorization"] = "Bearer " + self.tokens[repo]
        req = urllib.request.Request(f"{self.base}/v2/{self.org}/{repo}/{path}", headers=h)
        try:
            return urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            if e.code != 401 or repo in self.tokens:
                raise
            # Bearer challenge: ask the realm for an anonymous pull token (public packages)
            p = dict(re.findall(r'(\w+)="([^"]*)"', e.headers.get("WWW-Authenticate", "")))
            q = urllib.parse.urlencode({"service": p.get("service", ""), "scope": f"repository:{self.org}/{repo}:pull"})
            with urllib.request.urlopen(urllib.request.Request(f"{p['realm']}?{q}", headers=UA), timeout=self.timeout) as r:
                t = json.load(r)
            self.tokens[repo] = t.get("token") or t.get("access_token", "")
            return self.open(repo, path, accept)

    def tags(self, repo):
        with self.open(repo, "tags/list?n=10000") as r:
            return json.load(r).get("tags") or []

    def manifest(self, repo, ref):
        """(digest, document) of a tag or digest."""
        with self.open(repo, f"manifests/{ref}", MANIFESTS) as r:
            return r.headers["Docker-Content-Digest"], json.load(r)

    def revision(self, repo, doc, arch="arm64"):
        """The git revision label of an image (its arm64 build, when doc is an index)."""
        try:
            if "manifests" in doc:
                m = next(x for x in doc["manifests"] if (x.get("platform") or {}).get("architecture") == arch)
                doc = self.manifest(repo, m["digest"])[1]
            with self.open(repo, f"blobs/{doc['config']['digest']}") as r:
                return (json.load(r).get("config", {}).get("Labels") or {}).get("org.opencontainers.image.revision", "")
        except (StopIteration, KeyError, OSError, ValueError):
            return ""


def fetch(url, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read().decode()


def commits(n=40):
    """The newest commits on castor-main's main: [{rev, date, title}]."""
    data = json.loads(fetch(f"https://api.github.com/repos/{REPO}/commits?sha=main&per_page={n}"))
    return [{"rev": c["sha"], "date": c["commit"]["committer"]["date"], "title": c["commit"]["message"].splitlines()[0]}
            for c in data]


def complete(tag_lists):
    """Revisions (12 chars) that have a sha-<rev> tag in every component."""
    sets = [{t[4:] for t in tags if re.fullmatch(r"sha-[0-9a-f]{12}", t)} for tags in tag_lists]
    return set.intersection(*sets) if sets else set()


def available(reg=None, n=40):
    """Commits on main that have a complete image set, newest first, marked if already made here."""
    reg = reg or Registry()
    ok = complete([reg.tags(f"castor-{c}") for c in COMPONENTS])
    return [dict(c, id=c["rev"][:12], made=os.path.exists(bundle_path(c["rev"][:12]))) for c in commits(n) if c["rev"][:12] in ok]


def bundle_path(rid, out=DIR):
    return os.path.join(out, f"castor-release-{rid}.tar.gz")


def service_images(compose):
    """{service: image repo} from a compose file (castor-<c> or the zenoh bridge)."""
    found, svc, inside = {}, None, False
    for line in compose.splitlines():
        if re.match(r"^services:\s*$", line):
            inside = True
            continue
        if inside and re.match(r"^\S", line):
            inside = False
        m = re.match(r"^  ([A-Za-z0-9_.-]+):\s*$", line) if inside else None
        if m:
            svc = m.group(1)
            continue
        m = re.match(r"^    image:\s*(\S+)", line) if inside and svc else None
        if m:
            r = re.search(r"/(castor-[a-z]+|" + ZENOH + r")[:@]", m.group(1))
            found[svc] = r.group(1) if r else m.group(1)
    return found


def images_override(meta, services):
    """The compose override naming every image by digest; the registry stays a variable."""
    out = [f"# CASTOR release {meta['id']} (castor-main {meta['rev'][:12]}): every image by digest.",
           "# The registry is CASTOR_REGISTRY from /etc/castor/stack.env: GHCR, or the ground station's copy.",
           "services:"]
    for svc, repo in services.items():
        out += [f"  {svc}:", f"    image: ${{CASTOR_REGISTRY:-{REGISTRY}/{ORG}}}/{repo}@{meta['digests'][repo]}"]
    return "\n".join(out) + "\n"


def release_env(meta):
    lines = [f"CASTOR_RELEASE={meta['id']}", f"CASTOR_RELEASE_REV={meta['rev']}", f"CASTOR_RELEASE_DATE={meta['date']}",
             f"CASTOR_RELEASE_TITLE={shlex.quote(meta['title'])}"]
    return "\n".join(lines) + "\n"


def make(rev, title="", date="", reg=None, out=DIR, compose=None):
    """Build the release of castor-main revision rev (full sha) and return its metadata."""
    reg = reg or Registry()
    rid = rev[:12]
    compose = compose if compose is not None else fetch(f"https://raw.githubusercontent.com/{REPO}/{rev}/{COMPOSE}")
    services = service_images(compose)
    zv = re.search(ZENOH + r":([\w.\-]+)", compose)
    images = {}
    for c in COMPONENTS:
        d, doc = reg.manifest(f"castor-{c}", f"sha-{rid}")
        images[f"castor-{c}"] = {"digest": d, "built_from": reg.revision(f"castor-{c}", doc)[:12]}
    if zv:
        images[ZENOH] = {"digest": reg.manifest(ZENOH, zv.group(1))[0], "version": zv.group(1)}
    unknown = sorted(set(services.values()) - set(images))
    if unknown:
        raise ValueError(f"the compose file at {rid} uses images this release does not know: {', '.join(unknown)}")
    meta = {"id": rid, "rev": rev, "title": title, "date": date, "made": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "images": images, "digests": {k: v["digest"] for k, v in images.items()}}
    files = {"release.json": json.dumps(meta, indent=1) + "\n", "release.env": release_env(meta),
             "images.yml": images_override(meta, services), "docker-compose.yml": compose, **scripts()}
    os.makedirs(out, exist_ok=True)
    pack(bundle_path(rid, out), rid, files)
    return meta


SCRIPTS = ("castor-update", "castor-stack.service", "setup")


def pack(path, rid, files):
    tmp = path + ".part"
    with tarfile.open(tmp, "w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            ti = tarfile.TarInfo(f"{rid}/{name}")
            ti.size, ti.mtime = len(data), int(time.time())
            ti.mode = 0o755 if name in ("castor-update", "setup") else 0o644
            tar.addfile(ti, io.BytesIO(data))
    os.replace(tmp, path)


def scripts():
    out = {}
    for f in SCRIPTS:
        with open(os.path.join(PI, f)) as fh:
            out[f] = fh.read()
    return out


def repack(rid, out=DIR):
    """Give a release made earlier this dashboard's current Pi scripts (offline; the images and
    the compose file stay as made). Returns True if anything changed."""
    path = bundle_path(rid, out)
    with tarfile.open(path) as tar:
        files = {m.name.split("/", 1)[1]: tar.extractfile(m).read().decode() for m in tar.getmembers() if m.isfile()}
    new = dict(files, **scripts())
    if new == files:
        return False
    pack(path, rid, new)
    return True


def local(out=DIR):
    """Releases already made here, newest first: [{id, rev, title, date, ...}]."""
    rows = []
    try:
        names = os.listdir(out)
    except OSError:
        return rows
    for n in names:
        m = re.fullmatch(r"castor-release-([0-9a-f]{12})\.tar\.gz", n)
        if not m:
            continue
        try:
            with tarfile.open(os.path.join(out, n)) as tar:
                meta = json.load(tar.extractfile(f"{m.group(1)}/release.json"))
            rows.append(dict(meta, made=True))
        except (OSError, KeyError, ValueError, tarfile.TarError):
            continue
    return sorted(rows, key=lambda r: r.get("date", ""), reverse=True)
