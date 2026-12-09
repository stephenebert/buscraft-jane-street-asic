# SPDX-License-Identifier: Apache-2.0
"""Container-side dependency preparation for the bounded reusable recipe CLI."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from experiments.short_pulse_linux.recipe import compile_plan
from experiments.short_pulse_linux.run import source_manifest, program_manifest, binary_manifest, sha, save
from tools.check_race_window_dependencies import verify as verify_dependencies, freeze_checker_sources


def main():
    root = Path('/work')
    output = Path(os.environ['SHORT_PULSE_OUTPUT'])
    source = root/'experiments/short_pulse_linux'
    recipe = output/'recipe.json'
    shutil.copy2('/recipe-input.json', recipe)
    plan = output/'plan.json'
    save(plan, compile_plan(json.loads(recipe.read_text())))
    runtime = os.environ['SHORT_PULSE_RUNTIME']
    source_parent = os.environ['SHORT_PULSE_SOURCE_PARENT']
    identity_note = 'Git parent identifies the checkout; the frozen source_manifest binds the exact executed files including uncommitted additions.'
    dependencies = verify_dependencies('/dependency-release/completion.json', '/inputs',
        runtime, kernel_build='/kernel-work/build')
    save(output/'dependency-binding.json', dependencies)
    freeze_checker_sources(output/'dependency-checker-source', dependencies['checker_source_sha256'])
    build = output/'fixture-source/race_window'
    build.mkdir(parents=True)
    for name in ('kernel_fixture.c', 'Kbuild'):
        shutil.copy2(root/'experiments/race_window'/name, build/name)
    header = output/'fixture-source/linux_integration'; header.mkdir()
    shutil.copy2(root/'experiments/linux_integration/guest_protocol.h', header/'guest_protocol.h')
    commands = []

    def run(name, command, allowed=(0,)):
        print(name, flush=True)
        with (output/(name+'.log')).open('w') as stream:
            result = subprocess.run([str(x) for x in command], stdout=stream, stderr=subprocess.STDOUT)
        commands.append(dict(name=name, command=[str(x) for x in command], exit_code=result.returncode))
        save(output/'commands.json', commands)
        if result.returncode not in allowed:
            raise RuntimeError(name+' failed; all logs and results retained')
        return result.returncode

    fixture = output/'kernel_fixture.ko'; guest = output/'guest'
    run('fixture-build', ['make', '-C', '/kernel-work/build', 'ARCH=arm64', 'M='+str(build), 'modules'])
    shutil.copy2(build/'kernel_fixture.ko', fixture)
    run('guest-build', ['gcc', '-static', '-O2', '-Wall', '-Wextra', '-Werror', source/'guest.c',
        root/'experiments/linux_physical_profile/outputs.c', '-Wl,--wrap=ioctl', '-o', guest])
    inputs = binary_manifest(Path('/inputs'), fixture, guest)
    save(output/'build-receipt.json', dict(schema='short-pulse-build-v1', status='passed',
        runtime_image=runtime, source_parent_commit=source_parent, source_identity_note=identity_note, commands=list(commands),
        sources={name:sha(root/name) for name in (
            'experiments/short_pulse_linux/guest.c', 'experiments/linux_physical_profile/outputs.c',
            'experiments/linux_integration/guest_protocol.h', 'experiments/race_window/kernel_fixture.c',
            'experiments/race_window/Kbuild')}, guest_sha256=sha(guest), fixture_sha256=sha(fixture),
        fixture_mode='unchanged fixture source rebuilt against verified read-only kernel volume'))
    save(output/'programs.json', program_manifest(json.loads(plan.read_text())))
    freeze = dict(schema='short-pulse-recipe-freeze-v1', execution_authorized=True,
        frozen_at_utc=datetime.now(timezone.utc).isoformat(), recipe_sha256=sha(recipe),
        source_parent_commit=source_parent, source_identity_note=identity_note,
        plan_sha256=sha(plan), source_manifest=source_manifest(),
        hardware_profile='flex-v3', engine=1, pin_mapping=[6, 4, 1, 7], writable_mask=4,
        input_binaries=inputs, programs_sha256=sha(output/'programs.json'), runtime_image=runtime,
        kernel_volume=os.environ['SHORT_PULSE_KERNEL_VOLUME'], kernel_volume_access='read-only',
        source_checkout_access='read-only', dedicated_output_mount='read-write',
        dependency_mode='caller-supplied accepted kernel/modules/runtime; unchanged fixture and guest sources rebuilt',
        reproducer_sha256=sha(source/'reproduce_recipe.sh'),
        build_receipt_sha256=sha(output/'build-receipt.json'),
        dependency_binding_sha256=sha(output/'dependency-binding.json'),
        dependency_checker_sha256=dependencies['checker_sha256'],
        dependency_checker_source_sha256=dependencies['checker_source_sha256'])
    save(output/'freeze.json', freeze)
    if os.environ['SHORT_PULSE_PREPARE_ONLY'] == '1':
        print('Dependencies checked, fixture and guest rebuilt, recipe and inputs frozen; no DUT execution.', flush=True)
        return
    run('matrix', [sys.executable, '-B', '-m', 'experiments.short_pulse_linux.run_recipe',
        '--output', output/'matrix', '--artifacts', '/inputs', '--fixture', fixture, '--guest', guest,
        '--recipe', recipe, '--plan', plan, '--programs', output/'programs.json',
        '--frozen-plan', output/'freeze.json', '--jobs', os.environ['SHORT_PULSE_JOBS'], '--timeout', '360'])
    # A valid but unexpected result must keep its evidence and controls while
    # returning a nonzero acceptance result to shell/CI callers.
    audit_status = run('audit', [sys.executable, '-B', '-m', 'experiments.short_pulse_linux.audit_recipe',
        output/'matrix', '--output', output/'audit.json', '--report-md', output/'report.md'], allowed=(0, 2))
    run('controls', [sys.executable, '-B', '-m', 'experiments.short_pulse_linux.audit_recipe',
        output/'matrix', '--output', output/'controls.json', '--controls'])
    report = json.loads((output/'audit.json').read_text())
    print(json.dumps({key:report[key] for key in ('status', 'prediction_comparison',
        'prediction_discrepancies', 'qualified_cases') if key in report}, indent=2))
    if audit_status:
        raise SystemExit(audit_status)


if __name__ == '__main__':
    main()
