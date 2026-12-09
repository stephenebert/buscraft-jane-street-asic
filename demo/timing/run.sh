#!/bin/sh
# Build a local runtime, then reproduce the three SPI scenes without network access.
set -eu

if [ "$#" -ne 0 ]; then
    printf 'Usage: %s\n' "$0" >&2
    exit 2
fi

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo_dir=$(CDPATH= cd -- "$script_dir/../.." && pwd)
image_name=protocol-timing-demo:python3.11.14

command -v docker >/dev/null 2>&1 || {
    printf 'Docker is required for this command. Native instructions: %s/README.md\n' "$script_dir" >&2
    exit 2
}
docker info >/dev/null

# Only this small directory is the build context. No repository source is copied.
docker build --file "$script_dir/Dockerfile" --tag "$image_name" "$script_dir"

mkdir -p "$repo_dir/build"
output_parent=$(mktemp -d "$repo_dir/build/submission-demo-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
docker image inspect "$image_name" > "$output_parent/container-image.json"
printf 'Fresh output directory: %s/result\n' "$output_parent"

# /output/result deliberately does not exist: run.py rejects existing output.
# Source and the container filesystem are read-only. Hide earlier build artifacts,
# including host-platform simulator helpers; new evidence is mounted separately.
docker run --rm --user 0:0 --network none --read-only \
    --tmpfs /tmp:rw,nosuid,nodev,size=256m \
    --tmpfs /work/build:ro,nosuid,nodev,size=1m \
    --mount "type=bind,source=$repo_dir,target=/work,readonly" \
    --mount "type=bind,source=$output_parent,target=/output" \
    --workdir /work \
    --env PYTHONDONTWRITEBYTECODE=1 \
    "$image_name" python /work/demo/timing/run.py --output-dir /output/result

printf '\nOpen the generated demonstration: %s/result/index.html\n' "$output_parent"
printf 'Machine-readable evidence: %s/result/report.json\n' "$output_parent"
