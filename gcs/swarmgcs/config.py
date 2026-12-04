import json
import os

# In the container (scripts/run_dashboard.sh) everything the app keeps lives in the mounted
# state folder CASTOR_STATE_DIR (default ~/.castor); run natively, the old places are used.
STATE = os.environ.get("CASTOR_STATE_DIR")
DATA = os.path.join(STATE, "dashboard") if STATE else None
PATH = os.path.join(DATA, "config.json") if DATA else os.path.expanduser("~/.config/swarmgcs/config.json")
PARAMS = os.path.join(DATA or os.path.dirname(PATH), "params")         # the drones' parameters, see params.py
DEFAULTS = {
    "base_host": "192.168.42.1", "base_port": 9028, "mountpoint": "", "username": "", "password": "",
    "radio_port": "auto", "baud": 57600, "heartbeat": True,
    "wire_limit": 1100,                 # B/s sent to the base radio (bench limit ~1150)
    "rtcm_drop": [],                    # RTCM ids not sent
    "names": ["Drone 1", "Drone 2", "Drone 3", "Drone 4"],
    "batt_warn": 14.4, "batt_crit": 14.0, "link_warn": 3.0, "link_lost": 8.0, "rtcm_warn": 3.0,
    "qgc": 0,                           # what QGroundControl may send to the drones (qgc.py)
    "mirror": True, "mirror_port": 14550, "voice_level": 2, "voice_volume": 70, "autoconnect": True,
    "term_size": 13,                    # height of the text in the terminals, pixels
    "desk_limit": 4, "desk_photo": False,       # the Pis' desktops: Mbit/s at most (0: no limit), JPEG instead of exact pictures
    "interface": "",                    # network interface that reaches the Pis; "": as the kernel routes
    "lora_port": "auto",                # ground LoRa receiver (firmware/lora_ground); "auto": found by its ALIVE line
    "log_dir": os.path.join(DATA, "logs") if DATA else
               os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs"),
}


def load(path=PATH):
    c = dict(DEFAULTS)
    try:
        c.update({k: v for k, v in json.load(open(path)).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    if STATE and not os.path.abspath(str(c["log_dir"])).startswith(os.path.abspath(STATE) + os.sep):
        c["log_dir"] = DEFAULTS["log_dir"]      # a native path is not mounted in the container
    return c


def save(c, path=PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w") as f:
        json.dump(c, f, indent=1)
    os.replace(tmp, path)
