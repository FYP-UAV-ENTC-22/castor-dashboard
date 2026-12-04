# castor-dashboard: the ground station app as one image. Pull and start it with
# scripts/run_dashboard.sh; build it with scripts/build_image.sh (or CI).
#
# The app runs as the host user with the host's X display, sound, serial ports,
# Docker and SSH keys handed in by the launcher. Everything it keeps lives in the
# mounted state folder (CASTOR_STATE_DIR, default ~/.castor) and, for what the team
# shares, in the checkout's fleet/ folder (CASTOR_FLEET_DIR), never in the image.

# The spoken-callout voice (piper, en_US ljspeech medium), checked by hash. A local build
# can hand in files already downloaded: --build-context voice=<dir> (build_image.sh --voice-dir).
FROM scratch AS voice
ADD --checksum=sha256:6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22 \
    https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ljspeech/medium/en_US-ljspeech-medium.onnx /
ADD --checksum=sha256:141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860 \
    https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ljspeech/medium/en_US-ljspeech-medium.onnx.json /

# QGroundControl for the QGC page (qgcwin.py): its released program, unchanged, unpacked because
# the container cannot mount an AppImage. Its source and licences (Apache 2.0 or GPL 3):
# https://github.com/mavlink/qgroundcontrol/tree/v5.1.5
FROM ubuntu:24.04 AS qgc
ADD --checksum=sha256:9a47e4cf269d9e4f897f582f6b19aa7ebf1e9e67c9d68a532a45b541354bc344 \
    https://github.com/mavlink/qgroundcontrol/releases/download/v5.1.5/QGroundControl-x86_64.AppImage /q/QGC.AppImage
RUN cd /q && chmod +x QGC.AppImage && ./QGC.AppImage --appimage-extract >/dev/null && chmod -R a+rX squashfs-root && rm QGC.AppImage

FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/opt/castor-dashboard/gcs \
    QT_X11_NO_MITSHM=1 \
    CASTOR_VOICE_MODEL=/opt/castor-dashboard/voice/en_US-ljspeech-medium.onnx

# Qt's xcb platform plugin and Mesa (software GL works without a GPU; /dev/dri gives
# hardware GL), sound playback (paplay to the host's PipeWire/Pulse socket), .local
# names through the host's avahi socket, SSH for the fleet, and the Docker CLI (not used
# yet: release images are downloaded and handed to the Pis without it, see store.py).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 python3-venv ca-certificates curl gnupg \
        libgl1 libegl1 libgl1-mesa-dri libglx-mesa0 libglib2.0-0t64 libdbus-1-3 \
        libfontconfig1 libfreetype6 fontconfig fonts-dejavu-core \
        libxkbcommon0 libxkbcommon-x11-0 libx11-6 libx11-xcb1 libxext6 libxrender1 \
        libxi6 libxcursor1 libxrandr2 libxfixes3 libsm6 libice6 \
        libxcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 \
        libxcb-render-util0 libxcb-shape0 libxcb-shm0 libxcb-sync1 libxcb-xfixes0 \
        libxcb-xinerama0 libxcb-xkb1 libxcb-util1 \
        pulseaudio-utils libnss-mdns openssh-client \
    && install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --batch --dearmor -o /etc/apt/keyrings/docker.gpg \
    && . /etc/os-release \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" \
        > /etc/apt/sources.list.d/docker.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends docker-ce-cli \
    && apt-get clean && rm -rf /var/lib/apt/lists/* \
    && grep -q mdns4_minimal /etc/nsswitch.conf

# The UI font (Open Sans), and iw for the laptop's Wi-Fi name and signal. The base image's own uid-1000 user goes: the launcher runs the
# container as the host user, and the entrypoint writes that user (name, uid, $HOME) into
# the container's passwd, so ssh finds ~/.ssh (it reads the home from passwd, not $HOME).
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-open-sans iw \
    && apt-get clean && rm -rf /var/lib/apt/lists/* \
    && userdel -r ubuntu \
    && chmod 0666 /etc/passwd /etc/group

COPY --from=qgc /q/squashfs-root /opt/qgc

COPY gcs/requirements.txt /tmp/requirements.txt
RUN python3 -m venv /opt/venv \
    && grep -v '^pytest' /tmp/requirements.txt > /tmp/req.txt \
    && pip install --no-cache-dir -r /tmp/req.txt \
    && rm /tmp/requirements.txt /tmp/req.txt

COPY --from=voice /en_US-ljspeech-medium.onnx /en_US-ljspeech-medium.onnx.json /opt/castor-dashboard/voice/
COPY gcs/swarmgcs /opt/castor-dashboard/gcs/swarmgcs
COPY docker/entrypoint.sh /usr/local/bin/castor-dashboard-entrypoint
WORKDIR /opt/castor-dashboard/gcs

ARG REVISION=unknown
LABEL org.opencontainers.image.title="castor-dashboard" \
      org.opencontainers.image.description="CASTOR ground station: telemetry, RTK corrections, fleet deployment" \
      org.opencontainers.image.source="https://github.com/FYP-UAV-ENTC-22/castor-dashboard" \
      org.opencontainers.image.revision="${REVISION}"
ENV CASTOR_DASHBOARD_REVISION=${REVISION}

ENTRYPOINT ["castor-dashboard-entrypoint"]
