# castor-dashboard

The CASTOR ground station, checked out by [castor-main](https://github.com/FYP-UAV-ENTC-22/castor-main) at `castor-dashboard/`. Ground side of a multi-drone system: one base radio broadcasts RTK corrections to all drones and receives telemetry from every drone on the same network.

| Folder | Contents |
|---|---|
| `gcs/` | Ground station application; `gcs/swarmgcs/pi/` holds what it installs on or runs on a Pi (`setup`, `castor-update`, `castor-stack.service`, `fc-check`, `desktop`) |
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
| `~/.castor/` (`CASTOR_STATE_DIR`), this laptop only | `dashboard/` (settings, telemetry logs, voice cache, the drones' parameters), `releases/` (lists), `images/` (the images of downloaded releases), `qgc/` (QGroundControl's settings, logs and maps), `fleet/ssh/` (this laptop's private key), `fleet/logs/` |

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
Fleet page) for all of them. The top bar shows this laptop's network and how many Pis
are connected.

**Network interface.** Click the network name in the top bar to choose which adapter
reaches the Pis, for example when the built-in Wi-Fi has the internet and a USB adapter
is on the Pis' network. "Automatic" leaves it to the laptop's routes. The choice covers
everything that goes to the Pis (status, logs, deploys, terminals) and is remembered.
Downloads from GHCR and the RTK base station always follow the laptop's routes. The
dashboard does not join a Wi-Fi network: do that in the desktop's settings.

**Add, edit, remove a Pi.** Press Add Pi, or click a card and press Edit or Remove from
the list. Removing changes nothing on the Pi. The list is `fleet/fleet.json`; each entry
names only what differs from the convention: drone N is `droneN.local`, user `droneN`,
slot N (the same slot and colour as on the Fly page). Every other Pi has the role `test`
and its own name, user, id and namespace. The payload has no Pi and is not on this page:
its ESP32 ([castor-payload](https://github.com/FYP-UAV-ENTC-22/castor-payload)) is the
access point the Pis and this laptop join, so images reach the Pis through it, and its
status comes over LoRa to the Control page. LoRa carries that status only, never images.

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

**Restart and shut down** a Pi from its card ("This Pi") or with the buttons in its own
view; both ask once more. The card says when the Pi is back, or that it is gone. A Pi that
was shut down starts again only by hand: its button (Pi 5), or power off and on. Both are
refused while that drone's telemetry says armed, while the Pi's update gate says no, and
during a deploy. If the Pi's `sudo` wants a password, the card asks for it once and writes
a rule (`/etc/sudoers.d/zz-castor-power`) that lets the Pi's user run these two commands,
and nothing else, without it. Set up writes the same rule.

**FC check** (on each card) shows what the Pi receives from its flight controller; the
received data is in the log view as `fc` lines. It only listens
(`gcs/swarmgcs/pi/fc-check`), in one of two ways:

- `fc.enabled: false`: it opens the port read-only for a few seconds and reports the
  UART's transmit counter to show nothing was sent. "DDS client heard" is the normal
  result: PX4's uXRCE-DDS client asks for an agent once per second, and sends no data
  until the stack answers. A port still set to MAVLink is recognised too. "silent" means
  no byte arrived: the FC is off, not wired, or its port sends nothing.
- `fc.enabled: true`: the stack owns the port, so the check subscribes to the PX4 topics
  inside the vehicle container for a few seconds and lists each topic's rate and the
  latest attitude, IMU, position, battery, GPS and status values. It runs at the lowest
  CPU priority and may lose samples.

### Set up a Pi, deploy a release

A Pi changes only when you press one of these.

**Set up** (on the card of a Pi that is not set up yet, once per Pi; asks for the
Pi user's password, which goes to `sudo` and is not stored) runs
`gcs/swarmgcs/pi/setup` on the Pi: Docker Engine if missing (needs internet once),
the docker and dialout groups, `/etc/castor/robot.yaml` written from the naming
convention (drone N: id N, namespace `droneN`, team size and slot from the team below; the FC link off), `stack.env`, `/var/lib/castor/{setup,models,releases}` (an empty `setup` folder: a setup exported there overrides the release's) and
`castor-stack.service`, which starts the deployed release at boot and never pulls. It also
writes the rule for Restart and Shut down, and installs a VNC server for the Desktop page
if the Pi has a desktop but none (needs internet once). On
a Pi 5 drone it also enables UART0 on GPIO 14/15 (the FC's TELEM port) in
`/boot/firmware/config.txt` if no uart0 overlay is there (a dated backup stays; the
card then asks for a reboot), and names that UART `/dev/castor-fc` by its hardware
address, whatever its `ttyAMA` number; robot.yaml uses that name. An existing robot.yaml is kept unless you
choose to replace it (a dated backup stays). `fleet.json` may set `id`, `namespace`,
`team_size`, `team_index`, `hardware` and `fc` per Pi. Set up is safe to run again:
"Set up again" in the Pi's own view.

**Versions.** Each component has its own three-number version, set by hand in
castor-main's `components/<c>/VERSION`: 1.0.1 to 1.0.2 is a bug fix, 1.0.1 to 1.1.0 a
feature, 1.0.1 to 2.0.0 a major release. A published version never changes.

**The team.** The drone cards, their MAVLink IDs and the payload FC's ID come from the
castor-main setup (castor-main `setups/README.md`), read when the dashboard starts. If the
dashboard runs inside a castor-main checkout (`run_dashboard.sh` finds and mounts it), the
checkout's `setups/ACTIVE` decides; otherwise the setup of the newest release made on this
laptop; otherwise drones 1 to 3 and the payload FC at 4. Setup's Team row says which one, and
the log says so at start. A setup gives drones IDs 1 to 8 and the payload FC ID 9, so the
payload FC's `SYSID_THISMAV` must be 9 before it shows on its card.

**A release** is one castor-main commit on main: the version of each component at that
commit, `castor-setup` (the setup and its policy, when the commit has `setups/`) and the
zenoh bridge, each image by digest, the stack's compose file, the setup's `setup.yaml` and
the Pi scripts. The strip under the cards lists them by date and versions. The dashboard makes
`~/.castor/releases/castor-release-<rev>.tar.gz` the first time you use a release: a
list of a few KB, with no image in it.

**Images go to this laptop once, and from here to every Pi.** "Download to this laptop"
gets a release's images (the Pis' arm64 build) from GHCR into `~/.castor/images`; Deploy
does it by itself if it was not done. Every file is checked against its hash, layers that
images share are kept once, and a download that breaks goes on where it stopped. After
that this laptop needs no internet to deploy the release. The Pis never need it: each
copies the images over the SSH connection of the deploy, from a small read-only registry
the dashboard runs on this laptop's 127.0.0.1 (nothing listens on the network). "Delete"
removes a release's images from this laptop, except those another downloaded release
shares; the Pis keep theirs.

**Deploy** works in two steps: every chosen Pi gets the release in
`/var/lib/castor/releases/<rev>/` and copies the images it lacks; only if all of them
succeed do they restart. Keep the dashboard open while they copy: the images come
through it. If a Pi drops off the Wi-Fi, the copy waits for it and goes on. Each Pi runs the release's own `castor-update` there, which refuses
unless the update gate (written by the system container) says `allow`, restarts only
the containers whose image changed, points `/var/lib/castor/current` at the release
and logs to `/var/log/castor/deployments.log`. The restart runs detached on the Pi, so a
Wi-Fi drop does not stop it. Output shows in the Pi's log view as `setup` and
`deploy` lines. On a Pi, `castor-update --check` shows what would change and
`castor-update <rev>` deploys by hand a release whose images are there (`--force` skips
the gate, for recovery only). To let a Pi with internet download images itself, name the
registry: `castor-update --from ghcr.io/fyp-uav-entc-22 <rev>`.

Every Pi runs vehicle, localization, planning, system and the zenoh bridge.

**Switch one component** (in a Pi's own view) is a deploy of the Pi's current release
with that one image exchanged: the same gate, pull first, and only that container
restarts (the zenoh bridge restarts with it). Deploy one full release first. A version
built with other ROS messages than the rest is marked "other messages" and cannot be
chosen, because the components would not understand each other: deploy a whole release
instead. The version that ran before stays on the Pi, so
switching back copies nothing; older ones are removed. Without internet the versions
offered are those on this laptop or on the Pi.

## Terminal page

SSH terminals to the Pis inside the window, one at a time with tabs or all side by side.
Open one here, or from a Pi's card. It logs in with this laptop's fleet key (or your SSH
agent) and the same host key check as the Fleet page; a Pi that accepts neither asks for
its password in the terminal. Full-screen programs (`htop`, `nano`, `vim`, `tmux`) work.

| Key | Does |
|---|---|
| Ctrl+Shift+C, Ctrl+Shift+V | Copy the marked text, paste. The middle mouse button pastes what is marked |
| Shift+PageUp, Shift+PageDown, wheel | Scroll back |
| Ctrl+plus, Ctrl+minus, Ctrl+0 | Text size |
| Shift+drag | Mark text in a program that uses the mouse itself |

Closing a terminal ends what runs in it; use `tmux` on the Pi for work that must go on.
Deploys and logs have their own connection and are not affected. When a connection ends,
Enter connects again. Nothing typed or shown is written to a log.

## Desktop page

A Pi's desktop inside the window, with mouse and keys. Open it here or from a Pi's card; one
Pi at a time. It needs somebody logged in to a desktop on the Pi (automatic login is
enough, no monitor):

| Desktop on the Pi | Needs |
|---|---|
| Raspberry Pi OS (labwc, wayfire) | `wayvnc`, which it brings along |
| Ubuntu (GNOME) | `x11vnc`, and `WaylandEnable=false` in `/etc/gdm3/custom.conf`: GNOME on Wayland cannot be shown |

The picture comes over SSH, with the same key and host key check as the rest. The dashboard
starts a VNC server on the Pi for as long as you look; it listens on a socket only that user
can open, so the Pi opens no port and no VNC password is needed. A Pi without a monitor takes
the size of the window, and gets its own back when you close it.

**It shares the Wi-Fi with the drones**, so it holds back. "At most" sets the limit, 1 Mbit/s
counts while a drone is armed, and nothing is sent while another page is shown. "Exact" is
the smaller and sharper one for windows and text, "JPEG" for photos and video. "Looking only"
keeps your mouse and keys to yourself.

## QGC page: QGroundControl for every drone

QGroundControl itself, in the window. It starts when you open its page, shows all drones
at once through the dashboard's one base radio, and ends with the dashboard. The image holds
its released program, unchanged ([source and licence](https://github.com/mavlink/qgroundcontrol/tree/v5.1.5)).
It needs an X11 screen; on Wayland, start your own QGroundControl next to the dashboard: it
finds the drones by itself on UDP port 14550. Do not run both, and do not connect either to
the radio: the dashboard holds that port, and the one in the window does not look for radios.

A flight controller on this laptop's USB is another matter: QGroundControl connects to it
directly, with all it can do, arming included. The table below is only about the radio.

**What it may send by radio** is chosen at the top of its page, or in Setup:

| Setting | QGroundControl can |
|---|---|
| Nothing (default) | Look: the telemetry is copied to it, nothing goes back |
| Questions | Also show the parameters, missions, geofences and rally points of every drone |
| Questions and parameters | Also change parameters, on a drone that is disarmed and in contact |
| Also calibration and restart | Also calibrate the sensors and the remote control, and restart the flight controller, on a drone that is disarmed and in contact |

Everything else is refused, whatever the setting: arming, flight modes, take-off, go to,
changing missions, motor tests, calibrating the motor controllers, files. The calibration is made for PX4:
on a flight controller with ArduCopter some kinds need commands that are refused. QGroundControl shows that the
command was denied, and the Fly page's messages say what it tried. Every change of a
parameter is in the messages and in the telemetry log.

**Parameters** are loaded by the dashboard, not by QGroundControl, which would fill the
radio and stop the telemetry. The dashboard asks every drone for a few at a time, beside
its telemetry, the first time QGroundControl wants them. That takes minutes; its page shows how
far it is. The copy stays in `~/.castor/dashboard/params/`, and after that one question per
drone tells whether it is still right. If QGroundControl gave up waiting during the first
load, press Refresh in its parameter tools once the load is done.

RTK corrections and the ground station's heartbeat always go before anything
QGroundControl asks.

## Without Docker

    cd gcs
    ./setup.sh        # once, needs internet
    ./swarm-gcs

See `gcs/README.md` and `firmware/README.md`.

## Network

NETID 37, NODECOUNT 5, base is node 0 (broadcast), drone N = node N = `MAV_SYS_ID` N. 57600 baud, AIR_SPEED 64, TXPOWER 20. Strict time slots with a 1.6x base window.
