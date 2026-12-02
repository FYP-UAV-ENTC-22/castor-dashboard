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

    def revision(self, repo, doc):
        return "bb465a49b6c2aaaa"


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
    assert "CASTOR_RELEASE=986c805f6069\n" in env and "CASTOR_RELEASE_TITLE='Merge pull request #3'\n" in env
    got = release.local(str(tmp_path))
    assert [r["id"] for r in got] == ["986c805f6069"] and got[0]["made"]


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
    compose = COMPOSE.replace("  system:\n", "  payload-fc:\n    image: ghcr.io/fyp-uav-entc-22/castor-payload:main\n\n  system:\n")
    with pytest.raises(ValueError, match="castor-payload"):
        release.make("986c805f606973b5", reg=FakeRegistry(), out=str(tmp_path), compose=compose)


def sha_ok(d):
    assert d.startswith("sha256:") and len(d) == 71
    return d
