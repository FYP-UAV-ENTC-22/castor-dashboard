#!/bin/bash
# Starts the dashboard, or runs the command given (docker run <image> <cmd> for debugging).
set -euo pipefail

STATE="${CASTOR_STATE_DIR:-${HOME:-/root}/.castor}"
export CASTOR_STATE_DIR="$STATE"
mkdir -p "$STATE/dashboard" 2>/dev/null || true

# Without the launcher's mount, the state folder is inside the container: it works, and
# everything in it (settings, telemetry logs) is gone when the container stops. A folder
# on the same device as its parent is not a mount point.
dev() { stat -c %d "$1" 2>/dev/null || echo "?"; }
if [ "$(dev "$STATE")" != "?" ] && [ "$(dev "$STATE")" = "$(dev "$(dirname "$STATE")")" ]; then
    echo "WARNING: $STATE is not mounted from the host; settings and logs are lost when" >&2
    echo "         this container stops. Start it with scripts/run_dashboard.sh." >&2
fi

# Run as the host user (launcher: --user uid:gid): give that uid a name and the host's
# $HOME in this container's passwd/group. ssh, for one, takes ~ from passwd, not $HOME.
uid="$(id -u)" gid="$(id -g)" name="${USER:-castor}"
if [ "$uid" != 0 ] && [ -w /etc/passwd ] && [ "$(getent passwd "$uid" | cut -d: -f6)" != "$HOME" ]; then
    { grep -v "^[^:]*:[^:]*:$uid:" /etc/passwd || true; echo "$name:x:$uid:$gid:$name:$HOME:/bin/bash"; } > "/tmp/passwd.$$"
    cat "/tmp/passwd.$$" > /etc/passwd && rm -f "/tmp/passwd.$$"
fi
if [ "$gid" != 0 ] && [ -w /etc/group ] && ! getent group "$gid" >/dev/null; then
    echo "$name:x:$gid:" >> /etc/group
fi
# The launcher gives the groups as numbers. QGroundControl looks for its user's name in /etc/group and
# says that the serial ports are closed to it if it is not there.
if [ -w /etc/group ] && id -G | tr ' ' '\n' | grep -qx "$(getent group dialout | cut -d: -f3)" && ! getent group dialout | grep -qw -- "$name"; then
    sed -E "s/^(dialout:[^:]*:[^:]*:)(.+)$/\1\2,$name/; s/^(dialout:[^:]*:[^:]*:)$/\1$name/" /etc/group > "/tmp/group.$$"
    cat "/tmp/group.$$" > /etc/group && rm -f "/tmp/group.$$"
fi

# Qt wants a private runtime directory.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp/runtime-$(id -u)}"
mkdir -p -m 0700 "$XDG_RUNTIME_DIR" 2>/dev/null || true

# --dev: run the code from the mounted checkout instead of the copy in the image.
if [ -n "${CASTOR_DASHBOARD_SRC:-}" ]; then
    if [ -d "$CASTOR_DASHBOARD_SRC/swarmgcs" ]; then
        export PYTHONPATH="$CASTOR_DASHBOARD_SRC"
        cd "$CASTOR_DASHBOARD_SRC"
        echo "dev: running the code in $CASTOR_DASHBOARD_SRC"
    else
        echo "WARNING: CASTOR_DASHBOARD_SRC=$CASTOR_DASHBOARD_SRC has no swarmgcs/; using the image's code" >&2
    fi
fi

echo "castor-dashboard ${CASTOR_DASHBOARD_REVISION:-unknown}, state in $STATE"
if [ "$#" -gt 0 ]; then
    exec "$@"
fi
exec python3 -m swarmgcs
