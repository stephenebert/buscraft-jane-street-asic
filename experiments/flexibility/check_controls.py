#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that two specific incorrect candidate RTL variants are rejected.

These are test-sensitivity controls, not a coverage percentage. The production
and candidate RTL are never modified. Every variant, report and log is retained.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
RTL = ROOT / 'experiments/flexibility/rtl'
RUNNER = ROOT / 'experiments/flexibility/run.py'
VARIANTS = (
    ('lost_jpin_address_bit6', 'flex_core.v',
     "pc <= {1'b0, instruction[9], instruction[5:0]};",
     "pc <= {2'b00, instruction[5:0]};",
     'loop_target_above63', 'jpin_target_bit9'),
    ('broadcast_host_request', 'flex_top.v',
     '.request(request_pending && (ui_in[3] == (engine == 1))),',
     '.request(request_pending),',
     'load_overflow_rejected_final_word_preserved',
     'address128_rejected_selected_engine_only'),
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iverilog', default=shutil.which('iverilog'))
    parser.add_argument('--vvp', default=shutil.which('vvp'))
    args = parser.parse_args()
    if not args.iverilog or not args.vvp:
        parser.error('supply installed --iverilog and --vvp executables')
    output = args.output.resolve()
    if output.exists():
        parser.error('output already exists; preserved, choose a fresh directory')
    output.mkdir(parents=True)
    source_paths = sorted(RTL.glob('*.v'))
    protected = source_paths + [ROOT / 'src/project.v', ROOT / 'src/programmable_output.v',
                               RUNNER, ROOT / 'experiments/flexibility/testbench.v',
                               ROOT / 'experiments/flexibility/firmware.py']
    before = {str(p.relative_to(ROOT)): sha(p) for p in protected}
    source = {p.name: p.read_text() for p in source_paths}
    report = {'schema': 'flexibility-mutation-controls-v1', 'status': 'running',
              'source_hashes': before, 'checker_sha256': sha(Path(__file__)),
              'scope': 'One unchanged positive control and two behavioral RTL mutations.',
              'limits': ['These two controls do not establish exhaustive fault coverage.',
                         'No physical, SDF or manufactured-hardware result.'], 'runs': []}
    try:
        # run.py accepts a behavioral candidate explicitly so the evidence is
        # not mislabeled as standard-cell mapped simulation.
        if '--candidate-rtl' not in RUNNER.read_text():
            raise RuntimeError('run.py needs --candidate-rtl for behavioral mutation controls')
        cases = [('unchanged_positive', None)] + [(row[0], row) for row in VARIANTS]
        for name, mutation in cases:
            case_dir = output / name
            case_dir.mkdir()
            variant = dict(source)
            if mutation:
                _, filename, old, new, preceding_pass, rejected_case = mutation
                if variant[filename].count(old) != 1:
                    raise AssertionError('mutation anchor must occur exactly once: ' + name)
                variant[filename] = variant[filename].replace(old, new, 1)
            candidate = case_dir / 'candidate.v'
            candidate.write_text('\n'.join(variant[p.name] for p in source_paths))
            evidence = case_dir / 'evidence'
            command = [sys.executable, str(RUNNER), '--output', str(evidence),
                       '--iverilog', args.iverilog, '--vvp', args.vvp,
                       '--candidate-rtl', str(candidate)]
            process = subprocess.run(command, cwd=str(ROOT), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, universal_newlines=True)
            (case_dir / 'runner.log').write_text(process.stdout)
            child = json.loads((evidence / 'report.json').read_text())
            simulation = (evidence / 'simulation.log').read_text()
            record = {'name': name, 'command': command, 'returncode': process.returncode,
                      'candidate_sha256': sha(candidate), 'report_sha256': sha(evidence / 'report.json'),
                      'simulation_sha256': sha(evidence / 'simulation.log')}
            report['runs'].append(record)
            if mutation:
                record.update(preceding_pass=preceding_pass, rejected_case=rejected_case)
                rejected = (process.returncode != 0 and child['status'] == 'fail' and
                            ('PASS ' + preceding_pass + '\n') in simulation and
                            ('PASS ' + rejected_case + '\n') not in simulation and
                            'FATAL:' in simulation and 'FAIL status nibble' in simulation)
                record['rejected_by_simulation'] = rejected
                if not rejected:
                    raise AssertionError('mutation not rejected at its intended directed check: ' + name)
            else:
                if process.returncode or child['status'] != 'pass':
                    raise AssertionError('unchanged positive control did not pass')
                record['positive_passed'] = True
        after = {str(p.relative_to(ROOT)): sha(p) for p in protected}
        report['source_unchanged'] = before == after
        if before != after:
            raise AssertionError('sources changed while controls were running; retain and rerun')
        report['status'] = 'pass'
        return_code = 0
    except Exception as exc:
        report.update(status='fail', failure=str(exc))
        return_code = 1
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print('{}: {}'.format(report['status'].upper(), output / 'report.json'))
    return return_code


if __name__ == '__main__':
    sys.exit(main())
