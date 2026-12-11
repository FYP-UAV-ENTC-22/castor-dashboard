import tarfile

import pytest

from swarmgcs import release

# The shape of castor-main's docker/docker-compose.prod.yml (trimmed).
COMPOSE = """name: castor

x-ros-service: &ros-service
  network_mode: host

services:
  zenoh-config:
    image: ${CASTOR_REGISTRY:-ghcr.io/fyp-uav-entc-22}/castor-system:${CASTOR_TAG:-main}
    restart: "no"

  zenoh-bridge:
    image: ${ZENOH_BRIDGE_IMAGE:-ghcr.io/fyp-uav-entc-22/zenoh-bridge-ros2dds:1.10.1}

  vehicle:
    <<: *ros-service
    image: ${CASTOR_REGISTRY:-ghcr.io/fyp-uav-entc-22}/castor-vehicle:${CASTOR_TAG:-main}
    volumes:
      - /dev:/dev

  localization:
    image: ${CASTOR_REGISTRY:-ghcr.io/fyp-uav-entc-22}/castor-localization:${CASTOR_TAG:-main}

  planning:
    image: ${CASTOR_REGISTRY:-ghcr.io/fyp-uav-entc-22}/castor-planning:${CASTOR_TAG:-main}

  system:
    image: ${CASTOR_REGISTRY:-ghcr.io/fyp-uav-entc-22}/castor-system:${CASTOR_TAG:-main}

volumes:
  qgc-home:
"""


class FakeRegistry:
    def manifest(self, repo, ref):
        return "sha256:" + (repo + ref).encode().hex()[:64].ljust(64, "0"), {"manifests": []}

    def info(self, repo, ref):
        return {"digest": self.manifest(repo, ref)[0], "version": "1.0.1" if repo == "castor-planning" else "1.0.0",
                "built_from": "bb465a49b6c2", "interfaces": "m1"}


def test_service_images():
    s = release.service_images(COMPOSE)
    assert s == {"zenoh-config": "castor-system", "zenoh-bridge": "zenoh-bridge-ros2dds", "vehicle": "castor-vehicle",
                 "localization": "castor-localization", "planning": "castor-planning", "system": "castor-system"}


def test_complete():
    a = ["main", "sha-986c805f6069", "sha-986c805f6069-arm64", "sha-bb465a49b6c2"]
    b = ["sha-986c805f6069", "sha-111111111111"]
    assert release.complete([a, b]) == {"986c805f6069"}


def test_make_and_read_back(tmp_path):
    rev = "986c805f606973b54f74b60056c3ac3a7f38f0df"
    m = release.make(rev, "Merge pull request #3", "2026-12-01T23:17:07Z", reg=FakeRegistry(), out=str(tmp_path), compose=COMPOSE)
    assert m["id"] == "986c805f6069" and m["images"]["zenoh-bridge-ros2dds"]["version"] == "1.10.1"
    with tarfile.open(release.bundle_path(m["id"], str(tmp_path))) as tar:
        names = {t.name: t for t in tar.getmembers()}
        assert set(names) == {f"986c805f6069/{f}" for f in ("release.json", "release.env", "images.yml", "docker-compose.yml",
                                                            "castor-update", "castor-stack.service", "setup")}
        assert names["986c805f6069/castor-update"].mode == 0o755
        images = tar.extractfile("986c805f6069/images.yml").read().decode()
        env = tar.extractfile("986c805f6069/release.env").read().decode()
    sys_digest = m["digests"]["castor-system"]
    assert f"  zenoh-config:\n    image: ${{CASTOR_REGISTRY:-ghcr.io/fyp-uav-entc-22}}/castor-system@{sha_ok(sys_digest)}\n" in images
    assert images.count("@sha256:") == 6 and ":main" not in images
    assert "CASTOR_RELEASE=986c805f6069\n" in env
    assert "CASTOR_RELEASE_TITLE='vehicle 1.0.0  localization 1.0.0  planning 1.0.1  system 1.0.0'\n" in env      # its name is its versions
    got = release.local(str(tmp_path))
    assert [r["id"] for r in got] == ["986c805f6069"] and got[0]["versions"]["planning"] == "1.0.1"


def test_switch_one_component(tmp_path):
    """derive: the same release with one image exchanged; switching back gives the plain release again."""
    out = str(tmp_path)
    m = release.make("986c805f606973b5", reg=FakeRegistry(), out=out, compose=COMPOSE)
    new = {"digest": "sha256:" + "f" * 64, "version": "1.1.0", "built_from": "c" * 12, "interfaces": "m1"}
    d = release.derive(m, COMPOSE, "planning", new, out)
    assert d["id"].startswith("986c805f6069-") and len(d["id"]) == 19 and release.versions(d)["planning"] == "1.1.0"
    files = release.unpack(d["id"], out)
    assert files["images.yml"].count("castor-planning@" + new["digest"]) == 1 and m["digests"]["castor-planning"] not in files["images.yml"]
    assert m["digests"]["castor-system"] in files["images.yml"] and files["docker-compose.yml"] == COMPOSE
    assert [r["id"] for r in release.local(out)] == ["986c805f6069"]                  # not a release to choose
    assert release.derive(d, COMPOSE, "planning", m["images"]["castor-planning"], out)["id"] == "986c805f6069"


def test_online(tmp_path, monkeypatch):
    """What the registry offers: complete sets named by their versions; each version read once."""
    revs = ["a" * 40, "b" * 40, "c" * 40]
    asked = []

    class Reg(FakeRegistry):
        def tags(self, repo):
            return ["main", "sha-" + "a" * 12, "sha-" + "b" * 12, "1.0.0", "1.2.0", "1.10.0", "sha-" + "a" * 12 + "-arm64"]

        def info(self, repo, ref):
            asked.append(f"{repo}:{ref}")
            return dict(super().info(repo, ref), version=ref)
    monkeypatch.setattr(release, "commits", lambda n: [{"rev": r, "date": "", "title": ""} for r in revs])
    monkeypatch.setattr(release, "versions_at", lambda rev: {} if rev[0] == "b" else dict.fromkeys(release.COMPONENTS, "1.10.0"))
    idx = lambda: release.Index(str(tmp_path))
    rows, offered = release.online(Reg(), idx())
    assert [(r["id"], release.text(r["versions"])[:14]) for r in rows] == [("a" * 12, "vehicle 1.10.0"), ("b" * 12, "")]
    assert [x["version"] for x in offered["planning"]] == ["1.10.0", "1.2.0", "1.0.0"] and len(asked) == 12
    assert release.online(Reg(), idx()) == (rows, offered) and len(asked) == 12
    assert release.number("24.04") == "" and release.number("1.0.1") == "1.0.1" and release.number(None) == ""      # Ubuntu's own label


def test_repack(tmp_path):
    m = release.make("986c805f606973b5", reg=FakeRegistry(), out=str(tmp_path), compose=COMPOSE)
    path = release.bundle_path(m["id"], str(tmp_path))
    with tarfile.open(path) as tar:
        files = {t.name.split("/", 1)[1]: tar.extractfile(t).read().decode() for t in tar.getmembers()}
    release.pack(path, m["id"], dict(files, **{"castor-update": "#!/bin/bash\n# an older script\n"}))
    assert release.repack(m["id"], str(tmp_path)) is True             # brought up to this dashboard's scripts
    assert release.repack(m["id"], str(tmp_path)) is False
    with tarfile.open(path) as tar:
        assert tar.extractfile(f"{m['id']}/castor-update").read().decode() == files["castor-update"]
        assert tar.extractfile(f"{m['id']}/images.yml").read().decode() == files["images.yml"]


def test_make_refuses_unknown_image(tmp_path):
    compose = COMPOSE.replace("  system:\n", "  other:\n    image: ghcr.io/fyp-uav-entc-22/castor-other:main\n\n  system:\n")
    with pytest.raises(ValueError, match="castor-other"):
        release.make("986c805f606973b5", reg=FakeRegistry(), out=str(tmp_path), compose=compose)


def sha_ok(d):
    assert d.startswith("sha256:") and len(d) == 71
    return d


SETUP_YAML = """schema: 1
name: s500-disc-3m
status: legacy
team:
  drones: 3
  ids: [1, 2, 3]
  payload_fc_id: 9
"""


class SetupRegistry(FakeRegistry):
    def info(self, repo, ref):
        out = super().info(repo, ref)
        return dict(out, setup="s500-disc-3m", policy="v1") if repo == release.SETUP else out


def test_release_with_the_setup_image(tmp_path):
    """Since castor-main has setups/, its compose file names castor-setup: the release pins it and keeps setup.yaml."""
    compose = COMPOSE.replace("  zenoh-bridge:\n", "  setup:\n    image: ${CASTOR_REGISTRY:-ghcr.io/fyp-uav-entc-22}/castor-setup:${CASTOR_TAG:-main}\n"
                              "    restart: \"no\"\n\n  zenoh-bridge:\n")
    rev = "c" * 40
    m = release.make(rev, "", "2026-12-11T10:00:00Z", reg=SetupRegistry(), out=str(tmp_path), compose=compose, setup_yaml=SETUP_YAML)
    assert m["images"][release.SETUP]["policy"] == "v1"
    files = release.unpack("c" * 12, str(tmp_path))
    assert files["setup.yaml"] == SETUP_YAML
    assert f"  setup:\n    image: ${{CASTOR_REGISTRY:-ghcr.io/fyp-uav-entc-22}}/castor-setup@{m['digests']['castor-setup']}\n" in files["images.yml"]
    assert release.versions(m)["setup"] == "1.0.0 (s500-disc-3m/v1)"
    assert release.text(release.versions(m)).endswith("system 1.0.0  setup 1.0.0 (s500-disc-3m/v1)")
    # switching one component on one Pi keeps the setup
    d = release.derive(m, compose, "planning", {"digest": "sha256:" + "e" * 64, "version": "1.1.0"}, out=str(tmp_path))
    assert release.unpack(d["id"], str(tmp_path))["setup.yaml"] == SETUP_YAML


def test_setup_at_reads_the_active_setup(monkeypatch):
    files = {"setups/ACTIVE": "s500-disc-3m\n", "setups/s500-disc-3m/setup.yaml": SETUP_YAML}
    monkeypatch.setattr(release, "raw_at", lambda rev, path: files.get(path))
    assert release.setup_at("c" * 40) == SETUP_YAML
    files.clear()
    assert release.setup_at("c" * 40) == ""
