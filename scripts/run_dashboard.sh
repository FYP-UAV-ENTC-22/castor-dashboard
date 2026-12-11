#!/usr/bin/env bash
# Pull the castor-dashboard image and start it. Everything else (telemetry, RTK
# corrections, fleet deployment) is done from the dashboard window. Needs Docker, a
# desktop session and this checkout (castor-main's setup.sh fetches it); no Python or
# Qt install.
#
# The list of Pis, the team's public keys and the Pis' public host keys are in the
# checkout's fleet/ folder, tracked by git and mounted read-write: what you change in the
# window shows up in `git status`; commit it to share it. What belongs to this laptop
# alone (its private fleet key, settings, logs, releases and their images) stays in ~/.castor.
#
# Usage: scripts/run_dashboard.sh [--no-pull] [--foreground] [--dev] [--restart] [--stop]
#
#   --no-pull     use the image already on this machine (no internet needed)
#   --foreground  stay attached to this terminal (log here, Ctrl-C stops it)
#   --dev         run the code of the castor-dashboard checkout this script is in,
#                 instead of the copy in the image (edit, re-run, no rebuild)
#   --restart     replace a dashboard that is already running
#   --stop        stop the running dashboard and exit
#
# Environment:
#   CASTOR_DASHBOARD_IMAGE  image to run (default
#                           ghcr.io/fyp-uav-entc-22/castor-dashboard:$CASTOR_DASHBOARD_TAG)
#   CASTOR_DASHBOARD_TAG    default main (the latest merged build); sha-<rev> pins one
#   CASTOR_STATE_DIR        default ~/.castor: settings, logs, releases and their images,
#                           voice cache and this laptop's fleet key. Mounted at the same path, so a path means
#                           the same thing inside and outside the container.
#   CASTOR_REPO             a castor-main checkout, mounted read-only at the same path when
#                           it exists (default: the one around this checkout, else
#                           ~/development/castor-main). Its setups/ACTIVE lays out the
#                           drone cards (gcs/swarmgcs/team.py)
set -euo pipefail

NAME=castor-dashboard
TAG="${CASTOR_DASHBOARD_TAG:-main}"
IMAGE="${CASTOR_DASHBOARD_IMAGE:-ghcr.io/fyp-uav-entc-22/castor-dashboard:${TAG}}"
STATE="${CASTOR_STATE_DIR:-$HOME/.castor}"
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"

PULL=1 DETACH=1 DEV=0 RESTART=0 STOP=0
for a in "$@"; do
    case "$a" in
        --no-pull)    PULL=0 ;;
        --foreground) DETACH=0 ;;
        --dev)        DEV=1 ;;
        --restart)    RESTART=1 ;;
        --stop)       STOP=1 ;;
        -h|--help)    sed -n '2,/^set -euo/{/^set -euo/!p}' "$0" | sed 's/^# \?//'; exit 0 ;;
        *) echo "run_dashboard: unknown option '$a' (try --help)" >&2; exit 2 ;;
    esac
done

say() { printf '\033[1m>>> %s\033[0m\n' "$*"; }
die() { printf '\033[31m!!! %s\033[0m\n' "$*" >&2; exit 1; }

FLEET="$(cd "$HERE/../fleet" 2>/dev/null && pwd)" || die "No fleet/ folder next to this script: run it from a castor-dashboard checkout (git clone castor-main, then ./setup.sh)."

command -v docker >/dev/null || die "Docker is not installed (https://docs.docker.com/engine/install/)."
docker info >/dev/null 2>&1 || die "Cannot talk to Docker. Add yourself to the docker group (sudo usermod -aG docker \$USER), then log out and back in."

state_of() { docker ps -a --filter "name=^/${NAME}\$" --format '{{.State}}'; }

if [ "$STOP" -eq 1 ]; then
    if [ -n "$(state_of)" ]; then docker rm -f "$NAME" >/dev/null; say "Stopped $NAME."; else say "$NAME is not running."; fi
    exit 0
fi

case "$(state_of)" in
    running)
        if [ "$RESTART" -eq 0 ]; then
            say "$NAME is already running (its window may be behind others)."
            echo "    Replace it: $0 --restart     Stop it: $0 --stop"
            exit 0
        fi
        say "Replacing the running $NAME."; docker rm -f "$NAME" >/dev/null ;;
    "") ;;
    *)  docker rm -f "$NAME" >/dev/null ;;     # an old, stopped one
esac

[ -n "${DISPLAY:-}" ] || die "No DISPLAY: run this from a desktop session (not a plain SSH login)."
XAUTH="${XAUTHORITY:-$HOME/.Xauthority}"

mkdir -p "$STATE/dashboard" || die "Cannot create $STATE. Use a folder you own: CASTOR_STATE_DIR=<dir> $0"
# Until December 2026 the shared fleet files were in the state folder. Bring over what the checkout lacks.
for f in team_keys known_hosts; do
    if [ -f "$STATE/fleet/$f" ] && [ ! -f "$FLEET/$f" ]; then
        mv "$STATE/fleet/$f" "$FLEET/$f"; say "Moved $STATE/fleet/$f to $FLEET (tracked by git)."
    fi
done
if [ -f "$STATE/fleet/fleet.json" ]; then
    mv "$STATE/fleet/fleet.json" "$STATE/fleet/fleet.json.old"
    say "The list of Pis is now $FLEET/fleet.json (tracked by git). Your old one: $STATE/fleet/fleet.json.old"
fi
# First run after a native install: bring its settings along.
if [ ! -f "$STATE/dashboard/config.json" ] && [ -f "$HOME/.config/swarmgcs/config.json" ]; then
    cp -p "$HOME/.config/swarmgcs/config.json" "$STATE/dashboard/config.json"
    say "Copied the settings of the native install (~/.config/swarmgcs/config.json)."
fi

# The castor-main checkout around this one (castor-dashboard is its submodule), if any.
REPO="${CASTOR_REPO:-}"
if [ -z "$REPO" ]; then
    for c in "$HERE/../.." "$HOME/development/castor-main"; do
        if [ -f "$c/docker/docker-compose.prod.yml" ]; then REPO="$(cd "$c" && pwd)"; break; fi
    done
fi

if [ "$PULL" -eq 1 ]; then
    say "Pulling $IMAGE"
    docker pull "$IMAGE" || die "Pull failed. Offline? Re-run with --no-pull to use the image already here."
else
    docker image inspect "$IMAGE" >/dev/null 2>&1 || die "$IMAGE is not on this machine; run once without --no-pull."
    say "Using the local $IMAGE (--no-pull)"
fi

UID_="$(id -u)" GID_="$(id -g)"
ARGS=(
    --name "$NAME" --init
    --network host                      # MAVLink to QGC, the RTK base, SSH and zenoh to the drones
    --user "$UID_:$GID_"
    # A writable home owned by you. Without it the container's $HOME is only the root-owned
    # parent the daemon creates for the mounts below.
    --tmpfs "$HOME:rw,mode=0755,uid=$UID_,gid=$GID_"
    -e HOME="$HOME" -e USER="${USER:-$(id -un)}"
    -e CASTOR_STATE_DIR="$STATE"
    -v "$STATE:$STATE"
    -e CASTOR_FLEET_DIR="$FLEET"
    -e QT_X11_NO_MITSHM=1
    -e DISPLAY="$DISPLAY" -v /tmp/.X11-unix:/tmp/.X11-unix:rw
    -v /var/run/docker.sock:/var/run/docker.sock     # not used yet: release images need no Docker here (store.py)
    --group-add "$(stat -c %g /var/run/docker.sock)"
    # Serial radios come and go: give the whole /dev, but only ttyUSB (188), ttyACM (166) and
    # the GPU (226) are usable.
    -v /dev:/dev
    --device-cgroup-rule "c 188:* rmw" --device-cgroup-rule "c 166:* rmw" --device-cgroup-rule "c 226:* rmw"
)
for g in dialout video render; do
    gid="$(getent group "$g" | cut -d: -f3)"; [ -n "$gid" ] && ARGS+=( --group-add "$gid" )
done
[ -e "$XAUTH" ] && ARGS+=( -e XAUTHORITY="$HOME/.Xauthority" -v "$XAUTH:$HOME/.Xauthority:ro" )
[ -e /etc/localtime ] && ARGS+=( -v /etc/localtime:/etc/localtime:ro )
[ -d /run/udev ] && ARGS+=( -v /run/udev:/run/udev:ro )                       # serial port names
[ -S /run/avahi-daemon/socket ] && ARGS+=( -v /run/avahi-daemon/socket:/run/avahi-daemon/socket )  # droneN.local
PULSE="/run/user/$UID_/pulse/native"
[ -S "$PULSE" ] && ARGS+=( -e PULSE_SERVER="unix:$PULSE" -v "$PULSE:$PULSE" )   # spoken callouts
[ -d "$HOME/.ssh" ] && ARGS+=( -v "$HOME/.ssh:$HOME/.ssh:ro" )                 # your keys, for the fleet
# A key with a passphrase is only usable through your SSH agent (e.g. GNOME's keyring).
[ -S "${SSH_AUTH_SOCK:-}" ] && ARGS+=( -e SSH_AUTH_SOCK="$SSH_AUTH_SOCK" -v "$SSH_AUTH_SOCK:$SSH_AUTH_SOCK" )
[ -d "$HOME/.docker" ] && ARGS+=( -v "$HOME/.docker:$HOME/.docker:ro" )       # registry logins
[ -n "$REPO" ] && ARGS+=( -e CASTOR_REPO="$REPO" -v "$REPO:$REPO:ro" )
ARGS+=( -v "$FLEET:$FLEET" )            # inside the read-only checkout, writable

if [ "$DEV" -eq 1 ]; then
    SRC="$(cd "$HERE/../gcs" 2>/dev/null && pwd)" || die "--dev needs this script inside a castor-dashboard checkout."
    [ -d "$SRC/swarmgcs" ] || die "--dev: no $SRC/swarmgcs"
    ARGS+=( -e CASTOR_DASHBOARD_SRC="$SRC" -v "$SRC:$SRC:ro" )
    say "Dev mode: running the code in $SRC"
fi

if [ "$DETACH" -eq 0 ]; then
    [ -t 0 ] && ARGS+=( -it )
    exec docker run --rm "${ARGS[@]}" "$IMAGE"
fi

docker run -d "${ARGS[@]}" "$IMAGE" >/dev/null
sleep 3
if [ "$(state_of)" != running ]; then
    docker logs --tail 30 "$NAME" >&2 || true
    [ "$DEV" -eq 1 ] && say "A ModuleNotFoundError means $IMAGE is older than gcs/requirements.txt: scripts/build_image.sh, then CASTOR_DASHBOARD_TAG=local $0 --no-pull --dev"
    die "$NAME stopped right after starting (log above)."
fi
say "$NAME is running. This laptop's state: $STATE, the fleet: $FLEET"
echo "    Log: docker logs -f $NAME     Stop: $0 --stop"
