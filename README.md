# castor-dashboard

The CASTOR ground station, checked out by [castor-main](https://github.com/FYP-UAV-ENTC-22/castor-main) at `castor-dashboard/`. Ground side of a multi-drone system: one base radio broadcasts RTK corrections to all drones and receives telemetry from every drone on the same network.

| Folder | Contents |
|---|---|
| `gcs/` | Ground station application; `gcs/swarmgcs/pi/` holds what it installs on or runs on a Pi (`setup`, `castor-update`, `castor-stack.service`, `fc-check`) |
| `fleet/` | What the team shares about the Pis: `fleet.json` (the list), `team_keys` and `known_hosts` (public keys only). The window writes these files |
| `docker/` | The dashboard image (`Dockerfile`, `entrypoint.sh`); `robot.ground-station.yaml`, the ground station's own CASTOR identity |
| `scripts/` | `run_dashboard.sh` (pull and start the image), `build_image.sh` |
| `firmware/multisik/` | Multipoint SiK 2.6 firmware source used on the HM-TRP radios |
| `firmware/patches/` | Our changes to the upstream firmware, one patch each |
| `firmware/stock/` | ArduPilot SiK, used for `uploader.py` and to restore a radio |
| `firmware/images/` | Built images. Current: `mpsik26_swarm_v2_hm_trp.ihx` |
| `tools/` | Radio configuration, backup and link tests |
| `backups/`, `px4_backups/` | Radio settings, test logs, Pixhawk parameters and `extras.txt` |

## Start

On any Linux laptop with Docker and a desktop session, from this checkout
(castor-main's `setup.sh` fetches it):

    scripts/run_dashboard.sh          # pulls ghcr.io/fyp-uav-entc-22/castor-dashboard:main and starts it

Options: `--no-pull` (offline, use the image already here), `--foreground`,
`--restart`, `--stop`, `--dev` (run this checkout's code inside the image, no
rebuild). `CASTOR_DASHBOARD_TAG=sha-<rev>` pins a build.

The container runs as you. Two folders are writable, both mounted at the same path:

| Folder | Holds |
|---|---|
| `fleet/` in this checkout, tracked by git | `fleet.json`, `team_keys`, `known_hosts`. A change in the window shows in `git status`: commit it to share it |
| `~/.castor/` (`CASTOR_STATE_DIR`), this laptop only | `dashboard/` (settings, telemetry logs, voice cache), `releases/`, `fleet/ssh/` (this laptop's private key), `fleet/logs/` |

This repository is public: never put a password or a private key in `fleet/`.

The launcher also hands in the display, sound, the serial radios (`/dev/ttyUSB*`,
`/dev/ttyACM*`), the Docker socket, `~/.ssh` (read-only) with your SSH agent, and the
castor-main checkout (read-only). Shared files an older version kept in
`~/.castor/fleet/` are moved into `fleet/` on the next start.
A settings file from a native install (`~/.config/swarmgcs/config.json`) is copied
over on the first run.

Build the image yourself: `scripts/build_image.sh`, then
`CASTOR_DASHBOARD_TAG=local scripts/run_dashboard.sh --no-pull`. CI
(`.github/workflows/image.yml`) publishes `:main` and `:sha-<rev>` on every push to main.

## Fleet page

Watches the CASTOR Pis over SSH: Wi-Fi signal, temperature, power, disk, the running
components and their versions, the update gate and the last deploy, plus a log view per
Pi (all its containers, filter by container or level, search). The logs are also kept in
`~/.castor/fleet/logs/<name>/<date>.log`. All text can be selected and copied; Ctrl+C
on a shortened text copies the whole text.

**Connect and Refresh.** A connected Pi is checked every few seconds. A Pi that does not
answer is not tried again on its own: press Connect on its card, or Refresh (top bar or
Fleet page) for all of them. The top bar shows this laptop's Wi-Fi and how many Pis are
connected.

**Add, edit, remove a Pi.** Press Add Pi, or click a card and press Edit or Remove from
the list. Removing changes nothing on the Pi. The list is `fleet/fleet.json`; each entry
names only what differs from the convention: drone N is `droneN.local`, user `droneN`,
slot N (the same slot and colour as on the Fly page); the payload is `payload.local`,
slot 4. Every other Pi has the role `test` and its own name, user, id and namespace.

**One Pi.** Click a card to see that Pi alone, with its components in a table: what each
runs, the versions to switch to, and the images stored on the Pi that can be deleted.

Host keys are checked under the Pi's name, so a new network or address needs no change.
A Pi whose key is not known yet shows the key's fingerprint and "Trust this key". A name
that answers with another key than before (a renamed or reinstalled Pi) shows "Trust the
new key".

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
(and this laptop's own key) alone. The list is kept in `fleet/team_keys`;
without one the dashboard starts from the keys it finds on the Pis, so a new laptop
never wipes the others'. Each card's "Team keys" row says whether that Pi is up to date.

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
choose to replace it (a dated backup stays). `fleet.json` may set `id`, `namespace`,
`team_size`, `team_index`, `hardware` and `fc` per Pi. Set up is safe to run again.

**Versions.** Each component has its own three-number version, set by hand in
castor-main's `components/<c>/VERSION`: 1.0.1 to 1.0.2 is a bug fix, 1.0.1 to 1.1.0 a
feature, 1.0.1 to 2.0.0 a major release. A published version never changes.

**A release** is one castor-main commit on main: the version of each component at that
commit and the zenoh bridge, each image by digest, the stack's compose file and the Pi
scripts. The strip under the cards lists them by date and versions; the dashboard makes
the release (`~/.castor/releases/castor-release-<rev>.tar.gz`, a few KB) the first time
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

A drone runs vehicle, localization, planning, system and the zenoh bridge. The payload
runs only vehicle, system and the bridge, and pulls only those: `castor-update` reads the
role from robot.yaml and sets the compose profile.

**Switch one component** (in a Pi's own view) is a deploy of the Pi's current release
with that one image exchanged: the same gate, pull first, and only that container
restarts (the zenoh bridge restarts with it). Deploy one full release first. A version
built with other ROS messages than the rest is marked "other messages" and cannot be
chosen, because the components would not understand each other: deploy a whole release
instead. The version that ran before stays on the Pi, so
switching back needs no download; older ones are removed.

Native, without Docker:

    cd gcs
    ./setup.sh        # once, needs internet
    ./swarm-gcs

See `gcs/README.md` and `firmware/README.md`.

## Network

NETID 37, NODECOUNT 5, base is node 0 (broadcast), drone N = node N = `MAV_SYS_ID` N. 57600 baud, AIR_SPEED 64, TXPOWER 20. Strict time slots with a 1.6x base window.
