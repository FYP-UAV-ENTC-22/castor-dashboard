# castor-dashboard

The CASTOR ground station, checked out by [castor-main](https://github.com/FYP-UAV-ENTC-22/castor-main) at `castor-dashboard/`. Ground side of a multi-drone system: one base radio broadcasts RTK corrections to all drones and receives telemetry from every drone on the same network.

| Folder | Contents |
|---|---|
| `gcs/` | Ground station application |
| `docker/` | The dashboard image (`Dockerfile`, `entrypoint.sh`) |
| `scripts/` | `run_dashboard.sh` (pull and start the image), `build_image.sh` |
| `firmware/multisik/` | Multipoint SiK 2.6 firmware source used on the HM-TRP radios |
| `firmware/patches/` | Our changes to the upstream firmware, one patch each |
| `firmware/stock/` | ArduPilot SiK, used for `uploader.py` and to restore a radio |
| `firmware/images/` | Built images. Current: `mpsik26_swarm_v2_hm_trp.ihx` |
| `tools/` | Radio configuration, backup and link tests |
| `backups/`, `px4_backups/` | Radio settings, test logs, Pixhawk parameters and `extras.txt` |

## Start

On any Linux laptop with Docker and a desktop session, no checkout needed:

    curl -fsSLO https://raw.githubusercontent.com/FYP-UAV-ENTC-22/castor-dashboard/main/scripts/run_dashboard.sh
    bash run_dashboard.sh             # pulls ghcr.io/fyp-uav-entc-22/castor-dashboard:main and starts it

Or from a checkout: `scripts/run_dashboard.sh`. Options: `--no-pull` (offline, use the
image already here), `--foreground`, `--restart`, `--stop`, `--dev` (run this checkout's
code inside the image, no rebuild). `CASTOR_DASHBOARD_TAG=sha-<rev>` pins a build.

The container runs as you. Settings, telemetry logs and the voice cache live in
`~/.castor/dashboard/` (`CASTOR_STATE_DIR`), mounted at the same path. The launcher
hands in the display, sound, the serial radios (`/dev/ttyUSB*`, `/dev/ttyACM*`), the
Docker socket, `~/.ssh` (read-only) with your SSH agent, and, if found, a castor-main
checkout (read-only).
A settings file from a native install (`~/.config/swarmgcs/config.json`) is copied
over on the first run.

Build the image yourself: `scripts/build_image.sh`, then
`CASTOR_DASHBOARD_TAG=local scripts/run_dashboard.sh --no-pull`. CI
(`.github/workflows/image.yml`) publishes `:main` and `:sha-<rev>` on every push to main.

## Fleet page

Watches every CASTOR Pi over SSH, read-only: Wi-Fi, temperature, power, disk, the
running containers and their image revision, the update gate and the last deploy,
plus a log view per Pi (all its containers, filter by container or level, search).
The logs are also kept in `~/.castor/fleet/logs/<name>/<date>.log`.

The hosts come from `~/.castor/fleet/fleet.json`, created on first use with the
naming convention: drone N is `droneN.local`, user `droneN`, slot N (the same slot
and colour as on the Fly page); the payload is `payload.local`, slot 4. Add a host
with an entry like `{"name": "raspberrypi", "user": "endeavor360", "role": "test"}`.
Host keys are checked under the host's name, so a new network or address needs no
change. A host whose key is not known yet shows the key's fingerprint and a "Trust
this key" button.

Each laptop gets its own fleet key, `~/.castor/fleet/ssh/id_ed25519` (no passphrase,
comment `castor-dashboard@<laptop>`), made on first start and shown at the bottom of
the page. The "Laptop key" row says whether a Pi has it. If it does not, "add it"
copies the key over the connection that already works (for example your own key in
the SSH agent). A Pi that accepts no key of this laptop shows a password field
instead: the password goes to ssh once and is not stored. After that the dashboard
reaches the Pi with no agent and no password. Adding the key is the only thing the
Fleet page writes on a Pi.

Native, without Docker:

    cd gcs
    ./setup.sh        # once, needs internet
    ./swarm-gcs

See `gcs/README.md` and `firmware/README.md`.

## Network

NETID 37, NODECOUNT 5, base is node 0 (broadcast), drone N = node N = `MAV_SYS_ID` N. 57600 baud, AIR_SPEED 64, TXPOWER 20. Strict time slots with a 1.6x base window.
