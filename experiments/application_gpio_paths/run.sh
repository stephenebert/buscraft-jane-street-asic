#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
task_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
image=""; prepared=""; output=""
while (($#)); do
  case "$1" in --runtime-image) image=$2;; --prepared) prepared=$2;; --output) output=$2;; *) exit 2;; esac
  shift 2
done
test -n "$image" && test -n "$prepared" && test -n "$output"
case "$image" in sha256:*) ;; *) exit 2;; esac
case "$output" in build/*) ;; *) exit 2;; esac
case "$output" in *../*|*/..|*:*|*,*) exit 2;; esac
if [[ -n "${DOCKER_HOST:-}" ]]; then case "$DOCKER_HOST" in unix://*) ;; *) exit 2;; esac;fi
context=$(docker context show); endpoint=$(docker context inspect "$context" --format '{{.Endpoints.docker.Host}}')
case "$endpoint" in unix://*) ;; *) exit 2;; esac
test "$(docker image inspect "$image" --format '{{.Id}}')" = "$image"
prepared=$(CDPATH= cd -- "$prepared" && pwd -P);test -f "$prepared/preparation.json"
python3 - "$task_root" "$output" <<'PY'
from pathlib import Path
import sys
root=Path(sys.argv[1]).resolve();path=root/sys.argv[2]
if path.exists() or path.is_symlink() or root/'build' not in path.resolve().parents:raise SystemExit('Need new output inside build/')
path.mkdir(parents=True)
PY
parent=$(git -C "$task_root" rev-parse HEAD)
docker run --rm -i --network none --cpus 2 --memory 3g --workdir /work \
  -v "$task_root:/work:ro" -v "$task_root/$output:/work/$output" -v "$prepared:/prepared:ro" \
  -e "BOTH_EDGE_OUTPUT=/work/$output" -e "BOTH_EDGE_RUNTIME=$image" -e "BOTH_EDGE_PARENT=$parent" \
  --entrypoint python3 "$image" -B -m experiments.application_gpio_paths.run
