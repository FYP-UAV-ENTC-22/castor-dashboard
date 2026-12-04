# Ground station

Sends RTCM corrections from an Emlid Reach RS+ through the base radio and shows all drones in one window. The window has no arm, mode or parameter commands. QGroundControl may ask the drones, change their parameters and calibrate them through it, if Setup allows it. Closing it stops the corrections.

    ./setup.sh        once, needs internet
    ./swarm-gcs

1. Close any QGroundControl of your own, it holds the radio port.
2. Join the Reach Wi-Fi. The default base address is 192.168.42.1:9028 (plain TCP server).
3. Plug in the base radio and press Connect.

Telemetry is copied to UDP 14550 for QGroundControl (see the main README). Logs: `logs/<date>_<time>/` with `telemetry.tlog`, `base.rtcm3`, `drones.csv`, `events.csv`.

## Voice

Spoken offline by Piper in a separate process. Setup > Voice selects how much is spoken; the speaker button mutes it. The same event on several drones is said once, short RTK changes and repeats are left out.

## Structure

| File | Job |
|---|---|
| `swarmgcs/link.py` | Link process: base TCP reader, radio writer, radio reader, logger |
| `swarmgcs/qgc.py` | What QGroundControl may send to the drones, and the answer to what it may not |
| `swarmgcs/params.py` | The dashboard's copy of every drone's parameters |
| `swarmgcs/rtcm.py` | RTCM framing, CRC, packing into 180 B blocks |
| `swarmgcs/px4.py` | PX4 modes, event messages |
| `swarmgcs/app.py`, `swarmgcs/qml/` | Window process |
| `swarmgcs/voice.py` | Callout rules and speech process |
| `swarmgcs/fleet.py` | Fleet process: the Pis over SSH, releases, deploys |
| `swarmgcs/release.py`, `swarmgcs/store.py` | Releases from GHCR, their images on this laptop and the registry the Pis copy them from |
| `swarmgcs/net.py`, `swarmgcs/via.py` | Network interfaces, and connections through the chosen one |
| `swarmgcs/term.py` | SSH terminals |
| `swarmgcs/vnc.py` | A Pi's desktop: the VNC client; `swarmgcs/pi/desktop` is its other end |
| `swarmgcs/qgcwin.py` | QGroundControl's window inside this one. Without Docker: `CASTOR_QGC` names the `AppRun` of an unpacked AppImage |
| `swarmgcs/pi/` | What runs on a Pi |

The link runs in its own process, so a slow window cannot delay corrections. Packets are sent as MAVLink 1 because the radio firmware frames only that.

## Test without hardware

    env -u PYTHONPATH .venv/bin/python -m pytest tests
    PYTHONPATH=. .venv/bin/python tools/sim.py      base 127.0.0.1:9028, radio /tmp/swarmsim_radio

Replay a log: set `"radio_port": "replay:/path/telemetry.tlog"` in `~/.config/swarmgcs/config.json`.
After rebuilding PX4 copy `build/px4_fmu-v6c_raptor/events/all_events.json` to `swarmgcs/px4_events.json`.
