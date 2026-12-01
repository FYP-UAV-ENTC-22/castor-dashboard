#!/usr/bin/env bash
# Build the castor-dashboard image from this checkout, optionally push it.
#
#   scripts/build_image.sh [--tag T] [--push] [--voice-dir DIR]
#
#   --tag T          image tag (default local -> ghcr.io/fyp-uav-entc-22/castor-dashboard:local)
#   --push           push it to GHCR (needs `docker login ghcr.io` with write:packages)
#   --voice-dir DIR  take the two piper voice files from DIR instead of downloading
#                    them (63 MB); the Dockerfile's hashes still apply to the download only
#
# CI (.github/workflows/image.yml) publishes :main and :sha-<rev> on every push to main;
# use this for testing a change before it is merged:
#   scripts/build_image.sh && CASTOR_DASHBOARD_TAG=local scripts/run_dashboard.sh --no-pull
set -euo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
REPO_IMAGE="${CASTOR_DASHBOARD_REPO_IMAGE:-ghcr.io/fyp-uav-entc-22/castor-dashboard}"
TAG=local PUSH=0 EXTRA=()
while [ $# -gt 0 ]; do
    case "$1" in
        --tag)  TAG="$2"; shift 2 ;;
        --push) PUSH=1; shift ;;
        --voice-dir)
            for f in en_US-ljspeech-medium.onnx en_US-ljspeech-medium.onnx.json; do
                [ -s "$2/$f" ] || { echo "build_image: $2/$f missing" >&2; exit 2; }
            done
            EXTRA+=( --build-context "voice=$(cd "$2" && pwd)" ); shift 2 ;;
        -h|--help) sed -n '2,12p' "$0" | sed 's/^# \?//'; exit 0 ;;
        *) echo "build_image: unknown option '$1'" >&2; exit 2 ;;
    esac
done

REV="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
git -C "$ROOT" diff --quiet HEAD -- gcs docker 2>/dev/null || REV="$REV-dirty"
docker buildx build --load -f "$ROOT/docker/Dockerfile" --build-arg REVISION="$REV" "${EXTRA[@]}" \
    -t "$REPO_IMAGE:$TAG" "$ROOT"
echo ">>> built $REPO_IMAGE:$TAG ($REV)"
if [ "$PUSH" -eq 1 ]; then
    docker push "$REPO_IMAGE:$TAG"
fi
