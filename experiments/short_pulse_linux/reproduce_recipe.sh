#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Full Linux + concurrent/isolated UART for an explicit, frozen recipe.
set -euo pipefail
task_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
image=""; kernel_volume=""; artifacts=""; dependency_binding=""; output=""; recipe=""; jobs=2; prepare_only=0
while (($#)); do
  case "$1" in
    --prepare-only) prepare_only=1; shift ;;
    --runtime-image|--kernel-volume|--artifacts|--dependency-binding|--output|--recipe|--jobs)
      if (($# < 2)); then echo "Missing value for $1" >&2; exit 2; fi
      case "$1" in
        --runtime-image) image=$2 ;; --kernel-volume) kernel_volume=$2 ;;
        --artifacts) artifacts=$2 ;; --dependency-binding) dependency_binding=$2 ;;
        --output) output=$2 ;; --recipe) recipe=$2 ;; --jobs) jobs=$2 ;;
      esac
      shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done
if [[ -z "$image" || -z "$kernel_volume" || -z "$artifacts" || -z "$dependency_binding" || -z "$output" || -z "$recipe" ]]; then
  echo "Usage: reproduce_recipe.sh --recipe FILE.json --runtime-image sha256:... --kernel-volume NAME --artifacts ABSOLUTE_DIRECTORY --dependency-binding /path/to/completion.json --output build/NEW_DIRECTORY [--jobs 1|2|3] [--prepare-only]" >&2
  exit 2
fi
case "$jobs" in 1|2|3) ;; *) echo "Invalid jobs" >&2; exit 2 ;; esac
case "$output" in build/*) ;; *) echo "Output must be relative to this checkout under build/" >&2; exit 2 ;; esac
case "$output" in *../*|*/..|*:*|*,*) echo "Unsafe output path" >&2; exit 2 ;; esac
case "$image" in sha256:*) ;; *) echo "An immutable runtime image ID is required" >&2; exit 2 ;; esac
artifacts=$(CDPATH= cd -- "$artifacts" && pwd -P)
test -f "$dependency_binding"
dependency_root=$(CDPATH= cd -- "$(dirname -- "$dependency_binding")" && pwd -P)
if [[ $(basename -- "$dependency_binding") != completion.json ]]; then
  echo "Dependency binding must be a completed consolidated release's completion.json" >&2; exit 2
fi
test -f "$recipe"
recipe_directory=$(CDPATH= cd -- "$(dirname -- "$recipe")" && pwd -P)
recipe="$recipe_directory/$(basename -- "$recipe")"
case "$task_root:$artifacts:$dependency_root:$recipe" in *,*) echo "Mount paths cannot contain commas" >&2; exit 2 ;; esac
python3 -B "$task_root/experiments/short_pulse_linux/recipe.py" validate "$recipe" >/dev/null
python3 - "$task_root" "$output" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1]).resolve()
output = root/sys.argv[2]
if output.exists() or output.is_symlink():
    raise SystemExit('Refusing existing output')
if root/'build' not in output.resolve().parents:
    raise SystemExit('Output must resolve inside this checkout build directory')
PY
test -f "$artifacts/kernel-artifacts/Image"
test -d "$artifacts/driver-modules/complete_fix"
context=$(docker context show)
endpoint=$(docker context inspect "$context" --format '{{.Endpoints.docker.Host}}')
case "$endpoint" in unix://*) ;; *) echo "A local Unix-socket Docker context is required" >&2; exit 2 ;; esac
actual_image=$(docker image inspect "$image" --format '{{.Id}}')
test "$actual_image" = "$image"
docker volume inspect "$kernel_volume" >/dev/null
source_parent_commit=$(git -C "$task_root" rev-parse HEAD)
mkdir -p -- "$task_root/$output"
# Source checkout and dependencies are read-only; only the new output directory
# is writable. Neither a remote Docker host nor container networking is used.
docker run --rm -i --network none --cpus 6 --memory 5g --workdir /work \
  -v "$task_root:/work:ro" -v "$task_root/$output:/work/$output" \
  -v "$artifacts:/inputs:ro" -v "$dependency_root:/dependency-release:ro" \
  -v "$kernel_volume:/kernel-work:ro" -v "$recipe:/recipe-input.json:ro" \
  -e "SHORT_PULSE_OUTPUT=/work/$output" -e "SHORT_PULSE_RUNTIME=$image" \
  -e "SHORT_PULSE_KERNEL_VOLUME=$kernel_volume" -e "SHORT_PULSE_JOBS=$jobs" \
  -e "SHORT_PULSE_PREPARE_ONLY=$prepare_only" -e "SHORT_PULSE_SOURCE_PARENT=$source_parent_commit" \
  --entrypoint python3 "$image" -B -m experiments.short_pulse_linux.prepare_recipe
