# SPDX-License-Identifier: Apache-2.0
"""Run explicit short-pulse recipes using the unchanged full-kernel fixture."""
import argparse
import concurrent.futures
import json
from pathlib import Path
import shutil

from experiments.short_pulse_linux import run as retained
from experiments.short_pulse_linux.recipe import compile_plan


def validate_frozen_inputs(recipe_path, plan_path, programs_path, freeze_path, artifacts, fixture, guest):
    recipe = json.loads(recipe_path.read_text())
    plan = json.loads(plan_path.read_text())
    programs = json.loads(programs_path.read_text())
    freeze = json.loads(freeze_path.read_text())
    manifest = retained.source_manifest()
    inputs = retained.binary_manifest(artifacts, fixture, guest)
    if freeze.get('schema') != 'short-pulse-recipe-freeze-v1' or freeze.get('execution_authorized') is not True:
        raise ValueError('recipe requires an authorized pre-execution freeze')
    if any(freeze.get(key) != retained.sha(path) for key, path in (
            ('recipe_sha256', recipe_path), ('plan_sha256', plan_path), ('programs_sha256', programs_path))):
        raise ValueError('recipe/plan/program catalog differs from pre-execution freeze')
    if plan != compile_plan(recipe):
        raise ValueError('plan differs from explicit recipe')
    if freeze.get('source_manifest') != manifest or freeze.get('input_binaries') != inputs:
        raise ValueError('sources/binaries differ from pre-execution freeze')
    if programs != retained.program_manifest(plan):
        raise ValueError('compiled programs differ from frozen catalog')
    if (freeze.get('hardware_profile'), freeze.get('engine'), freeze.get('pin_mapping'), freeze.get('writable_mask')) != ('flex-v3', 1, [6, 4, 1, 7], 4):
        raise ValueError('unexpected frozen routing configuration')
    return plan, manifest, inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('output', 'recipe', 'plan', 'programs', 'frozen-plan', 'artifacts', 'fixture', 'guest'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--timeout', type=int, default=360)
    parser.add_argument('--jobs', type=int, choices=(1, 2, 3), default=1)
    args = parser.parse_args()
    if not 30 <= args.timeout <= 3600:
        raise ValueError('timeout must be 30..3600 seconds')
    retained.BASE = args.artifacts.resolve()
    fixture = args.fixture.resolve(); guest = args.guest.resolve()
    plan, manifest, inputs = validate_frozen_inputs(args.recipe, args.plan, args.programs,
        args.frozen_plan, retained.BASE, fixture, guest)
    output = args.output.resolve(); output.mkdir(parents=True, exist_ok=False)
    for source, name in ((args.recipe, 'recipe.json'), (args.plan, 'plan.json'),
                         (args.programs, 'programs.json'), (args.frozen_plan, 'plan-freeze.json')):
        shutil.copy2(source, output/name)
    retained.save(output/'source-manifest.json', manifest)
    for name, digest in manifest.items():
        destination = output/'sources'/name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(retained.ROOT/name, destination)
        if retained.sha(destination) != digest:
            raise RuntimeError('snapshot differs from frozen source: '+name)
    retained.SOURCE_ROOT = output/'sources'
    retained.save(output/'input-binaries.json', inputs)
    results = []; errors = []

    def summary():
        sources_unchanged = all(retained.sha(retained.ROOT/name) == digest and
            retained.sha(retained.SOURCE_ROOT/name) == digest for name, digest in manifest.items())
        binaries_unchanged = retained.binary_manifest(retained.BASE, fixture, guest) == inputs
        declarations_unchanged = all(retained.sha(output/name) == retained.sha(original) for name, original in
            (('recipe.json', args.recipe), ('plan.json', args.plan), ('programs.json', args.programs),
             ('plan-freeze.json', args.frozen_plan)))
        value = dict(schema='short-pulse-recipe-execution-summary-v1', hardware_profile='flex-v3',
            engine=1, pin_mapping=[6, 4, 1, 7], writable_mask=4,
            cases=sorted(results, key=lambda case:case['case_id']), errors=errors,
            expected_case_count=plan['declared_boot_count'], sources_unchanged=sources_unchanged,
            binaries_unchanged=binaries_unchanged, declarations_unchanged=declarations_unchanged,
            status='executed' if len(results) == plan['declared_boot_count'] and not errors and
                sources_unchanged and binaries_unchanged and declarations_unchanged else 'incomplete')
        retained.save(output/'execution-summary.json', value)
        return value

    summary()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            pending = {pool.submit(retained.case_run, output, case['driver'], case, fixture, guest,
                args.timeout):case['driver']+'-'+case['id'] for case in plan['cases']}
            for future in concurrent.futures.as_completed(pending):
                try:
                    results.append(future.result())
                except Exception as error:
                    errors.append(dict(case=pending[future], error=repr(error)))
                summary()
    finally:
        final = summary()
    if final['status'] != 'executed':
        raise RuntimeError('incomplete recipe run; all attempts and failures retained')


if __name__ == '__main__':
    main()
