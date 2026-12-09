#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Recompute the JTAG startup checks from retained pins and host records."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.application_jtag_paths.audit import audit
from experiments.application_jtag_paths.run import derive
from experiments.jtag_flex.run import BASELINE_HASHES

PLAN = '7703e08d7b836361653cbff882571d340874820fb410a257bde3fc0de39fe0e7'
ADDENDUM = 'cb209657c0440804fb57f95e357897719c868db9c3230119732533aec6ae9c37'
PROGRAMS = {
    'jtag': '1078d72e04e329b39f71e3ee831731b1104c88da312bd9bc8ab5b2a73b8da3fb',
    'uart': '95e478a38f20e66ab2822fb14a23c53574f06d339d68161779bc7b95075fb540',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def safe(name):
    path = PurePosixPath(name)
    require(not path.is_absolute() and '..' not in path.parts and str(path) == name and
            bool(path.parts), 'Unsafe evidence path')
    return path


def verify_run(folder):
    folder = Path(folder)
    report = read(folder / 'result.json')
    require(report['status'] == 'passed', 'Run did not pass')
    manifest = read(folder / 'source-manifest.json')
    require(manifest == report['source_sha256'], 'Source manifest differs')
    for name, digest in manifest.items():
        require(sha(folder / 'source' / safe(name)) == digest, 'Source differs: ' + name)
    for name, digest in BASELINE_HASHES.items():
        require(manifest.get(name) == digest, 'Frozen RTL differs')
    source = folder / 'source/experiments/application_jtag_paths'
    require(sha(source / 'plan.json') == report['plan_sha256'] == PLAN, 'Plan differs')
    require(sha(source / 'addendum.json') == report['addendum_sha256'] == ADDENDUM, 'Addendum differs')
    require((source / 'plan.sha256').read_text().strip() == PLAN and
            (source / 'addendum.sha256').read_text().strip() == ADDENDUM, 'Freeze receipt differs')
    plan = read(source / 'plan.json')
    require(report['baseline'] == plan['baseline'], 'Baseline identity differs')
    for name in ('audit.py',):
        require(sha(source / name) == sha(Path(__file__).parent / name), 'Auditor version differs')
    legacy = folder / 'source/experiments/jtag_flex'
    require(sha(legacy / 'audit.py') == sha(ROOT / 'experiments/jtag_flex/audit.py'), 'Pin auditor differs')
    fixture = derive((legacy / 'tap.v').read_text(), (legacy / 'testbench.v').read_text())
    for name, expected in zip(('tap.v', 'testbench.v'), fixture):
        path = folder / 'fixture' / name
        require(path.read_text() == expected and sha(path) == report['derived_fixture_sha256'][name], 'Derived fixture differs')
    for name, digest in report['programs'].items():
        require(name in ('jtag', 'uart') and sha(folder / (name + '.hex')) == digest, 'Firmware differs')
    require(report['programs'] == PROGRAMS, 'Frozen firmware differs')
    compile_result = read(folder / 'compile.json')
    require(compile_result['returncode'] == 0 and compile_result['log_sha256'] == sha(folder / 'compile.log'), 'Compile failed')
    command = compile_result['command']
    require(len(command) == 11 and command[0] in report['tools'], 'Compile command differs')
    run_root = PurePosixPath(command[5]).parent
    require(run_root.is_absolute(), 'Compile output is not absolute')
    expected_compile = [command[0], '-g2012', '-s', 'jtag_flex_tb', '-o', str(run_root / 'test.vvp')]
    expected_compile += [str(run_root / 'source' / name) for name in BASELINE_HASHES]
    expected_compile += [str(run_root / 'fixture' / name) for name in ('tap.v', 'testbench.v')]
    require(command == expected_compile, 'Compile inputs differ from captured source')
    for field, expected in (
            ('cases', {(engine, state, 5) for engine in (0, 1) for state in range(16)}),
            ('controls', {(engine, 11, 4) for engine in (0, 1)})):
        cases = report[field]
        keys = [(case['engine'], case['initial_state'], case['reset_clocks']) for case in cases]
        require(len(keys) == len(expected) and set(keys) == expected, 'Coverage differs')
        for case in cases:
            engine, state, clocks = case['engine'], case['initial_state'], case['reset_clocks']
            path = folder / f'engine-{engine}-state-{state}-reset-{clocks}'
            for name, fieldname in [('pins.csv', 'pins_sha256'), ('readback.csv', 'readback_sha256'),
                                    ('simulation.log', 'simulation_log_sha256')]:
                require(sha(path / name) == case[fieldname], 'Observation differs: ' + name)
            receipt = read(path / 'simulation.json')
            require(receipt['returncode'] == 0 and receipt['log_sha256'] == case['simulation_log_sha256'] and
                    'JTAG_FIXTURE_COMPLETE' in (path / 'simulation.log').read_text(), 'Simulation incomplete')
            command = receipt['command']
            require(command[0] in report['tools'], 'Simulation tool has no identity receipt')
            expected_simulation = [command[0], str(run_root / 'test.vvp'),
                f'+OUT={run_root / path.name}', f'+PROGRAM={run_root / "jtag.hex"}',
                f'+UART={run_root / "uart.hex"}', f'+ENGINE={engine}', '+WORDS=34', '+UART_WORDS=20',
                '+TMS_PC=5', '+DATA_PC=14', '+LAST_PC=24', f'+IDCODE={plan["idcode"]}',
                f'+BYPASS={plan["bypass"]}', '+CORRUPT=0', '+BAD_PATH=0',
                f'+INITIAL_STATE={state}', f'+RESET_CLOCKS={clocks}']
            require(command == expected_simulation, 'Simulation configuration differs')
            computed = audit(path, engine, state, clocks, plan)
            # JSON object keys representing integer tags are strings on disk.
            computed = json.loads(json.dumps(computed))
            require(computed == case['audit'] == read(path / 'audit.json'), 'Recomputed audit differs')
            if field == 'cases':
                require(computed['status'] == 'passed', 'Application outcome failed')
            else:
                require(computed['status'] == 'failed' and 'IDCODE host readback differs' in computed['errors'],
                        'Short-reset application control was not detected')
    return {'status': 'passed', 'positive_cases': 32, 'short_reset_controls': 2, 'rtl_executed': False}


def restore(summary, output):
    summary = Path(summary).resolve()
    record = read(summary)
    archive = summary.parent / safe(record['archive']['filename'])
    require(sha(archive) == record['archive']['sha256'], 'Archive checksum differs')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    names = set()
    with tarfile.open(archive, 'r:gz') as handle:
        for member in handle:
            name = str(safe(member.name))
            require(member.isfile() and name not in names, 'Non-file or duplicate member')
            names.add(name)
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(handle.extractfile(member).read())
    inventory = read(output / 'inventory.json')
    require(sha(output / 'inventory.json') == record['archive']['inventory_sha256'], 'Inventory differs')
    require(names == set(inventory) | {'inventory.json'}, 'Inventory coverage differs')
    for name, digest in inventory.items():
        require(sha(output / safe(name)) == digest, 'Retained file differs')
    results = [verify_run(output / name) for name in ('primary', 'repeat')]
    first, second = [read(output / name / 'result.json') for name in ('primary', 'repeat')]
    require(first['source_sha256'] == second['source_sha256'], 'Saved-source repeat differs')
    for field in ('cases', 'controls'):
        # Each log has already been checked against its own receipt. Icarus
        # prints absolute fixture paths, so log bytes differ after relocation.
        observation = lambda case: {key: value for key, value in case.items() if key != 'simulation_log_sha256'}
        require([observation(case) for case in first[field]] ==
                [observation(case) for case in second[field]], 'Repeated observations differ')
    return {'status': 'passed', 'recomputed_cases': sum(r['positive_cases'] for r in results),
            'recomputed_controls': sum(r['short_reset_controls'] for r in results), 'rtl_executed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path)
    parser.add_argument('--summary', type=Path, default=ROOT / 'results/application_jtag_paths.json')
    args = parser.parse_args()
    if args.run:
        result = verify_run(args.run.resolve())
    else:
        with tempfile.TemporaryDirectory() as temporary:
            result = restore(args.summary, Path(temporary) / 'restored')
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
