#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Restore and re-audit the paired SPI/UART routed supplement, without simulation.

The archive is checked before any retained Python auditor is imported. Captured
sources and current production RTL remain strict bindings. Current helper drift
is reported separately; restored observations do not qualify changed helpers.
"""
import argparse
from collections import Counter
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
SUPPLEMENT = '1344345a4bc08b3b7bd05571d2e3127c7087167e'
NETLIST_SHA = 'a2e9e592a68e114d3f5daf34e1c95585e80f6bb964d04e5b526b6b6575c2d061'
BASELINE_RTL_SHA256 = {
    'src/flex_core.v': '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
    'src/flex_loader.v': '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
    'src/flex_top.v': '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46',
}
TOP = 'tt_um_stephen_ebert_flex'
BASELINE_FILES = ('src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v',
                  'tools/protocol_program.py', 'tools/hardware_profile.py',
                  'tools/uart_program.py')
SUPPLEMENT_FILES = tuple('experiments/spi_recovery/' + name for name in
                         ('program.py', 'testbench.v', 'run.py', 'audit.py', 'plan.md'))
BINDING_FILES = ('results/pin_routing_evidence/physical_qualification.json',
                 'results/pin_routing_release_evidence/physical/preflight.json',
                 'results/pin_routing_evidence/routed.json')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def relative(name):
    path = PurePosixPath(name)
    require(isinstance(name, str) and name and '\\' not in name and
            not path.is_absolute() and '..' not in path.parts and
            str(path) == name and name != '.', 'unsafe/noncanonical path: ' + str(name))
    return path


def restore(archive, destination):
    with tarfile.open(archive, 'r:gz') as tar:
        members = tar.getmembers()
        names = [member.name for member in members]
        require(len(names) == len(set(names)), 'duplicate archive member')
        require('manifest.json' in names, 'missing manifest')
        for member in members:
            relative(member.name)
            require(member.isfile(), 'archive member is not a regular file: ' + member.name)
        records = json.load(tar.extractfile('manifest.json'))['files']
        require(set(names) == set(records) | {'manifest.json'} and
                'manifest.json' not in records, 'archive member set differs from manifest')
        for name in records:
            relative(name)
        for member in members:
            path = destination / member.name
            require(path.resolve().is_relative_to(destination), 'unsafe destination')
            data = tar.extractfile(member).read()
            if member.name in records:
                expected = records[member.name]
                require(len(data) == expected['bytes'] and
                        hashlib.sha256(data).hexdigest() == expected['sha256'],
                        'manifest bytes/hash differ: ' + member.name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return records


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def without_folders(value):
    """Only locations vary when the exact UART evidence is restored elsewhere."""
    if isinstance(value, dict):
        return {key: without_folders(item) for key, item in value.items() if key != 'folder'}
    if isinstance(value, list):
        return [without_folders(item) for item in value]
    return value


def matrix():
    expected = {}
    for engine in (0, 1):
        for phase in (1, 13, 27, 49):
            name = f'accepted-e{engine}-p{phase}'
            for alone in (False, True):
                expected[name + ('-isolated' if alone else '')] = dict(
                    image='candidate', engine=engine, half_period_clocks=32,
                    phase_ns=phase, suite='full', alone=alone)
    expected['baseline-supported'] = dict(image='baseline', engine=0,
        half_period_clocks=32, phase_ns=1, suite='baseline-positive', alone=False)
    for image in ('baseline', 'no_cs_checks'):
        expected[image + '-abort-control'] = dict(image=image, engine=0,
            half_period_clocks=32, phase_ns=1, suite='abort-control', alone=False)
    for half in (4, 6, 8, 10, 12, 16, 20, 24, 32):
        for phase in (1, 13, 27, 49):
            expected[f'timing-h{half}-p{phase}'] = dict(image='candidate', engine=0,
                half_period_clocks=half, phase_ns=phase, suite='timing', alone=False)
    return expected


def verify_binding(full, report, summary):
    source = full / 'source'
    require(report['source_files'] == summary['source_files'], 'summary source identities differ')
    required = set(BASELINE_FILES + SUPPLEMENT_FILES + BINDING_FILES) | {
        'experiments/spi_recovery/run_routed.py', 'experiments/spi_recovery/routed-plan.md'}
    require(required <= set(report['source_files']), 'required source snapshot missing')
    for name, digest in BASELINE_RTL_SHA256.items():
        require(report['source_files'][name]['sha256'] == digest, 'captured baseline RTL differs: '+name)
        require(sha(ROOT / name) == digest, 'current production RTL differs: '+name)
    current_source_differences = {}
    for name, identity in report['source_files'].items():
        relative(name)
        require(sha(source / name) == identity['sha256'], 'captured source differs: ' + name)
        current = sha(ROOT / name) if (ROOT / name).is_file() else None
        if current != identity['sha256']:
            current_source_differences[name] = dict(captured_sha256=identity['sha256'], current_sha256=current)
        if name in BASELINE_FILES + BINDING_FILES:
            require(identity['commit'] == BASELINE, 'wrong baseline binding: ' + name)
        elif name in SUPPLEMENT_FILES:
            require(identity['commit'] == SUPPLEMENT, 'wrong firmware binding: ' + name)
    binding = report['physical_binding']
    require(binding == summary['physical_binding'] and
            binding['qualification_commit'] == BASELINE, 'physical summary differs')
    qualification, preflight, routed = [read(source / name) for name in BINDING_FILES]
    require(qualification['status'] == preflight['status'] == 'passed' and
            routed['status'] == 'pass', 'prior physical records did not pass')
    require(sha(full / 'physical' / (TOP + '.nl.v')) == NETLIST_SHA ==
            binding['netlist_sha256'] == qualification['exports']['nl']['sha256'] ==
            routed['netlist_sha256'], 'wrong qualified netlist')
    old_names = ('src/flex_core.v', 'experiments/pin_routing/rtl/flex_loader.v',
                 'experiments/pin_routing/rtl/flex_top.v')
    for old, current in zip(old_names, BASELINE_FILES[:3]):
        require(qualification['rtl_sha256'][old] == report['source_files'][current]['sha256'],
                'physical RTL differs from paired RTL: ' + current)
    expected = {}
    for name, digest in preflight['resolved_file_sha256'].items():
        if name.startswith('/assets/pdk/') and '/verilog/' in name:
            expected[name[len('/assets/pdk/'):]] = digest
    for name, digest in routed['source_hashes'].items():
        if '/pdk/' in name and '/verilog/' in name:
            name = name.split('/pdk/', 1)[1]
            require(name not in expected or expected[name] == digest, 'conflicting model binding')
            expected[name] = digest
    actual = {str(path.relative_to(full / 'physical/pdk')): sha(path)
              for path in (full / 'physical/pdk').rglob('*') if path.is_file()}
    require(actual and actual == expected == binding['cell_model_sha256'],
            'functional model set/hash differs')
    compilations = {row['implementation']: row for row in report['compilations']}
    require(len(report['compilations']) == len(compilations) == 2 and
            set(compilations) == {'rtl', 'gates'}, 'compile matrix differs')
    origins = set()
    for kind, row in compilations.items():
        command = row['command']
        origin = Path(command[command.index('-o') + 1]).parent.parent
        origins.add(str(origin))
        sources = ([origin / 'source' / name for name in BASELINE_FILES[:3]] if kind == 'rtl'
                   else ['-DFUNCTIONAL', '-DSIM',
                         *[origin / 'physical/pdk' / name for name in sorted(actual)],
                         origin / 'physical' / (TOP + '.nl.v')])
        expected_command = [command[0], '-g2012', '-s', 'spi_recovery_tb', '-o',
                            origin / kind / 'test.vvp', *sources,
                            origin / 'source/experiments/spi_recovery/testbench.v']
        require(command == list(map(str, expected_command)), 'compile input/flag drift: ' + kind)
        require(row['returncode'] == 0 and sha(full / kind / 'compile.log') == row['log_sha256'],
                'compile log differs: ' + kind)
    require(len(origins) == 1, 'compilation origins differ')
    return Path(origins.pop()), len(actual), current_source_differences


def verify():
    summary_path = ROOT / 'results/spi_recovery_routed.json'
    summary = read(summary_path)
    require(summary['status'] == 'passed' and summary['qualification'] is True,
            'summary is not full qualification')
    relative(summary['evidence']['archive'])
    archive = summary_path.parent / summary['evidence']['archive']
    require(sha(archive) == summary['evidence']['sha256'] and
            archive.stat().st_size == summary['evidence']['bytes'], 'archive identity differs')
    with tempfile.TemporaryDirectory(prefix='spi-routed-evidence-') as temporary:
        restored = Path(temporary).resolve()
        records = restore(archive, restored)
        full = restored / 'full'
        require(sha(full / 'report.json') == summary['evidence']['full_report_sha256'],
                'full report hash differs')
        report = read(full / 'report.json')
        require(report['schema'] == 'spi-recovery-routed-v1' and report['status'] == 'passed' and
                report['qualification'] is True and report['inputs_unchanged'] is True and
                report['failures'] == [], 'full report did not pass qualification')
        require(report['baseline_commit'] == summary['baseline_commit'] == BASELINE and
                report['firmware_commit'] == summary['firmware_commit'] == SUPPLEMENT,
                'baseline/firmware commit differs')
        origin, model_count, current_source_differences = verify_binding(full, report, summary)
        require(report['programs'] == summary['programs'] == read(ROOT / 'results/spi_recovery.json')['programs'],
                'programs differ from original SPI supplement')
        programs = read(full / 'programs.json')
        require(set(programs) == set(report['programs']), 'program set differs')
        for name, words in programs.items():
            encoded = ''.join(f'{word:04x}\n' for word in words).encode()
            identity = report['programs'][name]
            require(len(words) == identity['words'] <= 128 and
                    hashlib.sha256(encoded).hexdigest() == identity['sha256'], 'program differs: ' + name)
            for kind in ('rtl', 'gates'):
                require((full / kind / (name + '.hex')).read_bytes() == encoded,
                        'implementation program differs: ' + kind + '/' + name)
        audit = load('retained_spi_pin_audit', full / 'source/experiments/spi_recovery/audit.py')
        comparator = load('retained_spi_routed_comparator', full / 'source/experiments/spi_recovery/run_routed.py')
        stimulus = load('retained_spi_stimulus', full / 'source/experiments/spi_recovery/run.py')
        expected = matrix()
        accepted_names = {name for name in expected if name.startswith('accepted-') and
                          not name.endswith('-isolated')}
        rows = {(row['implementation'], row['name']): row for row in report['simulations']}
        require(len(rows) == len(report['simulations']) == 110 and
                set(rows) == {(kind, name) for kind in ('rtl', 'gates') for name in expected},
                'simulation matrix differs')
        generated = restored / 'regenerated-stimulus'
        generated.mkdir()
        for name, settings in expected.items():
            stimulus.schedule(settings['engine'], settings['half_period_clocks'], settings['suite']).write(generated)
            for kind in ('rtl', 'gates'):
                row, folder = rows[kind, name], full / kind / name
                require(all(row[key] == value for key, value in settings.items()), 'run setup differs: ' + name)
                for filename in ('schedule.json', 'stimulus.dat'):
                    require((folder / filename).read_bytes() == (generated / filename).read_bytes(),
                            'frozen stimulus differs: ' + kind + '/' + name + '/' + filename)
                command = [row['command'][0], origin / kind / 'test.vvp', f'+OUT={origin/kind/name}',
                    f'+PROGRAM={origin/kind/(settings["image"]+".hex")}',
                    f'+STIMULUS={origin/kind/name/"stimulus.dat"}', f'+ENGINE={settings["engine"]}',
                    f'+SPI_WORDS={report["programs"][settings["image"]]["words"]}',
                    f'+UART_WORDS={report["programs"]["uart"]["words"]}',
                    f'+ALONE={int(settings["alone"])}', f'+PHASE={settings["phase_ns"]}']
                require(row['command'] == list(map(str, command)) and row['returncode'] == 0 and
                        sha(folder / 'simulation.log') == row['log_sha256'], 'simulation command/log differs')
        uart = {(row['implementation'], row['name']): row['result'] for row in report['uart_comparisons']}
        require(len(uart) == len(report['uart_comparisons']) == 16 and
                set(uart) == {(kind, name) for kind in ('rtl', 'gates') for name in accepted_names},
                'UART comparison matrix differs')
        counts = {}
        for kind in ('rtl', 'gates'):
            accepted, audited, busy_frames, isolated_frames, case_kinds = [], 0, 0, 0, Counter()
            for name, settings in expected.items():
                row, folder = rows[kind, name], full / kind / name
                if settings['alone']:
                    require(row['audit'] is None and not (folder / 'audit.json').exists(),
                            'unexpected isolated SPI audit')
                    continue
                observed = audit.audit_run(folder)
                require(observed == row['audit'] == read(folder / 'audit.json'), 'raw SPI audit differs: ' + kind + '/' + name)
                audited += 1
                if name in accepted_names:
                    require(observed['passed'], 'accepted SPI contract failed: ' + name)
                    comparison = audit.compare_uart([full / kind / (name + '-isolated'), folder])
                    require(comparison['passed'] and without_folders(comparison) ==
                            without_folders(uart[kind, name]) ==
                            without_folders(read(folder / 'uart-comparison.json')), 'UART audit differs: ' + kind + '/' + name)
                    isolated_frames += comparison['runs'][0]['decoded']['frame_count']
                    busy_frames += comparison['runs'][1]['decoded']['frame_count']
                    case_kinds.update(case['kind'] for case in read(folder / 'schedule.json')['cases'])
                    accepted.append(observed)
                elif name == 'baseline-supported':
                    require(comparator.admitted_baseline(observed) and row['admitted_behavior_passed'] is True,
                            'original supported-frame control did not pass')
                elif settings['suite'] == 'abort-control':
                    require(not observed['passed'] and observed['failure_counts'].get('deselection_release_bound'),
                            'negative control vanished: ' + name)
            require(audited == 47 and len(accepted) == 8, 'SPI audit count differs')
            counts[kind] = dict(runs=len(accepted), cases=sum(row['case_count'] for row in accepted),
                complete_echoes=sum(len(row['echoes']) for row in accepted),
                worst_release_observed_ns=max(row['worst_release_observed_ns'] for row in accepted),
                uart_frames_concurrent=busy_frames, uart_frames_isolated=isolated_frames)
            require(counts[kind] == summary['acceptance']['per_implementation'][kind],
                    'acceptance summary differs: ' + kind)
            require(dict(case_kinds) == {'startup_selected': 8, 'valid': 2552, 'abort': 496,
                                       'idle': 8, 'watchdog': 8}, 'accepted case composition differs')
        comparisons = {row['name']: row for row in report['comparisons']}
        require(len(comparisons) == len(report['comparisons']) == 55 and set(comparisons) == set(expected),
                'public trace comparison matrix differs')
        raw_equal = 0
        for name in expected:
            observed = comparator.compare_pair(full / 'rtl' / name, full / 'gates' / name)
            observed['name'] = name
            require(observed == comparisons[name] and observed['passed'] and
                    observed['exact_public_state_and_timestamps'], 'paired public trace differs: ' + name)
            raw_equal += int(observed['raw_byte_identical'])
        require(summary['comparisons']['pairs'] == 55 and
                summary['comparisons']['exact_public_state_and_timestamps'] is True and
                summary['comparisons']['raw_byte_identical_pairs'] == raw_equal,
                'comparison summary differs')
        return dict(schema='spi-recovery-routed-restoration-v1', status='passed',
            evidence_sha256=sha(archive), summary_sha256=sha(summary_path),
            verified_archive_files=len(records), source_files_verified=len(report['source_files']),
            current_production_rtl_matches=True, current_source_differences=current_source_differences,
            current_helpers_executed=False,
            qualified_netlist_sha256=NETLIST_SHA, cell_models_verified=model_count,
            raw_runs_reaudited_per_implementation=47, uart_pairs_reaudited_per_implementation=8,
            exact_public_trace_pairs=55, raw_byte_identical_pairs=raw_equal,
            acceptance_per_implementation=counts, simulation_rerun=False, physical_flow_rerun=False,
            scope='Verified retained archive and source bindings, regenerated captured stimulus and re-audited '
                  'raw public observations. Current helper differences are reported, not executed or qualified; '
                  'no simulator or physical flow executed.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error('output already exists; preserve previous evidence')
    try:
        result = verify()
    except Exception as error:
        result = dict(schema='spi-recovery-routed-restoration-v1', status='failed', failure=str(error))
    text = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    print(text, end='')
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
