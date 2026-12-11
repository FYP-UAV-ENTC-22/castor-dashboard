"""The team this dashboard lays out: the drones' MAVLink IDs and the payload FC's.

It comes from the CASTOR setup (castor-main setups/README.md), read once when the dashboard starts:

1. the castor-main checkout this dashboard runs in, if it has setups/ACTIVE: the setup a teammate is
   working on, with or without a release. scripts/run_dashboard.sh finds the checkout (the folder around
   this castor-dashboard, else ~/development/castor-main) and mounts it read-only as CASTOR_REPO;
2. else the setup of a release made on this laptop: the newest one that carries a setup (release.py keeps
   its setup.yaml);
3. else the layout from before setups: drones 1 to 3, and the payload FC at 4.

Drones take IDs 1 to 8; the payload FC has its own ID (9 in every setup), and no Pi.
"""
import os
from dataclasses import dataclass, field

import yaml

from . import release

MAX_DRONES = 8


@dataclass(frozen=True)
class Team:
    drones: tuple = (1, 2, 3)
    payload: int = 4
    name: str = ""
    source: str = "built in: no setup found"
    problems: tuple = field(default=())

    @property
    def slots(self):
        """Every MAVLink ID the window shows a card for: the drones, then the payload FC."""
        return self.drones + (self.payload,)

    def index(self, sysid):
        """A drone's slot on the team (0..N-1, its team.index in robot.yaml), None for the payload or a stranger."""
        return self.drones.index(sysid) if sysid in self.drones else None

    @property
    def text(self):
        return f"{self.name} ({self.source})" if self.name else self.source


LEGACY = Team()


def parse(text, source):
    """The team in a setup.yaml's text: (Team or None, problem)."""
    try:
        d = yaml.safe_load(text) or {}
        t = d["team"]
        ids, n, payload = tuple(int(i) for i in t["ids"]), int(t["drones"]), int(t["payload_fc_id"])
    except (yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError) as e:
        return None, f"{source}: no team in its setup.yaml ({e.__class__.__name__})"
    if not 1 <= n <= MAX_DRONES or len(ids) != n or len(set(ids)) != n or not all(1 <= i <= MAX_DRONES for i in ids):
        return None, f"{source}: team must be 1 to {MAX_DRONES} drones with distinct IDs 1 to {MAX_DRONES}, got {list(ids)}"
    if payload in ids or not 1 <= payload <= 255:
        return None, f"{source}: the payload FC's ID {payload} must be its own"
    return Team(ids, payload, str(d.get("name", "")), source), ""


def from_checkout(repo):
    """(Team, problem) from a castor-main checkout's setups/ACTIVE; (None, "") if it has no setups/."""
    if not repo:
        return None, ""
    try:
        with open(os.path.join(repo, "setups", "ACTIVE")) as f:
            name = f.read().strip()
    except OSError:
        return None, ""
    try:
        with open(os.path.join(repo, "setups", name, "setup.yaml")) as f:
            return parse(f.read(), f"castor-main checkout {repo}")
    except OSError:
        return None, f"castor-main checkout {repo}: setups/ACTIVE names {name!r}, which has no setup.yaml"


def from_releases(out=None):
    """(Team, problem) from the newest release made here that carries a setup; (None, "") if none does."""
    rows = sorted((m for m in release.bundles(out or release.DIR) if m.get("setup_yaml")),
                  key=lambda m: (m.get("date", ""), m.get("made", "")), reverse=True)
    if not rows:
        return None, ""
    m = rows[0]
    return parse(m["setup_yaml"], f"release {m['id']}")


def load(repo=None, out=None):
    """The team, from the first source that has a setup (module docstring). A source with a broken setup is
    skipped, and its problem kept in Team.problems for the window to show."""
    repo = os.environ.get("CASTOR_REPO", "") if repo is None else repo
    problems = []
    for get in (lambda: from_checkout(repo), lambda: from_releases(out)):
        t, problem = get()
        if problem:
            problems.append(problem)
        if t:
            return Team(t.drones, t.payload, t.name, t.source, tuple(problems))
    return Team(problems=tuple(problems))
