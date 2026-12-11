"""Releases: one name for exactly what the fleet runs.

Every component has its own version (castor-main components/<c>/VERSION, e.g. planning 1.0.1), and
a version is one image that never changes: GHCR tag, three numbers. A release is a set of them
that was on main together: one castor-main revision R for which every component has a sha-<R12>
tag, the images and the zenoh bridge each by digest (a multi-arch index, so a Pi gets arm64), the
stack's compose file at R, and this dashboard's Pi scripts. It is kept as
<state>/releases/castor-release-<R12>.tar.gz and unpacked on a Pi in
/var/lib/castor/releases/<R12>/, where castor-update deploys it. The window names a release by its
versions, never by R.

Since castor-main has setups/ (castor-main setups/README.md), the compose file also names castor-setup: the
image with the setups/ACTIVE setup and its policy, pinned by digest like the components. Such a release also
keeps that setup's setup.yaml (the team: drone count, MAVLink IDs, the payload FC's ID), read from GitHub at R,
so the window can lay out its drones from it without a castor-main checkout (team.py).

Switching one component on one Pi makes a release too (derive): the Pi's own, with one image
exchanged, under the id <R12>-<6 hex of its digests>.

Made here from the public registry and GitHub, so CI needs nothing new. The file holds no image,
only their digests: the images themselves are downloaded once to this laptop (store.py), and the
Pis copy them from there. Registry is plain HTTP API calls with anonymous pull tokens. What was
read about a published version or a revision is kept in <state>/releases/index.json: neither
changes.
"""
import concurrent.futures
import hashlib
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
SETUP = "castor-setup"      # the setup image (castor-main setups/); in releases from revisions that have it
ZENOH = "zenoh-bridge-ros2dds"
PI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pi")
UA = {"User-Agent": "castor-dashboard"}
MANIFESTS = ", ".join(("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
                       "application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"))


L_VERSION, L_REVISION, L_INTERFACES = "org.opencontainers.image.version", "org.opencontainers.image.revision", "org.castor.interfaces"
L_SETUP, L_POLICY = "org.castor.setup", "org.castor.policy"          # castor-setup only: the setup and policy it carries
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def number(v):
    """v if it is a three-number version, else "": images from before versions carry Ubuntu's
    own version label ("24.04")."""
    return v if VERSION.fullmatch(v or "") else ""


def order(v):
    return tuple(int(x) for x in v.split("."))


def text(versions):
    """How the window names a release: its components' versions, and its setup's when it has one."""
    return "  ".join(f"{c} {versions[c]}" for c in COMPONENTS + ("setup",) if versions.get(c))


class Registry:
    """The few registry API calls a release needs: tags, manifest digests, image labels."""

    def __init__(self, host=REGISTRY, org=ORG, scheme="https", timeout=20):
        self.base, self.org, self.timeout, self.tokens = f"{scheme}://{host}", org, timeout, {}

    def open(self, repo, path, accept=None, headers=None, renew=True):
        req = urllib.request.Request(f"{self.base}/v2/{self.org}/{repo}/{path}", headers=dict(UA, **(headers or {})))
        if accept:
            req.add_header("Accept", accept)
        if repo in self.tokens:         # for the registry only, not for the file store it redirects a layer to
            req.add_unredirected_header("Authorization", "Bearer " + self.tokens[repo])
        try:
            return urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            if e.code != 401 or not renew:
                raise
            # Bearer challenge (no token yet, or it ran out): ask the realm for an anonymous pull token
            p = dict(re.findall(r'(\w+)="([^"]*)"', e.headers.get("WWW-Authenticate", "")))
            if "realm" not in p:
                raise
            q = urllib.parse.urlencode({"service": p.get("service", ""), "scope": f"repository:{self.org}/{repo}:pull"})
            with urllib.request.urlopen(urllib.request.Request(f"{p['realm']}?{q}", headers=UA), timeout=self.timeout) as r:
                t = json.load(r)
            self.tokens[repo] = t.get("token") or t.get("access_token", "")
            return self.open(repo, path, accept, headers, renew=False)

    def tags(self, repo):
        with self.open(repo, "tags/list?n=10000") as r:
            return json.load(r).get("tags") or []

    def raw(self, repo, ref):
        """(digest, bytes) of a tag's or digest's index or manifest."""
        with self.open(repo, f"manifests/{ref}", MANIFESTS) as r:
            return r.headers["Docker-Content-Digest"], r.read()

    def manifest(self, repo, ref):
        """(digest, document) of a tag or digest."""
        digest, data = self.raw(repo, ref)
        return digest, json.loads(data)

    def info(self, repo, ref, arch="arm64"):
        """One image as a release keeps it: its digest and what its labels say (those of the arm64
        build when ref is an index): version, castor-main revision, ROS message set."""
        digest, doc = self.manifest(repo, ref)
        out = {"digest": digest}
        try:
            if "manifests" in doc:
                m = next(x for x in doc["manifests"] if (x.get("platform") or {}).get("architecture") == arch)
                doc = self.manifest(repo, m["digest"])[1]
            with self.open(repo, f"blobs/{doc['config']['digest']}") as r:
                conf = json.load(r)
            lb = conf.get("config", {}).get("Labels") or {}
            out.update(version=number(lb.get(L_VERSION)), built_from=lb.get(L_REVISION, "")[:12], interfaces=lb.get(L_INTERFACES, ""))
            if lb.get(L_SETUP):
                out.update(setup=lb[L_SETUP], policy=lb.get(L_POLICY, ""))
        except (StopIteration, KeyError, ValueError):
            pass                # no arm64 build or no labels: the digest is all there is
        return out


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


class Index:
    """<state>/releases/index.json: facts that never change, so each is fetched once.
    revs: {rev: {component: version}}; images: {"castor-planning:1.0.1": Registry.info}."""

    def __init__(self, out=None):
        self.path = os.path.join(out or DIR, "index.json")
        try:
            with open(self.path) as f:
                self.d = json.load(f)
        except (OSError, ValueError):
            self.d = {}
        self.revs, self.images = self.d.setdefault("revs", {}), self.d.setdefault("images", {})

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".new", "w") as f:
            json.dump(self.d, f, indent=1, sort_keys=True)
        os.replace(self.path + ".new", self.path)


def raw_at(rev, path):
    """A file of castor-main at a revision, None if it has no such file."""
    try:
        return fetch(f"https://raw.githubusercontent.com/{REPO}/{rev}/{path}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        return None


def versions_at(rev):
    """{component: version} from castor-main's VERSION files at a revision ({} before they existed), and
    "setup": setups/VERSION once castor-main has setups/."""
    out = {}
    for c in COMPONENTS:
        v = raw_at(rev, f"components/{c}/VERSION")
        if v is None:
            return {}
        out[c] = number(v.strip())
    v = raw_at(rev, "setups/VERSION")
    if v and number(v.strip()):
        out["setup"] = number(v.strip())
    return out


def setup_at(rev):
    """setup.yaml of the setup castor-main's setups/ACTIVE names at a revision, "" before setups/."""
    name = (raw_at(rev, "setups/ACTIVE") or "").strip()
    return (raw_at(rev, f"setups/{name}/setup.yaml") or "") if re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) else ""


def online(reg=None, index=None, n=40, per=8):
    """What the registry offers: (releases, {component: [its versions, newest first]}).
    Releases are commits on main with a complete image set; versions are the newest `per`."""
    reg, index = reg or Registry(), index or Index()
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        tags = dict(zip(COMPONENTS, ex.map(lambda c: reg.tags(f"castor-{c}"), COMPONENTS)))
        ok = complete(tags.values())
        rows = [dict(c, id=c["rev"][:12]) for c in commits(n) if c["rev"][:12] in ok]
        new = [r["rev"] for r in rows if r["rev"] not in index.revs]
        index.revs.update(zip(new, ex.map(versions_at, new)))
        names = {c: sorted((t for t in tags[c] if number(t)), key=order, reverse=True)[:per] for c in COMPONENTS}
        want = [(c, v) for c in COMPONENTS for v in names[c] if f"castor-{c}:{v}" not in index.images]
        index.images.update(zip((f"castor-{c}:{v}" for c, v in want), ex.map(lambda x: reg.info(f"castor-{x[0]}", x[1]), want)))
    index.save()
    return ([dict(r, versions=index.revs[r["rev"]]) for r in rows],
            {c: [dict(index.images[f"castor-{c}:{v}"], version=v) for v in names[c]] for c in COMPONENTS})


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
    """The compose override naming every image by digest."""
    out = [f"# CASTOR release {meta['id']} (castor-main {meta['rev'][:12]}): every image by digest.",
           "# GHCR is where they were published; a Pi gets them from the dashboard's laptop under that name.",
           "services:"]
    for svc, repo in services.items():
        out += [f"  {svc}:", f"    image: ${{CASTOR_REGISTRY:-{REGISTRY}/{ORG}}}/{repo}@{meta['digests'][repo]}"]
    return "\n".join(out) + "\n"


def release_env(meta):
    lines = [f"CASTOR_RELEASE={meta['id']}", f"CASTOR_RELEASE_REV={meta['rev']}", f"CASTOR_RELEASE_DATE={meta['date']}",
             f"CASTOR_RELEASE_TITLE={shlex.quote(text(versions(meta)) or meta['title'])}"]
    return "\n".join(lines) + "\n"


def versions(meta):
    """{component: version} of a release's metadata ("" for an image from before versions), and "setup":
    castor-setup's version with the setup and policy it carries, when the release has it."""
    out = {c: number((meta.get("images", {}).get(f"castor-{c}") or {}).get("version")) for c in COMPONENTS}
    st = meta.get("images", {}).get(SETUP)
    if st:
        what = "/".join(x for x in (st.get("setup"), st.get("policy")) if x)
        out["setup"] = " ".join(x for x in (number(st.get("version")), f"({what})" if what else "") if x)
    return out


def write(meta, compose, out=DIR):
    """Pack a release from its metadata and compose file."""
    meta["digests"] = {k: v["digest"] for k, v in meta["images"].items()}
    services = service_images(compose)
    unknown = sorted(set(services.values()) - set(meta["images"]))
    if unknown:
        raise ValueError(f"the compose file at {meta['rev'][:12]} uses images this release does not know: {', '.join(unknown)}")
    files = {"release.json": json.dumps(meta, indent=1) + "\n", "release.env": release_env(meta),
             "images.yml": images_override(meta, services), "docker-compose.yml": compose, **scripts()}
    if meta.get("setup_yaml"):
        files["setup.yaml"] = meta["setup_yaml"]       # the team of this release's setup (team.py)
    os.makedirs(out, exist_ok=True)
    pack(bundle_path(meta["id"], out), meta["id"], files)
    return meta


def make(rev, title="", date="", reg=None, out=DIR, compose=None, setup_yaml=None):
    """Build the release of castor-main revision rev (full sha) and return its metadata. setup_yaml: the
    setup's setup.yaml (default: read from GitHub at rev when the compose file names castor-setup)."""
    reg = reg or Registry()
    rid = rev[:12]
    compose = compose if compose is not None else fetch(f"https://raw.githubusercontent.com/{REPO}/{rev}/{COMPOSE}")
    zv = re.search(ZENOH + r":([\w.\-]+)", compose)
    images = {f"castor-{c}": reg.info(f"castor-{c}", f"sha-{rid}") for c in COMPONENTS}
    if SETUP in service_images(compose).values():
        images[SETUP] = reg.info(SETUP, f"sha-{rid}")
    if zv:
        images[ZENOH] = {"digest": reg.manifest(ZENOH, zv.group(1))[0], "version": zv.group(1)}
    meta = {"id": rid, "rev": rev, "title": title, "date": date, "made": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "images": images}
    if SETUP in images:
        meta["setup_yaml"] = setup_yaml if setup_yaml is not None else setup_at(rev)
    return write(meta, compose, out)


def derive(meta, compose, component, image, out=DIR):
    """The release meta with one component's image exchanged (image: digest, version, ...)."""
    images = dict(meta["images"], **{f"castor-{component}": dict(image)})
    digests = sorted(f"{k}@{v['digest']}" for k, v in images.items())
    base = read(meta["rev"][:12], out)
    if base and sorted(f"{k}@{v['digest']}" for k, v in base["images"].items()) == digests:
        return base                                     # switched back: it is the plain release again
    rid = f"{meta['rev'][:12]}-{hashlib.sha256(' '.join(digests).encode()).hexdigest()[:6]}"
    return write(dict(meta, id=rid, images=images, made=time.strftime("%Y-%m-%dT%H:%M:%S%z")), compose, out)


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
    files = unpack(rid, out)
    new = dict(files, **scripts())
    if new == files:
        return False
    pack(bundle_path(rid, out), rid, new)
    return True


def unpack(rid, out=DIR):
    """{file: text} of a release made here."""
    with tarfile.open(bundle_path(rid, out)) as tar:
        return {m.name.split("/", 1)[1]: tar.extractfile(m).read().decode() for m in tar.getmembers() if m.isfile()}


def read(rid, out=DIR):
    """A release's metadata, or None if it was not made here."""
    try:
        return json.loads(unpack(rid, out)["release.json"])
    except (OSError, KeyError, ValueError, tarfile.TarError):
        return None


def bundles(out=DIR):
    """The metadata of every release made here, a switched Pi's own (derive) included."""
    try:
        ids = [m.group(1) for m in (re.fullmatch(r"castor-release-([0-9a-f]{12}(?:-[0-9a-f]{6})?)\.tar\.gz", n) for n in os.listdir(out)) if m]
    except OSError:
        return []
    return [m for m in (read(i, out) for i in ids) if m]


def local(out=DIR):
    """Releases already made here, newest first: [{id, rev, title, date, versions, ...}]."""
    rows = [dict(m, versions=versions(m)) for m in bundles(out) if "-" not in m["id"]]
    return sorted(rows, key=lambda r: r.get("date", ""), reverse=True)


def known(out=None):
    """{component: [its versions read about so far, newest first]}, without asking the registry."""
    images = Index(out).images
    rows = {c: [dict(i, version=k.partition(":")[2]) for k, i in images.items() if k.startswith(f"castor-{c}:")] for c in COMPONENTS}
    return {c: sorted(l, key=lambda i: order(i["version"]), reverse=True) for c, l in rows.items()}
