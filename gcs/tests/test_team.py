import json
import os

from swarmgcs import release, team

SETUP = """schema: 1
name: s500-four
team:
  drones: 4
  ids: [1, 2, 3, 4]
  payload_fc_id: 9
"""


def checkout(tmp_path, text=SETUP, name="s500-four"):
    repo = tmp_path / "castor-main"
    (repo / "setups" / name).mkdir(parents=True)
    (repo / "setups" / "ACTIVE").write_text(name + "\n")
    (repo / "setups" / name / "setup.yaml").write_text(text)
    return str(repo)


def bundle(tmp_path, rid, date, setup_yaml):
    out = tmp_path / "releases"
    out.mkdir(exist_ok=True)
    meta = {"id": rid, "rev": rid + "0" * 28, "date": date, "images": {}, "setup_yaml": setup_yaml}
    release.pack(release.bundle_path(rid, str(out)), rid, {"release.json": json.dumps(meta)})
    return str(out)


def test_the_checkout_comes_first(tmp_path):
    out = bundle(tmp_path, "a" * 12, "2026-12-11", SETUP.replace("[1, 2, 3, 4]", "[1, 2, 3, 5]"))
    t = team.load(checkout(tmp_path), out)
    assert t.drones == (1, 2, 3, 4) and t.payload == 9 and t.slots == (1, 2, 3, 4, 9)
    assert t.name == "s500-four" and t.source.startswith("castor-main checkout") and t.index(4) == 3 and t.index(9) is None


def test_without_a_checkout_the_newest_release_with_a_setup(tmp_path):
    bundle(tmp_path, "a" * 12, "2026-12-10", SETUP.replace("[1, 2, 3, 4]", "[1, 2, 3, 5]"))
    bundle(tmp_path, "b" * 12, "2026-12-11", SETUP)
    out = bundle(tmp_path, "c" * 12, "2026-12-12", "")             # a release from before setups
    t = team.load("", out)
    assert t.drones == (1, 2, 3, 4) and t.source == "release " + "b" * 12


def test_nothing_found_is_the_old_layout(tmp_path):
    t = team.load(str(tmp_path / "nowhere"), str(tmp_path / "releases"))
    assert t == team.LEGACY and t.slots == (1, 2, 3, 4) and t.payload == 4


def test_a_broken_setup_is_skipped_and_said(tmp_path):
    repo = checkout(tmp_path, SETUP.replace("payload_fc_id: 9", "payload_fc_id: 2"))
    t = team.load(repo, str(tmp_path / "releases"))
    assert t.slots == (1, 2, 3, 4) and "payload FC's ID 2 must be its own" in t.problems[0]
    os.remove(os.path.join(repo, "setups", "s500-four", "setup.yaml"))
    assert "has no setup.yaml" in team.load(repo, str(tmp_path / "releases")).problems[0]
    for old, new in (("drones: 4", "drones: 9"), ("[1, 2, 3, 4]", "[1, 1, 2, 3]"), ("[1, 2, 3, 4]", "[1, 2, 3]"), ("team:", "crew:")):
        assert team.parse(SETUP.replace(old, new), "x")[0] is None, new
