# SPDX-License-Identifier: Apache-2.0
"""Check retained timeout certificates and observed traces; execute no firmware."""
import csv
import hashlib
import io
import re
import tarfile

try:
    from tools.check_submission_index import BASELINE, RTL, digest, file_at, read_json, require
    from tools.check_hardware_limits_index import Archive, descriptor
    from tools.retained_source_versions import artifact_source_path, compare
except ModuleNotFoundError:
    from check_submission_index import BASELINE, RTL, digest, file_at, read_json, require
    from check_hardware_limits_index import Archive, descriptor
    from retained_source_versions import artifact_source_path, compare

SOURCES = {
    'src/flex_core.v', 'tools/firmware_timeout.py', 'tools/protocol_program.py',
    'tools/hardware_profile.py', 'experiments/stalled_host/flex_program.py',
    'experiments/firmware_timeout/run.py', 'experiments/firmware_timeout/testbench.v',
}
BOUNDS = dict.fromkeys((
    'bounded-waitpin', 'bounded-pause', 'delayed-resume', 'resume-at-expiry',
    'long-wait-truncated', 'armed-jump-loop', 'reload-at-expiry', 'high-pc-pin-branch',
), 258)
BOUNDS.update({'finite-without-watchdog': 15, 'reload-one-edge-before-expiry': 513,
               'ack-hold-checkpoint-shim': 320003, 'generated-spi-master': 65539})
UNPROVEN = {
    'missing-limit-waitpin', 'missing-limit-pause', 'missing-limit-jump', 'zero-limit',
    'disabled-limit', 'renewal-loop', 'branch-bypasses-limit', 'shipped-uart-continuous',
    'shipped-ack-before-request', 'generated-spi-master-disabled-limit',
}


class Packet(Archive):
    def __init__(self, path, summary):
        self.path = path
        super().__init__(path, inventory_sha256=summary['inventory_sha256'], count=summary['files'])

    def text(self, name):
        require(self.files[name]['bytes'] <= 16 * 1024 * 1024, 'oversized timeout evidence text')
        with tarfile.open(self.path, 'r:gz') as bundle:
            return bundle.extractfile(name).read().decode('utf-8')


def trace_observation(text, spec):
    """Read the retained public ports independently of the recorded checker."""
    reader = csv.DictReader(io.StringIO(text))
    require(reader.fieldnames == ['cycle', 'running', 'paused', 'directions', 'pins', 'done', 'fault', 'resume'],
            'timeout trace columns differ')
    terminal, previous, spi_bits, final, count = None, None, [], None, 0
    for cycle, fields in enumerate(reader):
        row = {key: int(value) for key, value in fields.items()}
        require(row['cycle'] == cycle and row['resume'] == int(cycle == spec['resume_cycle']),
                'timeout raw trace cycle/stimulus differs')
        require(all(row[key] in (0, 1) for key in ('running', 'paused', 'done', 'fault', 'resume')) and
                0 <= row['directions'] <= 15 and 0 <= row['pins'] <= 15,
                'timeout raw trace value invalid')
        if not row['running'] and terminal is None:
            terminal = cycle
        if terminal is not None:
            require(not row['running'] and not row['directions'] and not row['paused'] and
                    row['fault'] == int(spec['terminal_fault']) and row['done'] == int(not spec['terminal_fault']),
                    'timeout raw trace did not remain stopped/released')
        else:
            require(not row['fault'] and not row['done'] and
                    (cycle < 2 or row['directions'] == spec['active_directions']),
                    'timeout raw trace active state differs')
        if previous and not previous['pins'] & 4 and row['pins'] & 4 and not row['pins'] & 8 and row['directions'] == 13:
            spi_bits.append(row['pins'] & 1)
        previous = final = row
        count += 1
    require(count == spec['observation_cycles'] + 1 and terminal == spec['terminal_cycle'],
            'timeout raw trace coverage/terminal differs')
    if spec['expected_final_paused'] is not None:
        require(final['paused'] == spec['expected_final_paused'], 'timeout raw trace final pause differs')
    spi = None
    if spec['spi_tx'] is not None:
        value = 0
        for bit in spi_bits:
            value = (value << 1) | bit
        require(len(spi_bits) == 8 and value == spec['spi_tx'] == 85, 'timeout raw SPI transaction differs')
        spi = dict(clock_edges=8, transmitted_byte=value)
    return dict(passed=True, errors=[], observed_terminal_cycle=terminal, observed_final=final,
                observed_cycles=count, spi=spi,
                scope='Public core ports; no SDF delays, pad model, board or silicon')


def rtl_result(packet, summary):
    declaration, result = packet.json['rtl/declaration.json'], packet.json['rtl/result.json']
    require(declaration['schema'] == 'firmware-timeout-rtl-v1' and declaration['clock_hz'] == 20_000_000 and
            declaration['initial_state'] == 'Public synchronous reset, program load, START at PC 0, watchdog 0' and
            declaration['host_contract'] == 'Only the specified RESUME is permitted; no PC/count/TX writes, reload, reset, STOP or clock interruption',
            'timeout RTL scope differs')
    cases = {row['name']: row for row in declaration['cases']}
    names = set(BOUNDS) | UNPROVEN
    require(len(cases) == len(declaration['cases']) == 22 and set(cases) == names,
            'timeout RTL requested case coverage differs')
    checks = {row['name']: row for row in result['checks']}
    require(result['passed'] is True and result['source_unchanged'] is True and
            result['completed'] == result['declared_cases'] == len(result['checks']) == len(checks) == 22 and set(checks) == names,
            'timeout RTL completed case coverage/verdict differs')
    require(summary == dict(cases=22, proven=12, not_proven=10, declaration_member='rtl/declaration.json',
                            result_member='rtl/result.json'), 'timeout RTL summary coverage differs')
    require(packet.json['rtl/compile.json']['returncode'] == 0, 'timeout RTL compilation failed')
    runtime = packet.json['rtl/runtime.json']
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', runtime['container_image']) is not None and
            set(runtime['tools']) == {'iverilog', 'vvp'} and
            all(row['returncode'] == 0 and 'version 11.0' in row['output'] for row in runtime['tools'].values()),
            'timeout runtime identity/version differs')
    actual_proven = 0
    for name, spec in cases.items():
        prefix = 'rtl/' + name + '/'
        expected = name in BOUNDS
        terminal = (101 if name == 'delayed-resume' else BOUNDS.get(name))
        spi_case = name.startswith('generated-spi-master')
        count = 65542 if spi_case else (320006 if name == 'ack-hold-checkpoint-shim' else 600)
        drive = 13 if spi_case else {'ack-hold-checkpoint-shim': 2, 'shipped-ack-before-request': 0}.get(name, 1)
        require(spec['expected_proven'] is expected and spec['expected_bound'] == BOUNDS.get(name) and
                spec['terminal_cycle'] == terminal and spec['observation_cycles'] == count and
                spec['active_directions'] == drive and
                spec['resume_cycle'] == {'delayed-resume': 100, 'resume-at-expiry': 258}.get(name, -1) and
                spec['terminal_fault'] is (expected and name not in ('delayed-resume', 'finite-without-watchdog')) and
                spec['spi_tx'] == (85 if spi_case else None) and
                spec['expected_final_paused'] == (1 if name == 'generated-spi-master-disabled-limit' else None),
                'timeout declared outcome differs: ' + name)
        words = ''.join(f'{word:04x}\n' for word in spec['words'])
        require(packet.text(prefix + 'program.hex') == words, 'timeout loaded image differs')
        cert = packet.json[prefix + 'certificate.json']
        require(cert['schema'] == 'firmware-timeout-v1' and cert['profile'] == 'flex-v3' and
                cert['scope'] == 'from START' and cert['entry_pc'] == cert['initial_loop_counter'] == 0 and
                cert['cycle_origin'] == 'first instruction fetch is cycle 1; START itself is excluded' and
                cert['proven'] is expected and cert['finite_bound_proven'] is expected and
                cert['status'] == ('proven' if expected else 'not_proven') and
                cert['bound_cycles'] == BOUNDS.get(name) and cert['requested_max_cycles'] is None and
                cert['meets_requested_bound'] is None and cert['word_count'] == len(spec['words']) and
                cert['image_sha256'] == hashlib.sha256(words.encode()).hexdigest(),
                'timeout actual certificate differs: ' + name)
        actual_proven += int(cert['proven'])
        observed = packet.json[prefix + 'check.json']
        require(observed == checks[name] and observed['passed'] is True and not observed['checker_errors'] and
                observed['trace_sha256'] == packet.hash(prefix + 'trace.csv') and
                observed['certificate_sha256'] == packet.hash(prefix + 'certificate.json') and
                packet.json[prefix + 'execution.json']['returncode'] == 0,
                'timeout raw check/verdict binding differs: ' + name)
        require(observed['observation'] == trace_observation(packet.text(prefix + 'trace.csv'), spec),
                'timeout raw observation differs: ' + name)
    require(actual_proven == 12, 'timeout actual certificate count differs')
    original = cases['shipped-ack-before-request']['words']
    shim = cases['ack-hold-checkpoint-shim']['words']
    require(len(original) == len(shim) == 50 and shim[0] == 0x300b and shim[1:] == original[1:] and
            'Modified 50-word program' in cases['ack-hold-checkpoint-shim']['note'], 'timeout checkpoint scope differs')
    spi = cases['generated-spi-master']['words']
    mutant = cases['generated-spi-master-disabled-limit']['words']
    require(len(spi) == len(mutant) == 17 and sum(word >> 12 == 14 for word in spi) == 1 and
            mutant == [0xe000 if word >> 12 == 14 else word for word in spi], 'timeout SPI mutation differs')
    return declaration['source_sha256']


def check(root, record, artifact):
    require(record['scope'] == 'retained_firmware_timeout_checks' and
            record['documentation'] == ['docs/firmware-timeout.md', 'experiments/firmware_timeout/README.md'],
            'timeout index scope/documentation differs')
    for path in record['documentation']:
        file_at(root, path)
    summary_id, archive_id = artifact(record['summary']), artifact(record['archive'])
    summary = read_json(file_at(root, summary_id['path']))
    require(summary['schema'] == 'firmware-timeout-evidence-v1' and summary['status'] == 'passed' and
            summary['engineering_baseline'] == BASELINE and summary['scope'] == 'retained_functional_rtl_and_unit_tests' and
            summary['sdf_annotated'] is False and summary['board_or_silicon_measured'] is False,
            'timeout evidence scope/verdict differs')
    descriptor(summary['archive'], archive_id)
    packet = Packet(file_at(root, archive_id['path']), summary['archive'])
    identities = rtl_result(packet, summary['rtl'])
    require(set(identities) == SOURCES and identities['src/flex_core.v'] == RTL['src/flex_core.v'],
            'timeout source coverage/baseline differs')
    source_versions = []
    for name, sha in identities.items():
        require(packet.hash('rtl/source/' + name) == sha,
                'timeout current/retained source differs: ' + name)
        change = compare(root, name, sha)
        if change:
            source_versions.append(change)
    unit = packet.json['unit/result.json']
    require(unit == summary['unit'] and unit['returncode'] == 0 and unit['tests'] == 29 and
            unit['log_sha256'] == packet.hash('unit/tests.log') and
            set(unit['source_sha256']) == {'test/test_firmware_timeout.py', 'tools/firmware_timeout.py'},
            'timeout unit count/verdict/binding differs')
    log = packet.text('unit/tests.log')
    names = re.findall(r'^(test_\w+) \([^\n]+\) \.\.\. ok$', log, re.M)
    require(len(names) == len(set(names)) == 29 and re.search(r'Ran 29 tests in [\d.]+s\s+OK\s*\Z', log),
            'timeout raw unit verdict differs')
    for name, sha in unit['source_sha256'].items():
        require(packet.hash('unit/source/' + name) == sha, 'timeout unit source differs: ' + name)
        change = compare(root, name, sha)
        if change and change not in source_versions:
            source_versions.append(change)
    entrypoints = {artifact_source_path(artifact(key)) for key in record['entrypoints']}
    require(entrypoints == SOURCES | {'test/test_firmware_timeout.py', 'tools/check_firmware_timeout_index.py',
                                      'test/test_submission_index_timeout.py', 'tools/retained_source_versions.py',
                                      'tools/evidence_source_policy.py', 'test/test_retained_source_versions.py'}, 'timeout indexed entrypoints differ')
    return dict(source_files_verified=len(identities) + len(unit['source_sha256']),
                recorded_rtl_cases=22, recorded_proven=12, recorded_not_proven=10, recorded_unit_tests=29,
                simulation_rerun=False, analyzer_reexecuted=False, retained_traces_reaudited=True,
                historical_execution_is_current=False, source_versions=sorted(source_versions, key=lambda row: row['path']))
