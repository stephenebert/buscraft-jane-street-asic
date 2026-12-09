#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
task_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
image=""; original=""; new=""; artifacts=""; dependency=""; output=""
while (($#)); do
  case "$1" in
    --runtime-image) image=$2;; --original-volume) original=$2;; --new-volume) new=$2;;
    --artifacts) artifacts=$2;; --dependency-release) dependency=$2;; --output) output=$2;;
    *) echo "Unknown option $1" >&2;exit 2;;
  esac
  shift 2
done
test -n "$image" && test -n "$original" && test -n "$new" && test -n "$artifacts" && test -n "$dependency" && test -n "$output"
test "$original" != "$new"
case "$image" in sha256:*) ;; *) exit 2;; esac
case "$output" in build/*) ;; *) exit 2;; esac
case "$output" in *../*|*/..|*:*|*,*) exit 2;; esac
case "$new" in buscraft-both-edge-*) ;; *) exit 2;; esac
if [[ -n "${DOCKER_HOST:-}" ]]; then
  case "$DOCKER_HOST" in unix://*) ;; *) echo 'Nonlocal DOCKER_HOST rejected' >&2;exit 2;; esac
fi
context=$(docker context show)
endpoint=$(docker context inspect "$context" --format '{{.Endpoints.docker.Host}}')
case "$endpoint" in unix://*) ;; *) echo 'Local Docker required' >&2;exit 2;; esac
test "$(docker image inspect "$image" --format '{{.Id}}')" = "$image"
docker volume inspect "$original" >/dev/null
if docker volume inspect "$new" >/dev/null 2>&1; then echo 'Refusing existing new volume' >&2;exit 2;fi
artifacts=$(CDPATH= cd -- "$artifacts" && pwd -P)
dependency=$(CDPATH= cd -- "$dependency" && pwd -P)
test -f "$dependency/completion.json"
python3 - "$task_root" "$output" <<'PY'
from pathlib import Path
import sys
root=Path(sys.argv[1]).resolve();path=root/sys.argv[2]
if path.exists() or path.is_symlink() or root/'build' not in path.resolve().parents:raise SystemExit('Need new output inside build/')
path.mkdir(parents=True)
PY
docker volume create "$new" > "$task_root/$output/new-volume.txt"
parent=$(git -C "$task_root" rev-parse HEAD)
docker run --rm -i --network none --cpus 2 --memory 3g --workdir /work \
  -v "$task_root:/work:ro" -v "$task_root/$output:/work/$output" \
  -v "$artifacts:/inputs:ro" -v "$dependency:/dependency-release:ro" \
  -v "$original:/original-kernel:ro" -v "$new:/kernel-work" \
  -e "BOTH_EDGE_OUTPUT=/work/$output" -e "BOTH_EDGE_RUNTIME=$image" \
  -e "BOTH_EDGE_ORIGINAL_VOLUME=$original" -e "BOTH_EDGE_NEW_VOLUME=$new" \
  -e "BOTH_EDGE_PARENT=$parent" --entrypoint python3 "$image" -B -m experiments.both_edge_repair.prepare
