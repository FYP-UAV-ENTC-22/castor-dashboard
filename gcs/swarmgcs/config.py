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
    "names": [f"Drone {i}" for i in range(1, 9)] + ["Payload"],     # by MAVLink ID: drones 1-8, the payload FC 9
    "batt_warn": 14.4, "batt_crit": 14.0, "link_warn": 3.0, "link_lost": 8.0, "rtcm_warn": 3.0,
    "qgc": 0,                           # what QGroundControl may send to the drones (qgc.py)
    "mirror": True, "mirror_port": 14550, "voice_level": 2, "voice_volume": 70, "autoconnect": True,
    "term_size": 13,                    # height of the text in the terminals, pixels
    "desk_limit": 4, "desk_photo": False,       # the Pis' desktops: Mbit/s at most (0: no limit), JPEG instead of exact pictures
    "interface": "",                    # network interface that reaches the Pis; "": as the kernel routes
    "lora_port": "auto",                # ground LoRa receiver (firmware/lora_ground); "auto": found by its ALIVE line
    "wifi_connect": True,               # at start, bring the two networks below up, each on a free interface
    # The two saved Wi-Fi profiles the app brings up, chosen in the top bar's Wi-Fi dropdowns. Only
    # a name is kept: the key stays in NetworkManager, so this file never holds a Wi-Fi password.
    # With two adapters both are up at once, each on its own. "" means "leave that one alone".
    "wifi_base": "",                    # the network the base station is reached on
    "wifi_drones": "castor-wifi",       # the network the drones and the payload are on
    # Real hardware, or a simulator's mock links (effective(), below). Never both at once: the
    # drones' state would come from two places and nothing could tell them apart.
    "source": "real",
    "sim_host": "127.0.0.1",            # where ground_link.py runs: this computer, or another one
    "sim_radio_port": 7510, "sim_lora_port": 7511, "sim_base_port": 7512,
    "log_dir": os.path.join(DATA, "logs") if DATA else
               os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs"),
}


def load(path=PATH):
    c = dict(DEFAULTS)
    try:
        c.update({k: v for k, v in json.load(open(path)).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    names = [str(n) for n in c["names"]] if isinstance(c["names"], list) else []
    c["names"] = names[:9] + DEFAULTS["names"][len(names):]       # names saved for 4 IDs keep theirs
    if STATE and not os.path.abspath(str(c["log_dir"])).startswith(os.path.abspath(STATE) + os.sep):
        c["log_dir"] = DEFAULTS["log_dir"]      # a native path is not mounted in the container
    return c


def effective(c):
    """The settings with the three links pointed at whatever `source` says, so everything below
    this function sees one kind of address. With `source` "real" nothing changes: the radio and
    the LoRa receiver are serial ports and the base is its own server. With "sim" all three
    become TCP to `sim_host`, where castor-main's `stack_sim/ground_link.py` serves the mock base
    radio, the mock LoRa receiver and a correction stream."""
    if c.get("source") != "sim":
        return dict(c)
    h = str(c["sim_host"]).strip() or "127.0.0.1"
    return dict(c, base_host=h, base_port=int(c["sim_base_port"]),
                radio_port=f"tcp://{h}:{int(c['sim_radio_port'])}",
                lora_port=f"tcp://{h}:{int(c['sim_lora_port'])}")


def save(c, path=PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w") as f:
        json.dump(c, f, indent=1)
    os.replace(tmp, path)
