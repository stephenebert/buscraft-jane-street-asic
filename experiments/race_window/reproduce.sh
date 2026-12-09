#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Rebuild this fixture, freeze inputs, execute the declared matrix, and audit it.
set -euo pipefail
task_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
image=""; kernel_volume=""; artifacts=""; dependency_binding=""; output=""; jobs=2; hardware_profile=legacy-v1; engine=0
while (($#)); do
  case "$1" in
    --runtime-image) image=$2; shift 2 ;;
    --kernel-volume) kernel_volume=$2; shift 2 ;;
    --artifacts) artifacts=$2; shift 2 ;;
    --dependency-binding) dependency_binding=$2; shift 2 ;;
    --output) output=$2; shift 2 ;;
    --jobs) jobs=$2; shift 2 ;;
    --hardware-profile) hardware_profile=$2; shift 2 ;;
    --engine) engine=$2; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done
if [[ -z "$image" || -z "$kernel_volume" || -z "$artifacts" || -z "$dependency_binding" || -z "$output" ]]; then
  echo "Usage: reproduce.sh --runtime-image sha256:... --kernel-volume NAME --artifacts ABSOLUTE_DIRECTORY --dependency-binding /path/to/completion.json --output build/NEW_DIRECTORY [--jobs 1|2|3] [--hardware-profile legacy-v1|flex-v2|flex-v3] [--engine 0|1]" >&2
  exit 2
fi
case "$hardware_profile:$engine" in legacy-v1:0|flex-v2:0|flex-v2:1|flex-v3:0|flex-v3:1) ;; *) echo "Invalid hardware profile/engine" >&2; exit 2 ;; esac
case "$jobs" in 1|2|3) ;; *) echo "Invalid jobs" >&2; exit 2 ;; esac
case "$output" in build/*) ;; *) echo "Output must be relative to this checkout under build/" >&2; exit 2 ;; esac
case "$output" in *../*|*/..|*:*|*,*) echo "Unsafe output path" >&2; exit 2 ;; esac
artifacts=$(CDPATH= cd -- "$artifacts" && pwd -P)
test -f "$dependency_binding"
dependency_root=$(CDPATH= cd -- "$(dirname -- "$dependency_binding")" && pwd -P)
if [[ $(basename -- "$dependency_binding") != completion.json ]]; then
  echo "Dependency binding must be a completed consolidated release's completion.json" >&2
  exit 2
fi
test -f "$artifacts/kernel-artifacts/Image"
test -d "$artifacts/driver-modules/complete_fix"
test ! -e "$task_root/$output"
context=$(docker context show)
endpoint=$(docker context inspect "$context" --format '{{.Endpoints.docker.Host}}')
case "$endpoint" in unix://*) ;; *) echo "A local Unix-socket Docker context is required" >&2; exit 2 ;; esac
actual_image=$(docker image inspect "$image" --format '{{.Id}}')
test "$actual_image" = "$image"
docker volume inspect "$kernel_volume" >/dev/null
mkdir -p -- "$task_root/$output"
docker run --rm -i --network none --cpus 6 --memory 5g --workdir /work \
  -v "$task_root:/work:ro" -v "$task_root/$output:/work/$output" -v "$artifacts:/inputs:ro" \
  -v "$dependency_root:/dependency-release:ro" \
  -v "$kernel_volume:/kernel-work:ro" \
  -e "RACE_WINDOW_OUTPUT=/work/$output" -e "RACE_WINDOW_RUNTIME=$image" \
  -e "RACE_WINDOW_KERNEL_VOLUME=$kernel_volume" -e "RACE_WINDOW_JOBS=$jobs" \
  -e "LINUX_HARDWARE_PROFILE=$hardware_profile" -e "LINUX_ENGINE=$engine" \
  --entrypoint python3 "$image" -B - <<'PY'
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, '/work')
from experiments.race_window.run import source_manifest
from tools.check_race_window_dependencies import verify as verify_dependencies, freeze_checker_sources

root = Path('/work')
output = Path(os.environ['RACE_WINDOW_OUTPUT'])
source = root/'experiments/race_window'
plan = source/'plan.json'
hardware_profile = os.environ['LINUX_HARDWARE_PROFILE']; engine = int(os.environ['LINUX_ENGINE'])
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def save(path, value): path.write_text(json.dumps(value, indent=2)+'\n')

# These are the predictions declared before the original sweep. Do not silently
# change their interpretation when reproducing; use a separate plan for new work.
if sha(plan) != '62563185b145b25fb38c5f84d976b199916c270d9e1b1424bc53e02e9f94d601':
    raise ValueError('plan changed; this reproducer only executes the original frozen grid')
dependencies = verify_dependencies('/dependency-release/completion.json', '/inputs',
    os.environ['RACE_WINDOW_RUNTIME'], kernel_build='/kernel-work/build')
save(output/'dependency-binding.json', dependencies)
freeze_checker_sources(output/'dependency-checker-source', dependencies['checker_source_sha256'])
build = output/'fixture-source/race_window'
build.mkdir(parents=True)
for name in ('kernel_fixture.c','Kbuild'):
    shutil.copy2(source/name, build/name)
header = output/'fixture-source/linux_integration'
header.mkdir()
shutil.copy2(root/'experiments/linux_integration/guest_protocol.h', header/'guest_protocol.h')
commands = []
def run(name, command, allowed=(0,)):
    print(name, flush=True)
    with (output/(name+'.log')).open('w') as stream:
        result = subprocess.run([str(x) for x in command], stdout=stream, stderr=subprocess.STDOUT)
    commands.append(dict(name=name, command=[str(x) for x in command], exit_code=result.returncode))
    save(output/'commands.json', commands)
    if result.returncode not in allowed:
        raise RuntimeError(name+' failed; log retained')
    return result.returncode

fixture = output/'kernel_fixture.ko'
guest = output/'guest'
run('fixture-build', ['make','-C','/kernel-work/build','ARCH=arm64','M='+str(build),'modules'])
shutil.copy2(build/'kernel_fixture.ko', fixture)
run('guest-build', ['gcc','-static','-O2','-Wall','-Wextra','-Werror',
    source/'guest.c',root/'experiments/linux_physical_profile/outputs.c',
    '-Wl,--wrap=ioctl','-o',guest])
inputs = dict(artifact_directory='/inputs', kernel_sha256=sha(Path('/inputs/kernel-artifacts/Image')),
    fixture_sha256=sha(fixture), guest_sha256=sha(guest),
    regmap_sha256=sha(Path('/inputs/kernel-artifacts/regmap-i2c.ko')),
    driver_modules={v:{p.name:sha(p) for p in sorted((Path('/inputs/driver-modules')/v).glob('*.ko'))}
                    for v in ('old','race_fix','complete_fix')})
freeze = dict(schema='race-window-execution-freeze-v1', execution_authorized=True,
    frozen_at_utc=datetime.now(timezone.utc).isoformat(),
    plan_sha256=sha(plan), source_manifest=source_manifest(hardware_profile,engine), hardware_profile=hardware_profile,engine=engine,
    **(dict(pin_mapping=[engine*4+2,engine*4,5-engine*4,engine*4+3],writable_mask=4)
       if hardware_profile=='flex-v3' else {}), input_binaries=inputs,
    prediction_notes_sha256=sha(source/'prediction-notes.md'),
    runtime_image=os.environ['RACE_WINDOW_RUNTIME'],
    kernel_volume=os.environ['RACE_WINDOW_KERNEL_VOLUME'], kernel_volume_access='read-only',
    dependency_mode='caller-supplied existing kernel/modules/runtime; only sweep fixture and guest rebuilt',
    reproducer_sha256=sha(source/'reproduce.sh'),
    dependency_binding_sha256=sha(output/'dependency-binding.json'),
    dependency_checker_sha256=dependencies['checker_sha256'],
        dependency_checker_source_sha256=dependencies['checker_source_sha256'])
save(output/'freeze.json', freeze)
for name in ('prediction-notes.md', 'README.md', 'reproduce.sh'):
    shutil.copy2(source/name, output/name)
run('matrix', [sys.executable,'-B','-m','experiments.race_window.run',
    '--output',output/'matrix','--artifacts','/inputs','--fixture',fixture,'--guest',guest,
    '--hardware-profile',hardware_profile,'--engine',str(engine),
    '--plan',plan,'--frozen-plan',output/'freeze.json','--jobs',os.environ['RACE_WINDOW_JOBS'],'--timeout','240'])
run('original-audit', [sys.executable,'-B','-m','experiments.race_window.audit',output/'matrix',
              '--output',output/'original-audit.json'], allowed=(0,1))
# The fresh adapter must be present in the pre-execution source freeze.
# It accepts only two exact printk messages; all other failures remain failures.
run('console-adapter-audit-and-controls', [sys.executable,'-B','-m',
    'experiments.race_window.audit_console_v2',output/'matrix',
    '--original-report',output/'original-audit.json',
    '--output',output/'audit.json','--controls-output',output/'controls.json'])
report=json.loads((output/'audit.json').read_text())
print(json.dumps({k:report[k] for k in ('status','prediction_comparison','prediction_discrepancies')},indent=2))
if report.get('prediction_comparison') != 'all_matched':
    raise SystemExit(2)  # Valid observations can still disprove the prediction.
PY
