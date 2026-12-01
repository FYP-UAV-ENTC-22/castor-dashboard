#!/bin/sh
# One-time setup. Needs internet. Run it before going to the field.
set -e
cd "$(dirname "$(readlink -f "$0")")"; unset PYTHONPATH
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt
mkdir -p voice
for e in onnx onnx.json; do
  f=voice/en_US-ljspeech-medium.$e
  [ -s "$f" ] || curl -fL -o "$f" "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ljspeech/medium/en_US-ljspeech-medium.$e"
done
echo "Ready. Start with ./swarm-gcs"
