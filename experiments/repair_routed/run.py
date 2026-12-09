#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Offline, inner-container current-firmware replay on the pinned routed circuit."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.recipe_preflight.runner import INPUTS, normalize_recipe
from experiments.recipe_preflight.stimulus import generate
from experiments.robust_trigger.run import make_bench, program_hash
from experiments.repair_routed.audit import PHYSICAL, physical_binding, audit

IVERILOG = '/opt/oss-cad-suite/bin/iverilog'
VVP = '/opt/oss-cad-suite/bin/vvp'
EXTRA = ('experiments/repair_routed/run.py', 'experiments/repair_routed/audit.py',
         'experiments/repair_routed/plan.json', 'experiments/repair_routed/plan-freeze.json',
         'experiments/repair_routed/viewer.py', 'experiments/repair_routed/README.md')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, data):
    Path(path).write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


def execute(command, output, timeout=900):
    began = time.monotonic()
    with output.open('x') as log:
        result = subprocess.run(command, cwd=output.parent, stdout=log,
                                stderr=subprocess.STDOUT, timeout=timeout)
    receipt = dict(command=command, returncode=result.returncode,
                   seconds=round(time.monotonic()-began, 3), log_sha256=sha(output))
    if result.returncode:
        raise RuntimeError(f'Command failed ({result.returncode}); see {output}')
    return receipt


def run(physical_inputs, output):
    output = Path(output).resolve()
    if any(c in str(output) for c in ('"', '\\', '\n', '\r')):
        raise ValueError('Unsupported output path characters')
    output.mkdir(parents=True, exist_ok=False)
    began = time.monotonic()
    try:
        binding = physical_binding(Path(physical_inputs), ROOT)
        names = list(dict.fromkeys(INPUTS + EXTRA + tuple(x['path'] for x in binding['inputs'])))
        source_hashes = {}
        for name in names:
            dest = output / 'source' / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
            source_hashes[name] = sha(dest)
        save(output / 'source-manifest.json', source_hashes)
        physical_dir = output / 'physical'
        physical_dir.mkdir()
        for name in PHYSICAL:
            shutil.copyfile(Path(physical_inputs) / name, physical_dir / name)
        # Preserve the cell-model license alongside all redistributed models.
        shutil.copyfile(Path(physical_inputs) / 'LICENSE-IHP', physical_dir / 'LICENSE-IHP')
        shutil.copyfile(Path(physical_inputs) / 'manifest.json', physical_dir / 'manifest.json')
        save(output / 'physical-binding.json', binding)
        plan = json.loads((output / 'source/experiments/repair_routed/plan.json').read_text())
        freeze = json.loads((output / 'source/experiments/repair_routed/plan-freeze.json').read_text())
        if freeze['plan_sha256'] != sha(output / 'source/experiments/repair_routed/plan.json'):
            raise ValueError('Plan changed after freeze')
        recipe = normalize_recipe(plan['recipe'])
        save(output / 'recipe.json', recipe)
        stimuli = generate(recipe)
        save(output / 'stimuli.json', stimuli)
        tools = {}
        for tool in (IVERILOG, VVP):
            tools[tool] = sha(tool)
        versions = subprocess.run([IVERILOG, '-V'], text=True, capture_output=True, check=True)
        (output / 'iverilog-version.txt').write_text(versions.stdout + versions.stderr)
        save(output / 'tool-manifest.json', dict(python=sys.version, executables=tools))
        runs = []
        for variant in plan['variants']:
            module = 'transaction_lifetime' if variant == 'repaired' else 'robust_trigger'
            code = ('import json,sys;sys.path.insert(0,sys.argv[1]);'
                    f'from experiments.{module}.program import firmware;'
                    'print(json.dumps(firmware(json.loads(sys.argv[2])).words))')
            command = [sys.executable, '-B', '-I', '-c', code,
                       str(output / 'source'), json.dumps(recipe)]
            result = subprocess.run(command, text=True, capture_output=True, check=True, timeout=60)
            words = json.loads(result.stdout)
            expected = plan['expected_repaired_words' if variant == 'repaired' else 'expected_original_words']
            if len(words) != expected:
                raise ValueError('Firmware length differs from frozen expectation')
            save(output / f'{variant}-compiler-command.json', command)
            (output / f'{variant}-compiler.log').write_text(result.stdout + result.stderr)
            program = dict(engines=[dict(words=words)], bits_per_word=16)
            save(output / f'{variant}-firmware.json', dict(words=words, program_sha256=program_hash(program)))
            for implementation in plan['implementations']:
                directory = output / (variant + '-' + implementation)
                (directory / 'programs').mkdir(parents=True)
                (directory / 'raw').mkdir()
                (directory / 'programs/user-0.hex').write_text(''.join(f'{w:04x}\n' for w in words))
                bench = make_bench('ours', stimuli, {'user': program})
                for leaf in ('programs', 'raw'):
                    bench = bench.replace('"/work/' + leaf + '/', '"' + str(directory / leaf) + '/')
                (directory / 'bench.v').write_text(bench)
                if implementation == 'rtl':
                    sources = [output / 'source/src/project.v', output / 'source/src/programmable_output.v']
                    flags = []
                else:
                    sources = [physical_dir / n for n in ('sg13cmos5l_stdcell.v', 'sg13cmos5l_udp.v',
                                                          'sg13cmos5l_io.v', 'netlist.v')]
                    flags = ['-DFUNCTIONAL', '-DSIM']
                commands = [[IVERILOG, '-g2012', *flags, '-s', 'bench', '-o', str(directory / 'simulation.vvp'),
                             str(directory / 'bench.v'), *map(str, sources)],
                            [VVP, str(directory / 'simulation.vvp')]]
                save(directory / 'commands.json', commands)
                receipts = [execute(cmd, directory / leaf) for cmd, leaf in
                            zip(commands, ('compile.log', 'simulation.log'))]
                save(directory / 'execution.json', dict(commands=receipts, variant=variant,
                     implementation=implementation, program_sha256=program_hash(program), cases=len(stimuli)))
                runs.append(variant + '-' + implementation)
                print(json.dumps(dict(completed=runs[-1], seconds=receipts[-1]['seconds'])), flush=True)
        if any(sha(ROOT / n) != h or sha(output / 'source' / n) != h for n,h in source_hashes.items()):
            raise ValueError('Source changed during run')
        if physical_binding(Path(physical_inputs), ROOT) != binding:
            raise ValueError('Physical inputs changed during run')
        # Independent audit reloads raw files, not simulator summaries or private DUT state.
        save(output / 'execution-summary.json', dict(elapsed_seconds=round(time.monotonic()-began,3),
             source_unchanged=True, physical_inputs_unchanged=True, completed_runs=runs))
        from experiments.repair_routed.viewer import render
        render(audit(output, require_viewer=False), output)
        report = audit(output)
        save(output / 'report.json', report)
        return report
    except Exception as error:
        save(output / 'invalid.json', dict(status='invalid', reason=str(error), elapsed_seconds=time.monotonic()-began))
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--physical-inputs', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = run(args.physical_inputs, args.output)
    print(json.dumps({k:report[k] for k in ('status','cases_executed','repaired_routed_passed','negative_control_rejected')}))
    return 0 if report['status'] == 'passed' else 1

if __name__ == '__main__':
    raise SystemExit(main())
