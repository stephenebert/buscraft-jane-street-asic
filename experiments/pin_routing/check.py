#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run copied legacy compatibility and deliberately broken routing controls."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def invoke(args, destination):
    process = subprocess.run([str(x) for x in args], cwd=ROOT, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
    destination.write_text(process.stdout)
    return process.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iverilog', required=True)
    parser.add_argument('--vvp', required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error('output exists; choose a fresh path')
    output.mkdir(parents=True)
    report = dict(schema='pin-routing-compatibility-and-controls-v1', status='running', controls=[])
    rc = 1
    try:
        source_files = ['src/flex_core.v', 'experiments/pin_routing/rtl/flex_loader.v',
                        'experiments/pin_routing/rtl/flex_top.v', 'experiments/pin_routing/run.py',
                        'experiments/pin_routing/testbench.v', 'experiments/pin_routing/plan.md',
                        'experiments/pin_routing/check.py']
        original_hashes = {name: sha(ROOT / name) for name in source_files}
        report['source_hashes'] = original_hashes
        candidate = output / 'candidate.v'
        candidate.write_text('\n'.join((ROOT / name).read_text() for name in source_files[:3]))
        compatibility = output / 'compatibility_sources'
        old_files = ['src/project.v', 'src/programmable_output.v',
                     'experiments/flexibility/run.py', 'experiments/flexibility/testbench.v',
                     'experiments/flexibility/plan.md', 'experiments/flexibility/firmware.py',
                     'tools/uart_program.py', 'tools/hardware_profile.py', 'tools/protocol_program.py',
                     'experiments/transaction_lifetime/program.py', 'experiments/robust_trigger/program.py']
        report['compatibility_source_hashes'] = {name: sha(ROOT / name) for name in old_files}
        for name in old_files:
            destination = compatibility / name; destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
        fixture = compatibility / 'experiments/flexibility/testbench.v'
        text = fixture.read_text()
        before = 'reset_all;frame(0,3,2);status(0,8);pass("invalid_readback_selector_rejected");'
        after = before.replace('frame(0,3,2)', 'frame(0,3,6)')
        if text.count(before) != 1:
            raise AssertionError('compatibility test adjustment is not unique')
        fixture.write_text(text.replace(before, after))
        report['compatibility_adjustment'] = dict(
            reason='Selectors 2..5 intentionally become valid route readback; selector6 remains invalid.',
            before=before, after=after, modified_fixture_sha256=sha(fixture))
        cmd = [sys.executable, '-B', compatibility / 'experiments/flexibility/run.py',
               '--output', output / 'compatibility', '--candidate-rtl', candidate,
               '--iverilog', args.iverilog, '--vvp', args.vvp]
        if invoke(cmd, output / 'compatibility-console.log'):
            raise AssertionError('copied default-route compatibility failed')
        compatibility_report = json.loads((output / 'compatibility/report.json').read_text())
        if compatibility_report.get('status') != 'pass':
            raise AssertionError('compatibility reported no pass')
        report['compatibility'] = compatibility_report
        mutations = [('ownership_validation_disabled',
                      'assign route_conflict[0] = has_conflict(route_shadow[15:0], route_active[31:16]);',
                      "assign route_conflict[0] = 1'b0;", 'FAIL status'),
                     ('ownership_mask_disabled',
                      'descriptor[logical_bit*4 + 3] &&', "1'b1 &&", 'FAIL mapped OUT level')]
        for name, before, after, marker in mutations:
            mutated = output / name / 'rtl'; mutated.mkdir(parents=True)
            for filename in ('flex_top.v', 'flex_loader.v'):
                shutil.copyfile(ROOT / 'experiments/pin_routing/rtl' / filename, mutated / filename)
            top = mutated / 'flex_top.v'; text = top.read_text()
            if text.count(before) != 1:
                raise AssertionError('mutation anchor is not unique: ' + name)
            top.write_text(text.replace(before, after))
            destination = output / name / 'run'
            code = invoke([sys.executable, '-B', ROOT / 'experiments/pin_routing/run.py',
                           '--output', destination, '--rtl-dir', mutated,
                           '--iverilog', args.iverilog, '--vvp', args.vvp], output / name / 'console.log')
            child = json.loads((destination / 'report.json').read_text())
            simulation = (destination / 'simulation.log').read_text()
            if code != 1 or child.get('status') != 'fail' or marker not in simulation:
                raise AssertionError('mutation did not fail at its behavioral check: ' + name)
            report['controls'].append(dict(name=name, rejected=True, marker=marker,
                                           mutated_top_sha256=sha(top),
                                           report_sha256=sha(destination / 'report.json')))
        for name, expected in {**original_hashes, **report['compatibility_source_hashes']}.items():
            if sha(ROOT / name) != expected:
                raise AssertionError('preserved source changed during controls: ' + name)
        report.update(status='pass', inputs_unchanged=True, baseline_files_unchanged=True)
        rc = 0
    except Exception as error:
        report.update(status='fail', failure=str(error))
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(report['status'].upper(), output / 'report.json')
    if rc:
        print(report['failure'], file=sys.stderr)
    return rc


if __name__ == '__main__':
    sys.exit(main())
