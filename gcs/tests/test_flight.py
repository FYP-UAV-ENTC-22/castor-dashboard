import os, sys, types
os.environ["QT_QPA_PLATFORM"] = "offscreen"
R = os.path.abspath(os.path.join(os.path.dirname(__file__), "..")); sys.path[:0] = [R]
from swarmgcs import app as A


def test_flight_time_sums_every_arm(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(A, "now", lambda: clock[0])
    b = types.SimpleNamespace(flight={})
    tick = lambda armed, t=1.0: A.Bridge.flight_tick(b, 1, {"t": t, "armed": armed})
    text = lambda: A.Bridge.flight_text(b, 1)
    tick(None, None)                                  # nothing heard yet
    assert text() == ("--", A.OFF)
    tick(False)
    assert text() == ("--", A.OFF)                    # connected, never armed
    tick(True); clock[0] += 65; tick(True)
    assert text() == ("01:05", A.WARN)                # running while armed
    tick(False); clock[0] += 300; tick(False)
    assert text() == ("01:05", A.NORM)                # stops on disarm
    tick(True); clock[0] += 20
    tick(None, None)                                  # telemetry gap while armed: keeps counting
    clock[0] += 10; tick(True); clock[0] += 5; tick(False)
    assert text() == ("01:40", A.NORM) and b.flight[1]["arms"] == 2
    tick(True); clock[0] += 3600; tick(True)
    assert text()[0] == "1:01:40"
