#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
task_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
image=""; kernel_volume=""; artifacts=""; dependency=""; output=""
while (($#)); do
  case "$1" in
    --runtime-image) image=$2;; --kernel-volume) kernel_volume=$2;;
    --artifacts) artifacts=$2;; --dependency-release) dependency=$2;; --output) output=$2;;
    *) echo "Unknown option: $1" >&2; exit 2;;
  esac
  shift 2
done
test -n "$image" && test -n "$kernel_volume" && test -n "$artifacts" && test -n "$dependency" && test -n "$output"
case "$image" in sha256:*) ;; *) exit 2;; esac
case "$output" in build/*) ;; *) exit 2;; esac
case "$output" in *../*|*/..|*:*|*,*) exit 2;; esac
artifacts=$(CDPATH= cd -- "$artifacts" && pwd -P)
dependency=$(CDPATH= cd -- "$dependency" && pwd -P)
test -f "$dependency/completion.json"
# Check overrides before the first Docker invocation. Checking only the saved
# context can miss DOCKER_HOST; reject nonlocal overrides conservatively even
# when DOCKER_CONTEXT would take precedence.
if [[ -n "${DOCKER_HOST:-}" ]]; then
  case "$DOCKER_HOST" in unix://*) ;; *) echo 'Local Docker required: non-Unix DOCKER_HOST' >&2; exit 2;; esac
fi
context=$(docker context show)
endpoint=$(docker context inspect "$context" --format '{{.Endpoints.docker.Host}}')
case "$endpoint" in unix://*) ;; *) echo 'Local Docker required' >&2; exit 2;; esac
test "$(docker image inspect "$image" --format '{{.Id}}')" = "$image"
docker volume inspect "$kernel_volume" >/dev/null
python3 - "$task_root" "$output" <<'PY'
from pathlib import Path
import sys
root=Path(sys.argv[1]).resolve(); path=root/sys.argv[2]
if path.exists() or path.is_symlink() or root/'build' not in path.resolve().parents:
    raise SystemExit('Require new output contained by build/')
path.mkdir(parents=True)
PY
parent=$(git -C "$task_root" rev-parse HEAD)
docker run --rm -i --network none --cpus 2 --memory 2g --workdir /work \
  -v "$task_root:/work:ro" -v "$task_root/$output:/work/$output" \
  -v "$artifacts:/inputs:ro" -v "$dependency:/dependency-release:ro" \
  -v "$kernel_volume:/kernel-work:ro" \
  -e "REPAIR_OUTPUT=/work/$output" -e "REPAIR_RUNTIME=$image" \
  -e "REPAIR_KERNEL_VOLUME=$kernel_volume" -e "REPAIR_PARENT=$parent" \
  --entrypoint python3 "$image" -B -m experiments.short_pulse_repair.run
