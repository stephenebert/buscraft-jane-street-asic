# SPDX-License-Identifier: Apache-2.0
"""Bind retained checker/firmware regressions without executing their code."""
import copy
import json
import re
import tarfile
import xml.etree.ElementTree as ET

try:
    from tools.check_submission_index import BASELINE, RTL, digest, file_at, read_json, require, unique_object
    from tools.check_hardware_limits_index import Archive, descriptor
    from tools.retained_source_versions import artifact_source_path, compare
except ModuleNotFoundError:
    from check_submission_index import BASELINE, RTL, digest, file_at, read_json, require, unique_object
    from check_hardware_limits_index import Archive, descriptor
    from retained_source_versions import artifact_source_path, compare

PARENT = '4f6be70829f0c18d479b0c724cd2fe81853b6e31'
CHECKOUT = '3599ec4dd0eab5732fa25da3f10d9974140fc179'
# Independent pins for the two retained packets, rather than a digest supplied
# by the packet being checked. These identify historical inputs, not fresh runs.
REGRESSION_INVENTORY = '445250ea5524262a5fb39a31ccb476218514a487af0edf3503bc0afac74c8718'
CHECKOUT_INVENTORY = '47642f4082f104e4d06ce049e06c1eb2d1d4cd8f2a3e6d651a8ec05d18e55743'
LOADER_CASES = {
    'stop_preserves_program_byte_and_address', 'clear_invalidates_byte_and_fresh_load_works',
    'address_invalidates_byte', 'stop_rolls_back_route_shadow_but_retains_argument',
    'clear_preserves_active_route_but_invalidates_argument',
}
FIRMWARE_SOURCES = {
    'tools/protocol_program.py', 'tools/uart_program.py', 'experiments/flexibility/firmware.py',
    'experiments/flexibility/isa.py', 'experiments/flexibility/check_isa.py',
    'experiments/short_pulse_linux/program.py', 'test/test_firmware_validation.py',
    'test/test_assembler_guards.py', 'test/test_uart_program.py', 'test/test_protocol_program.py',
    'test/test_flex_timing_profile.py',
}
GENERATOR_COUNTS = dict(zip((
    'tools.uart_program.uart_program', 'tools.protocol_program.uart_rx_program',
    'tools.protocol_program.spi_master_program', 'tools.protocol_program.spi_target_program',
    'tools.protocol_program.i2c_write_program', 'tools.protocol_program.i2c_read_program',
    'tools.protocol_program.breakpoint_swd_program', 'experiments.flexibility.firmware.long_uart',
    'experiments.short_pulse_linux.program.uart_firmware', 'experiments.short_pulse_linux.program.firmware',
    'experiments.flexibility.isa.jump_loop70', 'experiments.flexibility.isa.jump127',
    'experiments.flexibility.isa.jpin_p3_level0_actual0_target70',
    'experiments.flexibility.isa.jpin_p2_level1_actual1_target90',
    'experiments.flexibility.isa.jpin_p1_level0_actual1_target110',
    'experiments.flexibility.isa.jpin_p0_level1_actual0_target100',
), (2406, 6, 6, 3, 6, 6, 6, 43, 1, 20, 1, 1, 1, 1, 1, 1)))


class Packet(Archive):
    def __init__(self, path, count, inventory_sha256):
        self.path = path
        super().__init__(path, inventory_sha256=inventory_sha256, count=count)

    def text(self, name):
        # Archive has already rejected unsafe/non-regular/duplicate members.
        require(self.files[name]['bytes'] < 8 * 1024 * 1024, 'oversized follow-up text')
        with tarfile.open(self.path, 'r:gz') as bundle:
            return bundle.extractfile(name).read().decode('utf-8')


def sources(root, identities, packet=None, prefix='', changes=None):
    for name, sha in identities.items():
        if name != 'experiments/flexibility/plan.md':
            try:
                change = compare(root, name, sha)
                if change and changes is not None and change not in changes:
                    changes.append(change)
            except ValueError as error:
                raise ValueError('current follow-up source differs: ' + name) from error
        if packet is not None:
            require(packet.hash(prefix + name) == sha, 'follow-up source snapshot differs: ' + name)
    return len(identities)


def firmware_result(report):
    require(report['schema'] == 'firmware-validation-followup-v1' and report['status'] == 'pass' and
            report['baseline_commit'] == PARENT, 'firmware follow-up identity differs')
    require(set(report['sources']) == FIRMWARE_SOURCES, 'firmware follow-up source coverage differs')
    comparison = report['comparison']
    counts = {name: row['count'] for name, row in comparison['by_generator'].items()}
    require(counts == GENERATOR_COUNTS and comparison['images'] == sum(counts.values()) == 2509 and
            comparison['all_words_and_labels_identical'] is True, 'firmware comparison coverage/verdict differs')
    require(all(re.fullmatch('[0-9a-f]{64}', row['ordered_image_hashes_sha256'])
                for row in comparison['by_generator'].values()), 'firmware comparison digest missing')
    tests = {row['name']: row for row in report['tests']}
    require(len(tests) == len(report['tests']) == 3 and set(tests) == {'unit', 'optimized-unit', 'profile-pytest'} and
            all(row['returncode'] == 0 for row in tests.values()), 'firmware test outcomes differ')
    for name in ('unit', 'optimized-unit'):
        require(re.search(r'Ran 27 tests in [\d.]+s\s+OK\Z', tests[name]['output']), 'firmware unit count/verdict differs')
    require(re.search(r'50 passed in [\d.]+s\Z', tests['profile-pytest']['output']), 'firmware profile verdict differs')


def loader_result(report):
    expected = {(engine, name) for engine in (0, 1) for name in LOADER_CASES}
    require(report['schema'] == 'loader-contract-v1' and report['status'] == 'passed' and
            len(report['cases']) == 10 and {(row['engine'], row['case']) for row in report['cases']} == expected,
            'loader follow-up coverage/verdict differs')
    return expected


def pytest_result(text, summary):
    require('<!DOCTYPE' not in text and '<!ENTITY' not in text, 'unsupported follow-up XML declaration')
    try:
        xml = ET.fromstring(text)
    except ET.ParseError as error:
        raise ValueError('invalid follow-up test XML') from error
    suites = list(xml.findall('testsuite'))
    require(xml.tag == 'testsuites' and len(suites) == 1, 'follow-up pytest suite coverage differs')
    suite = suites[0]
    expected = dict(tests=119, failures=0, errors=0, skipped=0)
    require(summary == expected and all(suite.get(key) == str(value) for key, value in expected.items()) and
            len(suite.findall('testcase')) == 119 and not list(suite.iter('failure')) and
            not list(suite.iter('error')) and not list(suite.iter('skipped')),
            'follow-up pytest count/verdict differs')
    names = {(row.get('classname'), row.get('name')) for row in suite.findall('testcase')}
    require(len(names) == 119, 'duplicate follow-up pytest case')


def isa_result(report, packet):
    require(report['schema'] == 'flexibility-assembler-v1' and report['status'] == 'pass' and
            report['hardware_profile'] == 'flex-v3' and report['inputs_unchanged'] is True and
            report['executed_from_snapshots'] is True, 'ISA follow-up identity/verdict differs')
    runs = {row['name']: row for row in report['runs']}
    require(len(runs) == len(report['runs']) == 2 and set(runs) == {'unchanged', 'lost_jpin_target_bit6'},
            'ISA follow-up run coverage differs')
    for name, row in runs.items():
        prefix = 'isa-regression-01/' + name + '/'
        require(row['result_sha256'] == packet.hash(prefix + 'result.json') and
                row['isa_sha256'] == packet.hash(prefix + 'isa.py'), 'ISA worker identity differs')
    good = packet.json['isa-regression-01/unchanged/result.json']
    bad = packet.json['isa-regression-01/lost_jpin_target_bit6/result.json']
    cases = report['positive_cases']
    require(good['status'] == 'pass' and runs['unchanged']['returncode'] == 0 and
            cases == good['cases'] and len(cases) == len({row['name'] for row in cases}) == 8,
            'ISA positive case coverage/verdict differs')
    require(cases[0] == dict(name='invalid_assembly_before_io', rejected=12) and
            cases[1]['name'] == 'legacy_branch_encodings_preserved' and cases[1]['encoding_comparisons'] == 640 and
            cases[2] == dict(name='jmp_and_loop_label70_execute', target=70, shifted_value=4, shifts=3, pins=4, oe=4) and
            cases[3] == dict(name='jmp_label127_and_boundary_resume', target=127, words=128, resume_past127_faulted=True),
            'ISA boundary outcomes differ')
    expected_branches = [(3,0,0,70,True,10,0), (2,1,1,90,True,10,1),
                         (1,0,1,110,False,5,1), (0,1,0,100,False,5,0)]
    for row, expected in zip(cases[4:], expected_branches):
        actual = tuple(row[key] for key in ('pin','requested_level','observed_input','target','taken','output','received'))
        require(actual == expected, 'ISA branch outcome differs')
    mutant = runs['lost_jpin_target_bit6']
    observation = dict(pins=0, oe=0, expected_pins=10, expected_oe=15)
    require(bad['status'] == 'fail' and mutant['returncode'] == 1 and mutant['rejected'] is True and
            bad['active_case'] == mutant['expected_failed_case'] == 'jpin_p3_level0_actual0_target70' and
            bad['failure_observation'] == mutant['observation'] == observation and
            bad['failure'] == mutant['observed_failure'] and bad['cases'] == cases[:4],
            'ISA mutation rejection differs')
    for name, sha in report['generated_hashes'].items():
        require(name.startswith('/evidence/') and packet.hash(name[len('/evidence/'):]) == sha,
                'ISA generated image binding differs')


def checkout_result(report, packet):
    require(report['schema'] == 'checker-followup-clean-checkout-v1' and report['status'] == 'passed' and
            report['verified_source_commit'] == CHECKOUT and report['checkout_clean_before_and_after'] is True and
            report['focused_unit_tests'] == 38 and
            report['scope'] == 'Fresh local full-history source checkout with shared Git objects. Python/Git only; corrected saved-evidence audits and unit regressions. No fresh dependency installation, solver, simulator, hosted build or silicon test.',
            'historical checker checkout scope differs')
    archived = packet.json['clean-checkout.json']
    normalized = copy.deepcopy(report)
    normalized.pop('evidence'); normalized.pop('focused_unit_tests')
    require(len(normalized['checks']) == len(archived['checks']) == 5, 'checker checkout coverage differs')
    for row, saved in zip(normalized['checks'], archived['checks']):
        command = row.pop('documented_command')
        recorded = saved['command']
        require(command[0] == 'python3' and recorded[0].endswith('/python3') and
                (command[1:] == recorded[1:] or ('--output' in command and command[:-1][1:] == recorded[:-1][1:])),
                'checker checkout command differs')
        row['command'] = recorded
    require(normalized == archived, 'checker checkout standalone/archive differs')
    checks = {row['name']: row for row in report['checks']}
    require(len(checks) == 5 and set(checks) == {'hardware-binding','submission-index','sdf-restoration','io-restoration','unit-regressions'} and
            all(row['exit_code'] == 0 for row in checks.values()), 'checker checkout outcomes differ')
    for name, row in checks.items():
        require(row['log_sha256'] == packet.hash(name + '-clean.log'), 'checker checkout log binding differs')
    old = checks['submission-index']['result']
    require(old['status'] == 'passed' and old['artifacts_verified'] == 76 and
            old['retained_source_files_verified'] == 376 and old['simulation_rerun'] is False and
            old['physical_flow_rerun'] is False and old['fresh_dependency_execution_performed'] is False,
            'historical checker index receipt was relabeled current')
    require(checks['sdf-restoration']['result'] == packet.json['sdf-verification.json'] and
            checks['io-restoration']['result'] == packet.json['io-verification.json'] and
            checks['io-restoration']['result']['solver_executed'] is False,
            'checker checkout restoration binding differs')
    require(re.search(r'Ran 38 tests in [\d.]+s\s+OK\s*\Z', packet.text('unit-regressions-clean.log')),
            'checker checkout unit outcome differs')
    require(report['collector_history'] == packet.json['collector-attempt-01.json'] and
            report['collector_history']['collector_sha256'] == packet.hash('verify_checkout-attempt-01.py'),
            'checker checkout collector failure history differs')


def check(root, record, artifact):
    require(record['scope'] == 'retained_checker_and_firmware_followup' and
            set(record['families']) == {'firmware','regressions','loader','checkout'}, 'required checker follow-up family missing')
    require(record['documentation'] == ['docs/checker-followup.md'], 'checker follow-up documentation missing')
    for name in record['documentation']:
        file_at(root, name)
    ids = {family: {role: artifact(key) for role,key in roles.items()} for family,roles in record['families'].items()}
    required = dict(firmware={'summary'}, regressions={'summary','archive'}, loader={'summary'}, checkout={'summary','archive'})
    require(all(set(roles) == required[family] for family,roles in ids.items()), 'checker follow-up roles differ')
    reports = {family: read_json(file_at(root, roles['summary']['path'])) for family,roles in ids.items()}
    firmware, regression, loader, checkout = (reports[name] for name in ('firmware','regressions','loader','checkout'))
    firmware_result(firmware)
    source_versions = []
    source_count = sources(root, firmware['sources'], changes=source_versions)
    entries = {artifact_source_path(artifact(key)) for key in record['entrypoints']}
    require(FIRMWARE_SOURCES | {'experiments/loader_contract/run.py','experiments/loader_contract/testbench.v'} <= entries,
            'required checker follow-up executable source missing')
    require(regression['schema'] == 'checker-followup-regressions-v1' and regression['status'] == 'passed' and
            regression['engineering_baseline'] == BASELINE and regression['source_parent_commit'] == PARENT and
            regression['protected_files_unchanged'] is True, 'checker regression identity differs')
    descriptor(regression['archive'], ids['regressions']['archive'])
    packet = Packet(file_at(root, ids['regressions']['archive']['path']), 56, REGRESSION_INVENTORY)
    require(all(regression['protected_sha256'][name] == sha for name,sha in RTL.items()), 'checker regression baseline differs')
    sources(root, regression['protected_sha256'], changes=source_versions)
    pytest_result(packet.text('regressions.xml'), regression['pytest'])
    require(regression['isa'] == dict(status='pass', positive_cases=8, mutation_controls=1,
                                     report_member='isa-regression-01/report.json'), 'checker ISA summary differs')
    isa = packet.json[regression['isa']['report_member']]
    isa_result(isa, packet)
    isa_sources = {}
    for name, sha in isa['source_hashes'].items():
        require(name.startswith('/work/'), 'ISA source path differs')
        path = name[len('/work/'):]
        require(isa['source_snapshots'][name] == '/evidence/isa-regression-01/source/' + path,
                'ISA snapshot path differs')
        isa_sources[path] = sha
    require(set(isa_sources) == set(RTL) | {'experiments/flexibility/isa.py',
            'experiments/flexibility/check_isa.py', 'experiments/flexibility/host.py',
            'experiments/flexibility/host_tb.v', 'experiments/flexibility/check_host.py',
            'experiments/flexibility/plan.md', 'tools/hardware_profile.py', 'tools/protocol_program.py'},
            'ISA source coverage differs')
    source_count += sources(root, isa_sources, packet, 'isa-regression-01/source/', source_versions)
    loader_result(loader)
    require(loader['baseline_commit'] == BASELINE and loader['runtime_image'] == regression['runtime_image'] == firmware['test_runtime']['docker_image'] and
            regression['loader'] == dict(cases=10, receipt=ids['loader']['summary']['path'], receipt_sha256=ids['loader']['summary']['sha256']),
            'loader follow-up summary binding differs')
    saved_loader = {key:value for key,value in loader.items() if key not in ('baseline_commit','runtime_image','simulation_log')}
    packet.same('loader-contract-01/result.json', saved_loader)
    require(loader['simulation_log'] == packet.text('loader-contract-01/simulation.log'), 'loader simulation log differs')
    for engine,name in loader_result(loader):
        require(loader['simulation_log'].splitlines().count('PASS engine=%d %s' % (engine,name)) == 1, 'loader result/log coverage differs')
    source_count += sources(root, loader['source_sha256'], changes=source_versions)
    for name in ('experiments/loader_contract/run.py','experiments/loader_contract/testbench.v'):
        require(packet.hash('source/' + name) == loader['source_sha256'][name], 'loader source snapshot differs')
    descriptor(checkout['evidence'], ids['checkout']['archive'])
    require(checkout['evidence']['files'] == 11, 'checkout inventory coverage differs')
    cp = Packet(file_at(root, ids['checkout']['archive']['path']), 11, CHECKOUT_INVENTORY)
    checkout_result(checkout, cp)
    return dict(families_checked=4, source_files_verified=source_count, recorded_firmware_images=2509,
                recorded_unit_tests=119, recorded_loader_cases=10, recorded_isa_cases=8,
                historical_checkout_source=CHECKOUT, historical_checkout_is_current_execution=False,
                evidence_reexecuted=False, historical_execution_is_current=False,
                source_versions=sorted(source_versions, key=lambda row: row['path']))
