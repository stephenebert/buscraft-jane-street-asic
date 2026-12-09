#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Rebuild this fixture, freeze inputs, execute the declared matrix, and audit it.
set -euo pipefail
task_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
image=""; kernel_volume=""; artifacts=""; dependency_binding=""; output=""; jobs=2; hardware_profile=flex-v3; engine=1; prepare_only=0
while (($#)); do
  case "$1" in
    --prepare-only) prepare_only=1; shift ;;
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
  echo "Usage: reproduce.sh --runtime-image sha256:... --kernel-volume NAME --artifacts ABSOLUTE_DIRECTORY --dependency-binding /path/to/completion.json --output build/NEW_DIRECTORY [--jobs 1|2|3] [--prepare-only]" >&2
  exit 2
fi
case "$hardware_profile:$engine" in flex-v3:1) ;; *) echo "Invalid hardware profile/engine" >&2; exit 2 ;; esac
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
  -e "SHORT_PULSE_OUTPUT=/work/$output" -e "SHORT_PULSE_RUNTIME=$image" \
  -e "SHORT_PULSE_KERNEL_VOLUME=$kernel_volume" -e "SHORT_PULSE_JOBS=$jobs" \
  -e "LINUX_HARDWARE_PROFILE=$hardware_profile" -e "LINUX_ENGINE=$engine" \
  -e "SHORT_PULSE_PREPARE_ONLY=$prepare_only" \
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
from experiments.short_pulse_linux.run import source_manifest, program_manifest, binary_manifest
from tools.check_race_window_dependencies import verify as verify_dependencies, freeze_checker_sources

root = Path('/work')
output = Path(os.environ['SHORT_PULSE_OUTPUT'])
source = root/'experiments/short_pulse_linux'
plan = source/'plan.json'
hardware_profile = os.environ['LINUX_HARDWARE_PROFILE']; engine = int(os.environ['LINUX_ENGINE'])
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def save(path, value): path.write_text(json.dumps(value, indent=2)+'\n')

dependencies = verify_dependencies('/dependency-release/completion.json', '/inputs',
    os.environ['SHORT_PULSE_RUNTIME'], kernel_build='/kernel-work/build')
save(output/'dependency-binding.json', dependencies)
freeze_checker_sources(output/'dependency-checker-source', dependencies['checker_source_sha256'])
build = output/'fixture-source/race_window'
build.mkdir(parents=True)
for name in ('kernel_fixture.c','Kbuild'):
    shutil.copy2(root/'experiments/race_window'/name, build/name)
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
                    for v in ('old','complete_fix')})
save(output/'build-receipt.json', dict(schema='short-pulse-build-v1',status='passed',
    runtime_image=os.environ['SHORT_PULSE_RUNTIME'],commands=commands,
    sources={name:sha(root/name) for name in (
        'experiments/short_pulse_linux/guest.c','experiments/linux_physical_profile/outputs.c',
        'experiments/linux_integration/guest_protocol.h','experiments/race_window/kernel_fixture.c',
        'experiments/race_window/Kbuild')},guest_sha256=sha(guest),fixture_sha256=sha(fixture),
    fixture_mode='unchanged fixture source rebuilt against verified read-only kernel volume'))
save(output/'programs.json', program_manifest(json.loads(plan.read_text())))
freeze = dict(schema='short-pulse-execution-freeze-v1', execution_authorized=True,
    frozen_at_utc=datetime.now(timezone.utc).isoformat(),
    plan_sha256=sha(plan), source_manifest=source_manifest(), hardware_profile=hardware_profile,engine=engine,
    pin_mapping=[6,4,1,7],writable_mask=4, input_binaries=inputs,programs_sha256=sha(output/'programs.json'),
    prediction_notes_sha256=sha(source/'prediction-notes.md'),
    runtime_image=os.environ['SHORT_PULSE_RUNTIME'],
    kernel_volume=os.environ['SHORT_PULSE_KERNEL_VOLUME'], kernel_volume_access='read-only',
    dependency_mode='caller-supplied existing kernel/modules/runtime; unchanged kernel fixture and pulse guest rebuilt',
    reproducer_sha256=sha(source/'reproduce.sh'),
    build_receipt_sha256=sha(output/'build-receipt.json'),
    dependency_binding_sha256=sha(output/'dependency-binding.json'),
    dependency_checker_sha256=dependencies['checker_sha256'],
        dependency_checker_source_sha256=dependencies['checker_source_sha256'])
save(output/'freeze.json', freeze)
for name in ('prediction-notes.md', 'README.md', 'reproduce.sh'):
    shutil.copy2(source/name, output/name)
if os.environ['SHORT_PULSE_PREPARE_ONLY']=='1':
    print('Prepared dependencies, fresh fixture/guest and frozen inputs; no DUT execution requested.',flush=True)
    sys.exit(0)
run('matrix', [sys.executable,'-B','-m','experiments.short_pulse_linux.run',
    '--output',output/'matrix','--artifacts','/inputs','--fixture',fixture,'--guest',guest,
    '--plan',plan,'--programs',output/'programs.json','--frozen-plan',output/'freeze.json',
    '--jobs',os.environ['SHORT_PULSE_JOBS'],'--timeout','360'])
run('original-audit', [sys.executable,'-B','-m','experiments.short_pulse_linux.audit',output/'matrix',
    '--output',output/'audit-original.json'], allowed=(0,1))
run('audit', [sys.executable,'-B','-m','experiments.short_pulse_linux.audit_repaired',output/'matrix',
    '--original-report',output/'audit-original.json','--output',output/'audit.json'])
report=json.loads((output/'audit.json').read_text())
print(json.dumps({k:report[k] for k in ('status','prediction_comparison','prediction_discrepancies') if k in report},indent=2))
if report['status']!='qualified':
    raise RuntimeError('qualification failed; all evidence retained')
run('controls', [sys.executable,'-B','-m','experiments.short_pulse_linux.audit_repaired',output/'matrix',
    '--original-report',output/'audit-original.json','--output',output/'controls.json','--controls'])
if report.get('prediction_comparison') != 'all_matched':
    raise SystemExit(2)  # Valid observations can still disprove the prediction.
PY
