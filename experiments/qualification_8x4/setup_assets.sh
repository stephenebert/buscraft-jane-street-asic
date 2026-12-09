#!/usr/bin/env bash
# Fetch the tool revisions used by the qualified 8x4 layout into a new directory.
set -euo pipefail
assets=${1:?usage: setup_assets.sh NEW_DIRECTORY}
mkdir "$assets"
assets=$(cd "$assets" && pwd)
mkdir -p "$assets/upstream" "$assets/official-pdk"
fetch_pin() {
    git init -q "$assets/upstream/$1"
    git -C "$assets/upstream/$1" fetch --depth=1 "https://github.com/$2.git" "$3"
    git -C "$assets/upstream/$1" checkout --detach FETCH_HEAD
}
fetch_pin template TinyTapeout/ttihp-verilog-template 4b1204ab387b5ab94db1d57067051d8d89a2f83c
fetch_pin action TinyTapeout/tt-gds-action e7a50f8f46f9f8df4b2c9935bfeb1cbc6b6ae4f6
fetch_pin tt TinyTapeout/tt-support-tools 0922544e6c7f6126047c3fba720b0437fa32a1b8
image=ghcr.io/librelane/librelane@sha256:af2405f5d48d8fe14d406ecce913811177a95e365e3b625859677307cace2469
docker pull --platform linux/arm64 "$image"
docker run --rm -v "$assets/official-pdk:/pdk" --entrypoint ciel "$image" \
    enable --pdk ihp-sg13cmos5l --pdk-root /pdk 89d42ee6d2fd9b50b86a1aada6fee6673c3e6008
"${PYTHON:-python3}" -m venv "$assets/tt-env"
"$assets/tt-env/bin/python" -m pip install -r "$assets/upstream/tt/requirements.txt"
