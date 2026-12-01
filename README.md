# Castor Ground

Ground side of a multi-drone system: one base radio broadcasts RTK corrections to all drones and receives telemetry from every drone on the same network.

| Folder | Contents |
|---|---|
| `gcs/` | Ground station application |
| `firmware/multisik/` | Multipoint SiK 2.6 firmware source used on the HM-TRP radios |
| `firmware/patches/` | Our changes to the upstream firmware, one patch each |
| `firmware/stock/` | ArduPilot SiK, used for `uploader.py` and to restore a radio |
| `firmware/images/` | Built images. Current: `mpsik26_swarm_v2_hm_trp.ihx` |
| `tools/` | Radio configuration, backup and link tests |
| `backups/`, `px4_backups/` | Radio settings, test logs, Pixhawk parameters and `extras.txt` |

## Start

    cd gcs
    ./setup.sh        # once, needs internet
    ./swarm-gcs

See `gcs/README.md` and `firmware/README.md`.

## Network

NETID 37, NODECOUNT 5, base is node 0 (broadcast), drone N = node N = `MAV_SYS_ID` N. 57600 baud, AIR_SPEED 64, TXPOWER 20. Strict time slots with a 1.6x base window.

Bench result with 3 drones at 200 B/s telemetry each: corrections 100 % at 800 and 1000 B/s, 93 % at 1200 B/s.
