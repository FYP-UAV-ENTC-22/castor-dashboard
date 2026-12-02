# castor-dashboard

The CASTOR ground station, checked out by [castor-main](https://github.com/FYP-UAV-ENTC-22/castor-main) at `castor-dashboard/`. Ground side of a multi-drone system: one base radio broadcasts RTK corrections to all drones and receives telemetry from every drone on the same network.

| Folder | Contents |
|---|---|
| `gcs/` | Ground station application; `gcs/swarmgcs/pi/` holds what it installs on or runs on a Pi (`setup`, `castor-update`, `castor-stack.service`, `fc-check`) |
| `docker/` | The dashboard image (`Dockerfile`, `entrypoint.sh`); `robot.ground-station.yaml`, the ground station's own CASTOR identity |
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

Watches every CASTOR Pi over SSH: Wi-Fi, temperature, power, disk, the
running containers and their image revision, the update gate and the last deploy,
plus a log view per Pi (all its containers, filter by container or level, search).
The logs are also kept in `~/.castor/fleet/logs/<name>/<date>.log`.

The hosts come from `~/.castor/fleet/fleet.json`, created on first use with the
naming convention: drone N is `droneN.local`, user `droneN`, slot N (the same slot
and colour as on the Fly page); the payload is `payload.local`, slot 4. Add a host
with an entry like `{"name": "raspberrypi", "user": "endeavor360", "role": "test", "title": "Test Pi 4"}`.
Host keys are checked under the host's name, so a new network or address needs no
change. A host whose key is not known yet shows the key's fingerprint and a "Trust
this key" button.

Each laptop gets its own fleet key, `~/.castor/fleet/ssh/id_ed25519` (no passphrase,
comment `castor-dashboard@<laptop>`), made on first start and shown at the bottom of
the page. The "Laptop key" row says whether a Pi has it. If it does not, "add it"
copies the key over the connection that already works (for example your own key in
the SSH agent). A Pi that accepts no key of this laptop shows a password field
instead: the password goes to ssh once and is not stored. After that the dashboard
reaches the Pi with no agent and no password.

**Team keys** (the strip under the deploy strip) are the other people and laptops
allowed onto every Pi: paste a public key (one line of a `.pub` file) and press Add;
× removes one. Nothing changes on a Pi until "Write to Pis", which replaces a marked
block in each answering Pi's `~/.ssh/authorized_keys` and leaves every other line
(and this laptop's own key) alone. The list is kept in `~/.castor/fleet/team_keys`;
a laptop without one starts from the keys it finds on the Pis, so a new laptop never
wipes the others'. Each card's "Team keys" row says whether that Pi is up to date.

**FC check** (on each card) listens on the Pi's flight controller port for a few
seconds and shows what it hears: autopilot, system id, armed or not, flight mode
(details in the log view as `fc` lines). It only listens: `gcs/swarmgcs/pi/fc-check`
opens the port read-only and reports the UART's transmit counter to show nothing was
sent. It does not run while the stack owns the port (`fc.enabled: true`). "silent"
means no byte arrived: the FC is off, not wired, or its port sends nothing.

### Set up a Pi, deploy a release

A Pi changes only when you press one of these.

**Set up** (on the card of a Pi that is not set up yet, once per Pi; asks for the
Pi user's password, which goes to `sudo` and is not stored) runs
`gcs/swarmgcs/pi/setup` on the Pi: Docker Engine if missing (needs internet once),
the docker and dialout groups, `/etc/castor/robot.yaml` written from the naming
convention (drone N: id N, namespace `droneN`, team slot N-1; the payload: role
`payload`; the FC link off), `stack.env`, `/var/lib/castor/{models,releases}` and
`castor-stack.service`, which starts the deployed release at boot and never pulls. On
a Pi 5 drone it also enables UART0 on GPIO 14/15 (`/dev/ttyAMA0`, the FC's TELEM
port) in `/boot/firmware/config.txt` if no uart0 overlay is there (a dated backup
stays; the card then asks for a reboot). An existing robot.yaml is kept unless you
choose to replace it (a dated backup stays). fleet.json may set `id`, `namespace`,
`team_size`, `team_index`, `hardware` and `fc` per host. Set up is safe to run again.

**A release** is one castor-main commit whose images CI built (every push to main
tags all four components `sha-<rev>`): the four images and the zenoh bridge, each by
digest, the stack's compose file at that commit and the Pi scripts. The strip under
the cards lists the commits that have a complete image set; the dashboard makes the
release (`~/.castor/releases/castor-release-<rev>.tar.gz`, a few KB) the first time
you deploy it.

**Deploy** sends the release to the chosen Pis in two steps: every Pi copies it to
`/var/lib/castor/releases/<rev>/` and pulls its images; only if all of them succeed
do they restart. Each Pi runs the release's own `castor-update` there, which refuses
unless the update gate (written by the system container) says `allow`, restarts only
the containers whose image changed, points `/var/lib/castor/current` at the release
and logs to `/var/log/castor/deployments.log`. It runs detached on the Pi, so a
Wi-Fi drop does not stop it. Output shows in the Pi's log view as `setup` and
`deploy` lines. On a Pi, `castor-update --check` shows what would change and
`castor-update <rev>` deploys by hand (`--force` skips the gate, for recovery only).

Native, without Docker:

    cd gcs
    ./setup.sh        # once, needs internet
    ./swarm-gcs

See `gcs/README.md` and `firmware/README.md`.

## Network

NETID 37, NODECOUNT 5, base is node 0 (broadcast), drone N = node N = `MAV_SYS_ID` N. 57600 baud, AIR_SPEED 64, TXPOWER 20. Strict time slots with a 1.6x base window.
