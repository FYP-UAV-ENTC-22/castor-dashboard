import json
import os

PATH = os.path.expanduser("~/.config/swarmgcs/config.json")
DEFAULTS = {
    "base_host": "192.168.42.1", "base_port": 9028, "mountpoint": "", "username": "", "password": "",
    "radio_port": "auto", "baud": 57600, "heartbeat": True,
    "wire_limit": 1100,                 # B/s sent to the base radio (bench limit ~1150)
    "rtcm_drop": [],                    # RTCM ids not sent
    "names": ["Drone 1", "Drone 2", "Drone 3", "Drone 4"],
    "batt_warn": 14.4, "batt_crit": 14.0, "link_warn": 3.0, "link_lost": 8.0, "rtcm_warn": 3.0,
    "mirror": True, "mirror_port": 14550, "voice_level": 2, "voice_volume": 70, "autoconnect": False,
    "log_dir": os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs"),
}


def load(path=PATH):
    c = dict(DEFAULTS)
    try:
        c.update({k: v for k, v in json.load(open(path)).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return c


def save(c, path=PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w") as f:
        json.dump(c, f, indent=1)
    os.replace(tmp, path)
