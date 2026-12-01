import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from swarmgcs.voice import Announcer, names_text


class Clock:
    t = 100.0
    def __call__(self): return self.t


def mk(level=2):
    c = Clock(); a = Announcer(c); a.level = level; return c, a


def drain(c, a, dt):
    c.t += dt; out = []
    while (s := a.next()): out.append(s)
    return out


def test_same_event_from_several_drones_is_one_sentence():
    c, a = mk()
    for i in (3, 1, 2): a.event("rtk_fixed", i, f"Drone {i}")
    assert drain(c, a, .5) == [] and drain(c, a, 3) == ["Drones 1, 2 and 3, R T K fixed."]


def test_names(): assert names_text(["A", "Drone 2"]) == "A and Drone 2" and names_text(["Lead"]) == "Lead"


def test_critical_goes_first_and_repeat_limited():
    c, a = mk()
    a.event("rtk_lost", 1, "Drone 1"); a.event("battery", 2, "Drone 2")
    assert drain(c, a, 4) == ["Drone 2, battery critical.", "Drone 1, R T K lost."]
    a.event("battery", 2, "Drone 2"); assert drain(c, a, 4) == []
    c.t += 50; a.event("battery", 2, "Drone 2"); assert drain(c, a, 4) == ["Drone 2, battery critical."]


def test_flapping_is_silent():
    c, a = mk()
    for _ in range(10):
        a.event("rtk_lost", 1, "Drone 1"); assert drain(c, a, 1) == []
        a.cancel("rtk_lost", 1); assert drain(c, a, 1) == []


def test_start_up_is_quiet():
    c, a = mk()
    for i in (1, 2, 3): a.event("joined", i, f"Drone {i}")
    for i in (1, 2, 3): a.event("rtk_fixed", i, f"Drone {i}"); a.event("armed", i, f"Drone {i}")
    assert drain(c, a, 4) == ["Drones 1, 2 and 3, connected."]


def test_old_news_dropped_but_critical_kept():
    c, a = mk()
    a.event("armed", 1, "Drone 1"); a.event("lost", 2, "Drone 2")
    assert drain(c, a, 14) == ["Drone 2, link lost."]


def test_levels():
    for lvl, want in ((0, 0), (1, 1), (2, 2), (3, 3)):
        c, a = mk(lvl)
        a.event("lost", 1, "Drone 1"); a.event("armed", 2, "Drone 2"); a.event("mode", 3, "Drone 3", "Hold")
        assert len(drain(c, a, 3)) == want


def test_ground():
    c, a = mk(1); a.event("rtcm_stop"); a.event("rtcm_stop"); assert drain(c, a, 1) == ["Corrections stopped."]


def test_stragglers_join():
    c, a = mk()
    for i in (1, 2, 3):
        a.event("joined", i, f"Drone {i}"); c.t += .3
    out = []
    for _ in range(40): out += drain(c, a, .1)
    assert out == ["Drones 1, 2 and 3, connected."]
