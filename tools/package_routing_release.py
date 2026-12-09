#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package the exact promoted flex-v3 source, fresh reviewer run and retained layout.

No simulation or physical flow is started. Existing raw observations are checked
again, then every exported byte/mode and a restored Git checkout are verified.
Hashes establish integrity and provenance within this packet, not authenticity.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.package_final_release import checked, git, inventory, load, require, safe, save, sha, verify_map
from tools.check_routing_evidence import verify as verify_evidence, BASE, MANIFEST_SHA, QUALIFICATION, QUALIFICATION_SHA
from tools.check_routing_release import TESTS, expected_cell_models
from tools.check_routing_submission import verify as verify_submission
from demo.reviewer.routing import CHAPTERS as ROUTING_CHAPTERS, RECIPE_ROUTES

CHAPTERS = set(ROUTING_CHAPTERS)
PHYSICAL_MANIFEST = BASE + '/manifest.json'
SOURCE_CHECKERS = {'submission': 'check_routing_submission.py', 'retained_physical': 'check_routing_evidence.py',
                   'board_linux_migration': 'check_routing_board_migration.py', 'ocaml': 'check_routing_ocaml.py'}


def source_snapshot(root=ROOT):
    require(not git('status', '--porcelain', '--untracked-files=all', cwd=root).strip(),
            'Commit all source changes before packaging; source checkout is dirty')
    commit = git('rev-parse', 'HEAD', cwd=root).decode().strip()
    tree = git('rev-parse', 'HEAD^{tree}', cwd=root).decode().strip()
    source = {}
    for record in git('ls-tree', '-rz', 'HEAD', cwd=root).split(b'\0'):
        if not record:
            continue
        description, raw_name = record.split(b'\t', 1)
        mode, kind, oid = description.decode().split()
        name = raw_name.decode(); safe(name)
        require(kind == 'blob' and mode in ('100644', '100755'), 'Unsupported source entry: ' + name)
        data = git('cat-file', 'blob', oid, cwd=root)
        expected = hashlib.sha256(data).hexdigest()
        checked(root, name, expected)
        source[name] = dict(sha256=expected, bytes=len(data), mode=int(mode[-3:], 8))
    require(bool(source), 'Empty source tree')
    return commit, tree, source


def source_hashes(source):
    return {name: row['sha256'] for name, row in source.items()}


def bind_sources(mapping, hashes):
    require(isinstance(mapping, dict) and mapping, 'Missing child source map')
    for name, digest in mapping.items():
        relative = name.removeprefix('/work/')
        safe(relative)
        require(hashes.get(relative) == digest, 'Child source differs from final release: ' + name)


def check_snapshots(directory, report, hashes):
    bind_sources(report['source_hashes'], hashes)
    require(set(report['source_snapshots']) == set(report['source_hashes']), 'Source snapshot inventory differs')
    prefix = '/work/build/reviewer-output/result/' + directory.name + '/'
    for name, snapshot in report['source_snapshots'].items():
        require(snapshot.startswith(prefix), 'Source snapshot outside child evidence')
        checked(directory, snapshot[len(prefix):], report['source_hashes'][name])
    require(report['inputs_unchanged'] is True, 'Child inputs changed')


def xml_passed(path, name):
    cases = list(ET.parse(path).iter('testcase'))
    require(len(cases) == 1 and cases[0].get('name') == name and
            not any(cases[0].find(tag) is not None for tag in ('failure', 'error', 'skipped')),
            'Incomplete or failed cocotb test: ' + str(path))



def audit_routing_public(directory, report, hashes):
    from experiments.pin_routing.run import audit
    check_snapshots(directory, report, hashes)
    require(report['compiled_from_snapshots'] is True and report['status'] == 'pass', 'Routing public run incomplete')
    require(set(report['source_hashes']) >= {'/work/src/flex_core.v', '/work/src/flex_loader.v', '/work/src/flex_top.v'},
            'Public routing chapter did not compile promoted RTL')
    prefix = '/work/build/reviewer-output/result/routing-public/'
    compiled = [report['source_snapshots'][name] for name in
                ('/work/src/flex_core.v', '/work/src/flex_loader.v', '/work/src/flex_top.v',
                 '/work/experiments/pin_routing/testbench.v')]
    require(report['compile_command'] == ['/opt/oss-cad-suite/bin/iverilog', '-g2012', '-s', 'pin_routing_tb',
            '-o', prefix + 'test.vvp', *compiled], 'Routing public compile command differs')
    observed = audit(directory, checked(directory, 'simulation.log').read_text())
    require(observed['directed_cases'] == 151 and observed['public_port_assertions'] == 1758 and
            all(report[key] == value for key, value in observed.items()), 'Routing public observations differ')
    verify_map(directory, report['evidence_hashes'], ('peer_alone.csv', 'peer_config.csv', 'uart_pin2.csv', 'uart_pin6.csv'))
    for name, row in report['programs'].items():
        checked(directory, name + '.hex', row['sha256'])


def compare_peer_traces(directory, cycles):
    import csv
    captures = []
    for name in ('uart_alone.csv', 'uart_peer_activity.csv'):
        with checked(directory, name).open() as stream:
            rows = list(csv.DictReader(stream))
        require([int(row['cycle']) for row in rows] == list(range(cycles)), 'Host peer trace coverage differs')
        captures.append([(int(row['pins'], 16) >> 4, int(row['oe'], 16) >> 4) for row in rows])
    require(captures[0] == captures[1] and len(set(captures[0])) > 1, 'Host activity changed live peer pins/OE')


def audit_routing_host(directory, report, hashes):
    bind_sources(report['source_hashes'], hashes)
    for name, digest in report['source_hashes'].items():
        checked(directory, 'source/' + name, digest)
    require(report['executed_from_snapshots'] is True and report['inputs_unchanged'] is True and
            report['worker_returncode'] == 0, 'Routing host execution incomplete')
    checked(directory, 'host.vvp', report['executable_sha256'])
    prefix = '/work/build/reviewer-output/result/routing-host/'
    rtl = ['experiments/flexibility/host_tb.v', 'src/flex_core.v',
           'experiments/pin_routing/rtl/flex_loader.v', 'experiments/pin_routing/rtl/flex_top.v']
    require(report['compile_command'] == ['/opt/oss-cad-suite/bin/iverilog', '-g2012', '-s', 'flex_host_tb',
            '-o', prefix + 'host.vvp', *[prefix + 'source/' + name for name in rtl]],
            'Routing host compile command differs')
    result = load(checked(directory, 'public-pins/result.json', report['result_sha256']))
    names = ['invalid_configuration_arguments_cause_no_io', 'default_route_readback_and_complete_commit',
             'running_and_paused_configuration_refused_without_stopping',
             'atomic_cross_engine_conflict_and_explicit_stop_recovery',
             'input_only_aliases_cannot_drive_and_replace_preserves_routes',
             'readback_mismatch_is_reported', 'shared_link_configuration_does_not_stall_or_reset_peer']
    require(result['status'] == 'pass' and result['cases'] == report['cases'] and
            [row['name'] for row in result['cases']] == names, 'Routing host case matrix differs')
    rows = result['cases']
    require(rows[0]['invalid_requests'] == 15 and rows[0]['io_operations'] == 0 and
            rows[1]['engine0']['mapping'] == [7, 2, 5, 0] and rows[1]['engine0']['writable_mask'] == 5 and
            rows[1]['engine1']['mapping'] == [7, 7, 5, 0] and rows[1]['engine1']['writable_mask'] == 0 and
            rows[2]['configuration_commands'] == 0 and rows[2]['states'] == ['running', 'paused'] and
            rows[3]['link_valid'] is True and rows[3]['recovery'] == 'explicit selected STOP' and
            rows[4]['physical_output_enables'] == 0 and rows[4]['firmware_direction'] == 15 and
            rows[5]['rejected'] is True and rows[6]['compared_cycles'] == 2048 and
            rows[6]['implicit_global_resets'] == 0 and rows[6]['peer_running'] is True,
            'Routing host recorded observations differ')
    compare_peer_traces(directory / 'public-pins', 2048)


def audit_architecture_observations(directory, report):
    from experiments.flexibility.run import trace, decode_uart
    log = checked(directory, 'simulation.log').read_text()
    cases = re.findall(r'^PASS (.+)$', log, re.M)
    result = re.search(r'^RESULT cases=(\d+) assertions=(\d+)$', log, re.M)
    require(result is not None and cases == report['cases'] and len(set(cases)) == len(cases) == 32 and
            int(result.group(1)) == report['directed_cases'] == 32 and
            int(result.group(2)) == report['public_port_assertions'] == 11610,
            'Compatibility public-port observations differ')
    verify_map(directory, report['program_hashes'])
    alone, peer = [trace(checked(directory, name)) for name in ('uart_alone.csv', 'uart_peer_activity.csv')]
    require(len(alone) == len(peer) == report['peer_comparison_cycles'] == 16000 and
            [(p >> 4, e >> 4) for p, e in alone] == [(p >> 4, e >> 4) for p, e in peer],
            'Compatibility peer UART traces differ')
    decoded, starts = decode_uart(peer, report['uart_period_core_clocks'])
    require(decoded.decode() == report['decoded_uart'] == 'IRQ READY\r\n' and starts == report['uart_start_cycles'],
            'Compatibility UART decode differs')


def audit_nested_snapshots(directory, report, expected_sources, prefix, top_module):
    require(report['source_hashes'] == expected_sources and set(report['source_snapshots']) == set(expected_sources),
            'Control snapshot source inventory differs')
    for index, (name, digest) in enumerate(expected_sources.items()):
        snapshot = report['source_snapshots'][name]
        require(snapshot == prefix + 'sources/%02d-%s' % (index, Path(name).name),
                'Control snapshot path differs')
        checked(directory, snapshot[len(prefix):], digest)
    require(report['compile_command'] == ['/opt/oss-cad-suite/bin/iverilog', '-g2012', '-s', top_module,
            '-o', prefix + 'test.vvp'] + [report['source_snapshots'][name] for name in list(expected_sources)[:4]],
            'Control compile command differs')


def audit_routing_controls(directory, report, hashes, root=ROOT):
    # These are the frozen runners' inventories, independent of child metadata.
    routing_sources = ('src/flex_core.v', 'experiments/pin_routing/rtl/flex_loader.v',
        'experiments/pin_routing/rtl/flex_top.v', 'experiments/pin_routing/run.py',
        'experiments/pin_routing/testbench.v', 'experiments/pin_routing/plan.md',
        'experiments/pin_routing/check.py')
    compatibility_sources = ('src/project.v', 'src/programmable_output.v',
        'experiments/flexibility/testbench.v', 'experiments/flexibility/run.py',
        'experiments/flexibility/plan.md', 'experiments/flexibility/firmware.py',
        'tools/uart_program.py', 'tools/hardware_profile.py', 'tools/protocol_program.py',
        'experiments/transaction_lifetime/program.py', 'experiments/robust_trigger/program.py')
    require(set(report['source_hashes']) == set(routing_sources) and
            set(report['compatibility_source_hashes']) == set(compatibility_sources),
            'Routing control source inventory differs')
    bind_sources(report['source_hashes'], hashes)
    bind_sources(report['compatibility_source_hashes'], hashes)
    require(report['status'] == 'pass' and report['inputs_unchanged'] is True and report['baseline_files_unchanged'] is True,
            'Routing controls incomplete')
    prefix = '/work/build/reviewer-output/result/routing-controls/'
    originals = report['compatibility_source_hashes']
    before = 'reset_all;frame(0,3,2);status(0,8);pass("invalid_readback_selector_rejected");'
    after = before.replace('frame(0,3,2)', 'frame(0,3,6)')
    fixture_name = 'experiments/flexibility/testbench.v'
    fixture = checked(directory, 'compatibility_sources/' + fixture_name)
    text = fixture.read_text()
    require(text.count(after) == 1 and hashlib.sha256(text.replace(after, before).encode()).hexdigest() == hashes[fixture_name],
            'Compatibility fixture changed beyond the declared selector')
    adjustment = report['compatibility_adjustment']
    require(adjustment['before'] == before and adjustment['after'] == after and
            adjustment['modified_fixture_sha256'] == sha(fixture), 'Compatibility adjustment differs')
    copied = {}
    for name, digest in originals.items():
        actual = sha(checked(directory, 'compatibility_sources/' + name))
        require(actual == (sha(fixture) if name == fixture_name else digest), 'Compatibility copied source differs')
        copied[prefix + 'compatibility_sources/' + name] = actual
    rtl_names = ['src/flex_core.v', 'experiments/pin_routing/rtl/flex_loader.v', 'experiments/pin_routing/rtl/flex_top.v']
    candidate = checked(directory, 'candidate.v')
    # Copied candidate is only the exact qualified source concatenation.
    originals_rtl = [checked(root, name, hashes[name]).read_text() for name in rtl_names]
    require(candidate.read_text() == '\n'.join(originals_rtl), 'Compatibility candidate RTL differs')
    child = load(checked(directory, 'compatibility/report.json'))
    require(child == report['compatibility'] and child['status'] == 'pass' and child['inputs_unchanged'] is True and
            child['compiled_from_snapshots'] is True, 'Compatibility report differs')
    expected = {prefix + 'compatibility_sources/' + name: copied[prefix + 'compatibility_sources/' + name]
                for name in compatibility_sources[:3]}
    expected[prefix + 'candidate.v'] = sha(candidate)
    expected.update({prefix + 'compatibility_sources/' + name: copied[prefix + 'compatibility_sources/' + name]
                     for name in compatibility_sources[3:]})
    audit_nested_snapshots(directory / 'compatibility', child, expected, prefix + 'compatibility/', 'flexibility_tb')
    audit_architecture_observations(directory / 'compatibility', child)
    mutations = {
        'ownership_validation_disabled': ('assign route_conflict[0] = has_conflict(route_shadow[15:0], route_active[31:16]);',
                                         "assign route_conflict[0] = 1'b0;", 'FAIL status'),
        'ownership_mask_disabled': ('descriptor[logical_bit*4 + 3] &&', "1'b1 &&", 'FAIL mapped OUT level'),
    }
    require(len(report['controls']) == 2 and {row['name'] for row in report['controls']} == set(mutations),
            'Routing mutation matrix differs')
    for row in report['controls']:
        name = row['name']; before, after, marker = mutations[name]
        top = checked(directory, name + '/rtl/flex_top.v', row['mutated_top_sha256'])
        require(originals_rtl[2].count(before) == 1 and top.read_text() == originals_rtl[2].replace(before, after),
                'Routing control mutation differs')
        loader = checked(directory, name + '/rtl/flex_loader.v', hashes[rtl_names[1]])
        child = load(checked(directory, name + '/run/report.json', row['report_sha256']))
        log = checked(directory, name + '/run/simulation.log').read_text()
        require(row['rejected'] is True and row['marker'] == marker and marker in log and
                not re.search(r'^RESULT ', log, re.M) and child['status'] == 'fail', 'Routing control was not rejected at its pin check')
        expected = {'/work/src/flex_core.v': hashes['src/flex_core.v']}
        expected[prefix + name + '/rtl/flex_loader.v'] = sha(loader)
        expected[prefix + name + '/rtl/flex_top.v'] = sha(top)
        expected.update({'/work/' + source: hashes[source] for source in (
            'experiments/pin_routing/testbench.v', 'experiments/pin_routing/run.py',
            'experiments/pin_routing/plan.md', 'tools/uart_program.py',
            'tools/protocol_program.py', 'tools/hardware_profile.py')})
        audit_nested_snapshots(directory / name / 'run', child, expected, prefix + name + '/run/', 'pin_routing_tb')


def audit_host_or_isa(directory, report, hashes):
    check_snapshots(directory, report, hashes)
    require(report['executed_from_snapshots'] is True and report['hardware_profile'] == 'flex-v3',
            'Adapter/ISA did not execute routed source snapshots')
    rtl = ['/work/experiments/flexibility/host_tb.v', '/work/src/flex_core.v', '/work/src/flex_loader.v', '/work/src/flex_top.v']
    prefix = '/work/build/reviewer-output/result/' + directory.name + '/'
    require(report['compile_command'] == ['/opt/oss-cad-suite/bin/iverilog', '-g2012', '-s', 'flex_host_tb',
            '-o', prefix + directory.name + '.vvp', *[report['source_snapshots'][name] for name in rtl]],
            'Adapter/ISA compile command differs')
    checked(directory, directory.name + '.vvp', report['executable_sha256'])
    names = {'unchanged', 'lost_engine_selection', 'swapped_snapshot_nibbles'} if directory.name == 'host' else {'unchanged', 'lost_jpin_target_bit6'}
    require({row['name'] for row in report['runs']} == names and len(report['runs']) == len(names), 'Adapter/ISA control matrix differs')
    for run in report['runs']:
        result = load(checked(directory, run['name'] + '/result.json', run['result_sha256']))
        module = 'host.py' if directory.name == 'host' else 'isa.py'
        key = 'adapter_sha256' if directory.name == 'host' else 'isa_sha256'
        checked(directory, run['name'] + '/' + module, run[key])
        if run['name'] == 'unchanged':
            require(run['returncode'] == 0 and result['status'] == 'pass' and result['cases'] == report['positive_cases'],
                    'Positive adapter/ISA observations differ')
        else:
            require(run['returncode'] != 0 and run['rejected'] is True and result['status'] == 'fail' and
                    result['active_case'] == run['expected_failed_case'], 'Deliberate adapter/ISA defect was not rejected')
            if directory.name == 'isa':
                require(result['active_case'] == 'jpin_p3_level0_actual0_target70' and
                        result['failure_observation'] == dict(pins=0, oe=0, expected_pins=10, expected_oe=15),
                        'ISA control public pins differ from its known failure')
    if directory.name == 'host':
        compare_peer_traces(directory / 'unchanged', 16000)
        from experiments.flexibility.run import trace, decode_uart
        rows = trace(directory / 'unchanged/uart_peer_activity.csv')
        decoded, starts = decode_uart(rows, 128)
        event = [bool(p & 4 and oe & 4) for p, oe in rows]
        rises = [i for i in range(1, len(event)) if event[i] and not event[i - 1]]
        record = report['positive_cases'][-1]
        require(decoded.decode() == record['uart'] == 'IRQ READY\r\n' and starts == record['uart_start_cycles'] and
                rises == [record['trigger_rise_cycle']] and
                record['expected_trigger_window'][0] <= rises[0] < record['expected_trigger_window'][1],
                'Host UART decode or trigger event window differs')


def audit_timing_isa(directory, report):
    names = ['jump_loop70', 'jpin3_0_7', 'jpin2_1_4', 'jpin1_0_15', 'jpin0_1_0',
             'word127_pause', 'word127_fallthrough_fault', 'unwritten127_fault', 'full128word_uart',
             'capability_mask0', 'capability_mask5']
    expected_ids = {name + '-engine%d' % engine for name in names for engine in (0, 1)}
    baseline = None
    for folder, key in [('isa', 'isa'), ('lost-jpin-bit-control', 'lost_jpin_bit_control'),
                        ('wrong-physical-pin-control', 'wrong_physical_pin_control')]:
        row = report[key]; place = directory / folder
        verify_map(place, row['artifacts'], ('cases.json', 'metrics.json', 'results.xml', 'simulation.log'))
        predicted, observed = load(place / 'cases.json'), load(place / 'metrics.json')
        require(len(predicted) == len(observed['cases']) == row['cases'] == row['observed_cases'] == 22 and
                {case['id'] for case in predicted} == expected_ids, 'Extended ISA case coverage differs')
        mismatches = []
        for actual, expected in zip(observed['cases'], predicted):
            require(actual['id'] == expected['id'] and expected['hardware_profile'] == 'flex-v3' and
                    len(actual['observations']) == len(expected['expected']), 'Extended ISA identity or trace length differs')
            mapping = list(RECIPE_ROUTES[expected['engine']])
            if key == 'wrong_physical_pin_control':
                mapping[0], mapping[2] = mapping[2], mapping[0]
            mask = 0 if expected['id'].startswith('capability_mask0') else 5 if expected['id'].startswith('capability_mask5') else 15
            require(expected['pin_mapping'] == mapping and expected['writable_mask'] == mask,
                    'Extended ISA physical descriptor differs')
            for cycle, (seen, predicted_cycle) in enumerate(zip(actual['observations'], expected['expected'])):
                require(set(seen) == set(predicted_cycle) == {'output', 'direction', 'running', 'paused', 'fault',
                        'physical_output', 'physical_direction'}, 'ISA physical observations missing')
                if seen != predicted_cycle:
                    mismatches.append(dict(id=expected['id'], cycle=cycle, expected=predicted_cycle, actual=seen))
            if actual['received'] != expected['received']:
                mismatches.append(dict(id=expected['id'], expected_rx=expected['received'], actual_rx=actual['received']))
        require(observed['mismatches'] == mismatches and row['mismatch_count'] == len(mismatches), 'ISA mismatch accounting differs')
        if key == 'isa':
            xml_passed(place / 'results.xml', 'extended_timing_semantics')
            require(not mismatches and row['passed'] is True and row['returncode'] == 0 and observed['status'] == 'passed',
                    'Extended ISA observations differ')
            baseline = predicted
        else:
            xml = list(ET.parse(place / 'results.xml').iter('testcase'))
            require(len(xml) == 1 and xml[0].get('name') == 'extended_timing_semantics' and
                    xml[0].find('failure') is not None and xml[0].find('skipped') is None and
                    xml[0].find('error') is None, 'Timing control did not fail its assertion')
            require(mismatches and row['rejected'] is True and row['passed'] is False and row['returncode'] != 0
                    and observed['status'] == 'failed', 'Timing deliberate defect was not detected')
            for original, control in zip(baseline, predicted):
                require(original['id'] == control['id'] and original['program'] == control['program'] and
                        original['raw_inputs'] == control['raw_inputs'], 'Control changed program or waveform')
                if key == 'wrong_physical_pin_control':
                    require(original['expected'] == control['expected'] and original['received'] == control['received'],
                            'Wrong-pin control changed the prior prediction')
    require(report['rtl_pin_observation_cycles'] == sum(len(case['expected']) for case in baseline) == 5974,
            'ISA observation cycle coverage differs')


def audit_timing_bundle(directory, row, hashes):
    from tools.check_program_timing import digest, validate_bundle, case_requirements
    place = directory / 'replay'
    verify_map(place, row['artifacts'], ('cases.json', 'rtl-metrics.json', 'results.xml', 'simulation.log'))
    bundle, observed = load(place / 'cases.json'), load(place / 'rtl-metrics.json')
    validate_bundle(bundle)
    require(load(directory / 'bundle.json') == bundle and digest(bundle) == row['bundle_sha256'], 'Timing prediction bundle differs')
    bind_sources(row['source_sha256'], hashes)
    require(row['passed'] is True and row['returncode'] == 0 and row['sources_unchanged'] is True and
            observed['status'] == 'passed' and observed['mismatches'] == [], 'Timing replay failed')
    actual = {case['id']: case for case in observed['cases']}
    require(Counter(actual.keys()) == Counter(case['id'] for case in bundle['cases']) and
            len(actual) == len(observed['cases']) == row['cases'], 'Timing case identity differs')
    require(all(all(actual[case['id']].get(key) == value for key, value in case['expected'].items())
                for case in bundle['cases']), 'Timing public-pin observations differ from predictions')
    violations = [dict(id=case['id'], requirements=[name for name, satisfied in
                  case_requirements(bundle['contract'], case, actual[case['id']]).items() if not satisfied])
                  for case in bundle['cases'] if case['reason'] == 'counterexample']
    require(row['violations'] == violations and row['counterexamples_reproduced'] == len(violations),
            'Timing reproduced counterexample accounting differs')
    testname = 'uart_timing_witnesses_replay' if bundle['protocol'] == 'uart_rx' else 'spi_timing_witnesses_replay'
    xml_passed(place / 'results.xml', testname)
    return bundle


def audit_timing(directory, report, hashes):
    bind_sources(report['source_sha256'], hashes)
    expected_names = {'%s-engine%d-%s' % (protocol, engine, placement)
                      for protocol in ('spi_echo', 'uart_rx') for engine in (0, 1)
                      for placement in ('original-code', 'high-code')}
    require(report['sources_unchanged'] is True and report['hardware_profile'] == 'flex-v3' and
            report['engines'] == [0, 1] and set(report['timing']) == expected_names, 'Timing coverage differs')
    audit_timing_isa(directory, report)
    total = analyzed = 0
    for name, entry in report['timing'].items():
        row = entry['replay']; bundle = audit_timing_bundle(directory / name, row, hashes)
        protocol, engine, placement = name.split('-', 2)
        contract = bundle['contract']; engine = int(engine[-1])
        require(bundle['protocol'] == protocol and contract['protocol'] == protocol and
                contract['hardware_profile'] == 'flex-v3' and contract['engine'] == engine and
                contract['pin_mapping'] == RECIPE_ROUTES[engine] and
                contract['writable_mask'] == (2 if protocol == 'spi_echo' else 0),
                'Timing circuit, engine or physical descriptor differs from chapter')
        require((contract['program'][0] == 0x3040) == (placement == 'high-code') and
                entry['program_words'] == len(contract['program']), 'Timing program placement or length differs')
        require(entry['contract_satisfied'] is bundle['analysis']['contract_satisfied'] is True and
                entry['analyzed_cases'] == bundle['analysis']['analyzed_cases'], 'Timing contract/analysis differs')
        total += row['cases']; analyzed += entry['analyzed_cases']
    require(total == 256 and analyzed == 288, 'Timing replay or model coverage differs')
    entry = report['missing_output_permission']
    bundle = audit_timing_bundle(directory / 'missing-output-permission', entry['replay'], hashes)
    contract = bundle['contract']
    require(entry['contract_satisfied'] is bundle['analysis']['contract_satisfied'] is False and
            contract['hardware_profile'] == 'flex-v3' and contract['engine'] == 1 and
            contract['pin_mapping'] == RECIPE_ROUTES[1] and contract['writable_mask'] == 0 and
            contract['protocol'] == 'spi_echo' and entry['replay']['cases'] == 1 and
            entry['replay']['counterexamples_reproduced'] == 1 and
            entry['replay']['violations'][0]['requirements'] == ['response', 'drive'],
            'Missing-output-permission counterexample differs')


def validate_review(run, commit, hashes, root=ROOT):
    require(checked(run, 'source-revision.txt').read_text().strip() == commit, 'Run revision differs from release')
    status = dict(line.split('=', 1) for line in checked(run, 'host-status.txt').read_text().splitlines())
    require(status == dict(status='complete', exit_code='0', source_revision=commit), 'Reviewer wrapper incomplete')
    runtime = dict(line.split('=', 1) for line in checked(run, 'host-runtime.txt').read_text().splitlines())
    require(runtime['endpoint'].startswith('unix://') and runtime['platform'] == 'linux/arm64' and
            runtime['fresh_runtime'] in ('0', '1'), 'Unexpected runtime provenance')
    result = run / 'result'; report = load(checked(result, 'report.json'))
    require(load(checked(result, 'source-manifest.json')) == hashes, 'Reviewer source inventory differs from exact release')
    require(report['schema'] == 'routing-reviewer-v1' and report['status'] == 'complete' and report['revision'] == commit and
            report['hardware_profile'] == 'flex-v3' and report['sources_unchanged'] is True,
            'Reviewer did not complete on the exact release')
    require(set(report['chapters']) == CHAPTERS and set(report['commands']) == CHAPTERS, 'Reviewer chapter matrix incomplete')
    from demo.reviewer import routing
    expected_commands = routing.commands(Path('/work/build/reviewer-output/result'))
    for name, expected in expected_commands.items():
        actual = report['commands'][name]
        require(actual[0] in ('/usr/local/bin/python', '/usr/local/bin/python3') and
                actual[1:] == [value.replace(str(routing.ROOT), '/work') for value in expected[1:]],
                'Reviewer chapter command differs: ' + name)
    verify_map(result, report['artifacts'], ('index.html', 'source-manifest.json', 'runtime-manifest.json', 'physical-binding.json', 'submission-binding.json'))
    require(load(result / 'submission-binding.json') == report['submission_binding'] and
            report['submission_binding'] == verify_submission(root), 'Promoted submission binding differs')
    require(sha(result / 'runtime-manifest.json') == hashes['demo/reviewer/runtime-manifest.json'], 'Runtime recipe changed')
    for name in sorted(CHAPTERS):
        directory = result / name
        child = load(checked(directory, 'report.json', report['chapters'][name]['report_sha256']))
        require(child['status'] == report['chapters'][name]['status'] and child['status'] in ('pass', 'passed'), 'Chapter incomplete: ' + name)
        if name.startswith('recipe-'):
            from experiments.recipe_preflight.reviewer_audit import audit_release
            require(audit_release(directory) == child and child['hardware_profile'] == 'flex-v3' and child['engine'] == int(name[-1])
                    and child['pin_mapping'] == RECIPE_ROUTES[int(name[-1])] and child['writable_mask'] == 4,
                    'Fresh recipe public-port audit differs')
            bind_sources(child['source_sha256'], hashes)
        elif name == 'routing-public':
            audit_routing_public(directory, child, hashes)
        elif name == 'routing-host':
            audit_routing_host(directory, child, hashes)
        elif name == 'routing-controls':
            audit_routing_controls(directory, child, hashes, root)
        elif name in ('host', 'isa'):
            require(child['hardware_profile'] == 'flex-v3', 'Host/ISA circuit differs')
            audit_host_or_isa(directory, child, hashes)
        else:
            audit_timing(directory, child, hashes)
    image, config, final = [load(checked(run, name))[0] for name in ('container-image.json', 'container-config.json', 'container-final.json')]
    require(image['Id'] == config['Image'] == final['Image'] == report['environment']['image_id'], 'Runtime image mismatch')
    require(final['State']['ExitCode'] == 0 and final['State']['OOMKilled'] is False and final['Id'] == config['Id'], 'Reviewer container failed')
    require(config['HostConfig']['NetworkMode'] == 'none' and config['HostConfig']['ReadonlyRootfs'] is True, 'Isolation missing')
    require(any(m['Destination'] == '/work' and m['RW'] is False for m in config['Mounts']), 'Read-only source mount missing')
    for name in ('container-image.json', 'container-config.json'):
        require((run / name).read_bytes() == checked(result, name).read_bytes(), 'Inner/outer runtime receipts differ')
    require(load(result / 'physical-binding.json') == report['physical_binding'] and report['physical_binding']['physical_flow_rerun'] is False and
            report['physical_binding']['qualification_sha256'] == QUALIFICATION_SHA and report['physical_binding']['manifest_sha256'] == MANIFEST_SHA,
            'Retained physical binding differs')
    require(report['physical_binding'] == verify_evidence(root), 'Retained physical raw audit differs')
    return dict(status='passed', chapters=sorted(CHAPTERS), runtime_image=image['Id'],
                fresh_runtime=runtime['fresh_runtime'] == '1', source_commit=commit,
                reviewer_report_sha256=sha(result / 'report.json'), raw_observations_reaudited=True)


def physical_inventory(root, physical_run):
    evidence = verify_evidence(root)
    manifest = load(checked(root, PHYSICAL_MANIFEST, MANIFEST_SHA))
    expected = {}
    for kind, row in evidence['exports'].items():
        name = 'final/' + kind + '/' + Path(row['path']).name
        expected[name] = row['sha256']
    prefix = BASE + '/physical/runs/candidate/'
    for row in manifest['files']:
        name = row['copy'].removeprefix(prefix)
        if name in ('final/metrics.json', '57-openroad-stapostpnr/state_out.json'):
            expected[name] = row['sha256']
    require(len(expected) == 9, 'Qualified physical export inventory differs')
    for name, digest in expected.items():
        checked(physical_run, name, digest)
    return expected


def validate_source_and_evidence(root):
    import importlib
    return {key: importlib.import_module('tools.' + script.removesuffix('.py')).verify(root)
            for key, script in SOURCE_CHECKERS.items()}


def validate_release_checks(directory, commit, tree, hashes, root=ROOT):
    report = load(checked(directory, 'report.json'))
    require(report['schema'] == 'routing-release-checks-v1' and report['status'] == 'passed' and
            report['source_commit'] == commit and report['source_tree'] == tree, 'Release-check source or status differs')
    require(report['source_sha256'] == hashes, 'Release-check source inventory differs from complete release')
    require(report['sources_unchanged'] is True, 'Release-check source changed during execution')
    require(set(report['artifacts']) == set(inventory(directory)) - {'report.json'}, 'Release-check inventory differs')
    verify_map(directory, report['artifacts'])
    rows = report['checks']; names = [row['name'] for row in rows]
    require(len(names) == len(set(names)) and {'official-rtl', 'official-gates', 'promoted-source-binding', 'runtime-preflight'} <= set(names),
            'Required release checks are missing or duplicated')
    for row in rows:
        require(row['returncode'] == 0 and isinstance(row['command'], list) and row['command'], 'Release check failed')
        checked(directory, row['log'], row['log_sha256'])
        require(report['artifacts'].get(row['log']) == row['log_sha256'], 'Release-check log binding differs')
    byname = {row['name']: row for row in rows}
    environment = report['environment']
    image = load(checked(directory, 'image-inspect.json'))[0]
    require(image['Id'] == environment['image_id'] and image['Os'] == 'linux' and image['Architecture'] == 'arm64' and
            environment['execution_network'] == 'none' and environment['source_readonly'] is True and
            environment['endpoint'].startswith('unix://'), 'Release-check runtime binding differs')
    runtime = load(directory / byname['runtime-preflight']['log'])
    require(runtime['runtime_manifest_sha256'] == environment['runtime_manifest_sha256'] == hashes['demo/reviewer/runtime-manifest.json'],
            'Release-check installed runtime recipe differs')
    physical = load(checked(directory, 'physical-binding.json'))
    models = expected_cell_models(root)
    require(physical == report['physical_binding'] and physical['cell_model_sha256'] == models and
            physical['netlist_sha256'] == load(root / QUALIFICATION)['exports']['nl']['sha256'],
            'Release-check gate netlist or functional cell models differ from qualification')
    binding = load(directory / byname['promoted-source-binding']['log'])
    require(binding['schema'] == 'routing-submission-binding-v1' and binding['status'] == 'passed' and
            binding['hardware_profile'] == 'flex-v3' and binding['top_module'] == 'tt_um_stephen_ebert_flex' and
            binding['source_config_sha256'] == hashes['src/config.json'] and binding['metadata_sha256'] == hashes['info.yaml'] and
            binding['physical_manifest_sha256'] == MANIFEST_SHA and binding['physical_flow_rerun'] is False,
            'Release-check submission binding differs')
    bind_sources(binding['rtl_sha256'], hashes)
    expected_tests = TESTS
    for kind in ('rtl', 'gates'):
        row = byname['official-' + kind]
        require(row['results_xml'] == kind + '/results.xml' and report['artifacts'].get(row['results_xml']) == row['results_xml_sha256'],
                'Release-check XML binding differs')
        cases = list(ET.parse(checked(directory, row['results_xml'], row['results_xml_sha256'])).iter('testcase'))
        require(len(cases) == 5 and {case.get('name') for case in cases} == expected_tests and
                [case.get('name') for case in cases] == row['tests'] and
                all(case.get('classname') == ('test_routing_submission' if case.get('name') in
                    {'routes_permissions_and_conflict_preserve_peer', 'stopped_clock_reset_restores_default_routes'}
                    else 'test_flex_submission') for case in cases) and
                not any(case.find(tag) is not None for case in cases for tag in ('failure', 'error', 'skipped')),
                'Release-check raw XML does not pass all five submission tests')
        needed = {'make', '-f', '/work/test/Makefile', 'PROJECT_ROOT=/work', 'HARDWARE_PROFILE=flex-v3',
                  'SIM_BUILD=/checks/' + kind + '/sim_build', 'COCOTB_RESULTS_FILE=/checks/' + kind + '/results.xml',
                  'CMD=/opt/oss-cad-suite/bin/iverilog', 'ICARUS_BIN_DIR=/opt/reviewer/icarus-bin'}
        if kind == 'gates':
            needed |= {'GATES=yes', 'NETLIST=/physical/final/nl/tt_um_stephen_ebert_flex.nl.v', 'PDK_ROOT=/pdk'}
        require(set(row['command']) == needed and len(row['command']) == len(needed), 'Release-check compile command differs')
    return dict(status='passed', report_sha256=sha(directory / 'report.json'), checks=names)


def verify_archive(archive, output):
    """Restore untrusted ZIP paths explicitly; reject traversal, links and extra files."""
    require(not output.exists(), 'Verification output exists; preserved unchanged')
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
        require(len(names) == len(set(names)) and 'MANIFEST.json' in names, 'Duplicate or missing ZIP members')
        require(zipped.testzip() is None, 'ZIP CRC failure')
        manifest = json.loads(zipped.read('MANIFEST.json'))
        require(manifest['schema'] == 'routing-release-files-v1', 'Unsupported release manifest')
        expected = manifest['files']
        require(set(names) == set(expected) | {'MANIFEST.json'}, 'ZIP inventory differs')
        for name in names:
            safe(name)
            info = zipped.getinfo(name)
            require(not info.is_dir() and stat.S_IFMT(info.external_attr >> 16) == stat.S_IFREG, 'Nonregular ZIP entry')
            mode = (info.external_attr >> 16) & 0o7777
            require(mode & 0o7000 == 0, 'Unexpected special permission bits')
            data = zipped.read(name)
            if name != 'MANIFEST.json':
                item = expected[name]
                require(dict(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data), mode=mode) == item,
                        'Archived bytes or mode differ: ' + name)
        output.mkdir(parents=True)
        restored = output / 'release'; restored.mkdir()
        for name in names:
            path = restored / name; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(zipped.read(name)); path.chmod((zipped.getinfo(name).external_attr >> 16) & 0o777)
    source = load(restored / 'SOURCE.json'); commit = source['commit']
    require(manifest['source_commit'] == commit, 'Source and archive revisions differ')
    require(inventory(restored / 'source') == source['files'], 'Reading source snapshot differs')
    clone = output / 'checkout'
    (output / 'bundle-verify.log').write_bytes(git('bundle', 'verify', str(restored / 'source.bundle')))
    (output / 'bundle-clone.log').write_bytes(git('clone', '--no-checkout', str(restored / 'source.bundle'), str(clone)))
    git('config', 'core.hooksPath', '/dev/null', cwd=clone)
    git('remote', 'remove', 'origin', cwd=clone)
    git('checkout', '--detach', commit, cwd=clone)
    actual_commit, tree, files = source_snapshot(clone)
    require(actual_commit == commit and tree == source['tree'] and files == source['files'], 'Restored Git source differs')
    for historical in ('c8b3645', '4c62b91'):
        git('merge-base', '--is-ancestor', historical, 'HEAD', cwd=clone)
    # Execute the restored source's integrity checkers, not the packager's imports.
    checks = {}
    for name in SOURCE_CHECKERS.values():
        command = [sys.executable, '-B', str(clone / 'tools' / name)]
        completed = subprocess.run(command, cwd=clone, capture_output=True, text=True)
        (output / (name + '.log')).write_text(completed.stdout + completed.stderr)
        require(completed.returncode == 0, 'Restored source checker failed: ' + name)
        checks[name] = json.loads(completed.stdout)
    physical = physical_inventory(clone, restored / 'physical')
    acceptance = load(restored / 'ACCEPTANCE.json')
    require(acceptance['source_commit'] == commit and acceptance['status'] == 'passed' and
            acceptance['schema'] == 'routing-release-acceptance-v1', 'Acceptance revision differs')
    require(acceptance['source_checks'] == {key: checks[script] for key, script in SOURCE_CHECKERS.items()}, 'Restored source audits differ')
    require(acceptance['retained_physical'] == physical and acceptance['physical_flow_rerun'] is False
            and acceptance['silicon_tested'] is False and acceptance['published'] is False
            and acceptance['submitted'] is False, 'Acceptance scope or physical exports differ')
    reviewer = validate_review(restored / 'reviewer', commit, source_hashes(files), root=clone)
    require(reviewer == acceptance['reviewer'], 'Restored raw reviewer audit differs')
    release_checks = validate_release_checks(restored / 'release-checks', commit, tree, source_hashes(files), root=clone)
    require(release_checks == acceptance['release_checks'], 'Restored release checks differ')
    result = dict(status='passed', source_commit=commit, source_tree=tree, source_files=len(files),
                  archive_members=len(names), every_byte_and_mode_verified=True, crc_passed=True,
                  restored_bundle_clean=True, restored_source_checks=checks, reviewer=reviewer, release_checks=release_checks,
                  scope='Restoration and raw-evidence audit; no simulation, dependency rebuild or physical flow rerun.')
    save(output / 'report.json', result)
    return result


def readme(commit, reviewer):
    freshness = ('The runtime was rebuilt with Docker layer caching disabled.' if reviewer['fresh_runtime'] else
                 'The runtime reused cached Docker layers; a fresh dependency installation is not claimed.')
    return f'''# Configurable-pin protocol emulator: private release

Exact tested source: `{commit}`. Open [the eight fresh reviewer chapters](reviewer/result/index.html).
Two independent 128-word engines each route four logical pins onto any of eight
physical UIO pins, with exclusive output reservations and shared input capability.

{freshness} The chapters ran in image `{reviewer['runtime_image']}` with read-only
source and networking disabled. `ACCEPTANCE.json` binds their raw observations,
known failing controls, and five current RTL plus five current functional gate tests.

## Reproduce or inspect

Preserve LICENSE, NOTICE and file-level notices. Clone `source.bundle`, check
out `{commit}`, then run `./demo/reviewer/run.sh --hardware-profile flex-v3`
from that checkout. Add `--fresh-runtime` for a new dependency build; dependency
setup needs network access. Execution uses local Docker without networking.
The reading copy in `source/` includes the exact source and reproduction tools.

`physical/` contains the qualified GDS, LEF, DEF, netlists, SDC, SPICE, final
metrics and extracted timing state. The source retained-evidence checker binds
them to the original passed three-corner flow and nine official prechecks.
Packaging does not rerun physical design. Functional gate replay has no SDF.
Board, package, pad, power-integrity and manufactured-silicon measurements are
not established. Historical flex-v2 and legacy-v1 evidence retains its own identity.

The packager restores the ZIP and Git bundle, checks every byte and mode, and
reruns source and raw-observation audits. Hashes establish packet integrity,
not authenticity. No publication, submission or visibility change occurs.
'''


def package(args):
    run, output, physical_run = args.reviewer_run.resolve(), args.output.resolve(), args.physical_run.resolve()
    require(not output.exists(), 'Output exists; preserved unchanged')
    commit, tree, sources = source_snapshot()
    require(not output.is_relative_to(run) and not output.is_relative_to(physical_run), 'Output must not lie inside input evidence')
    hashes = source_hashes(sources)
    checks = validate_source_and_evidence(ROOT)
    reviewer = validate_review(run, commit, hashes)
    release_checks = validate_release_checks(args.release_checks.resolve(), commit, tree, hashes)
    physical = physical_inventory(ROOT, physical_run)
    run_files = {}
    for child in sorted(run.iterdir()):
        if child.name == 'source':
            continue
        require(not child.is_symlink(), 'Run symlink excluded')
        if child.is_dir():
            run_files.update({child.name + '/' + name: item for name, item in inventory(child).items()})
        else:
            require(child.is_file(), 'Nonregular run evidence')
            run_files[child.name] = dict(sha256=sha(child), bytes=child.stat().st_size, mode=child.stat().st_mode & 0o777)
    output.mkdir(parents=True); stage = output / 'release'; stage.mkdir()
    for name, item in sources.items():
        destination = stage / 'source' / name; destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(checked(ROOT, name, item['sha256']), destination); destination.chmod(item['mode'])
    save(stage / 'SOURCE.json', dict(commit=commit, tree=tree, files=sources))
    git('bundle', 'create', str(stage / 'source.bundle'), 'HEAD')
    for name in ('LICENSE', 'NOTICE'):
        shutil.copyfile(stage / 'source' / name, stage / name)
    for name, item in run_files.items():
        destination = stage / 'reviewer' / name; destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(checked(run, name, item['sha256']), destination); destination.chmod(item['mode'])
        require(sha(destination) == item['sha256'], 'Run changed during copy')
    for name, digest in physical.items():
        destination = stage / 'physical' / name; destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(checked(physical_run, name, digest), destination)
        require(sha(destination) == digest, 'Physical export changed during copy')
    shutil.copytree(args.release_checks.resolve(), stage / 'release-checks')
    require(validate_release_checks(stage / 'release-checks', commit, tree, hashes) == release_checks, 'Release checks changed during copy')
    save(stage / 'ACCEPTANCE.json', dict(schema='routing-release-acceptance-v1', status='passed', source_commit=commit,
        reviewer=reviewer, source_checks=checks, release_checks=release_checks, retained_physical=physical, physical_flow_rerun=False,
        silicon_tested=False, published=False, submitted=False))
    (stage / 'README.md').write_text(readme(commit, reviewer))
    save(stage / 'MANIFEST.json', dict(schema='routing-release-files-v1', source_commit=commit, files=inventory(stage)))
    archive = output / ('protocol-emulator-flex-v3-' + commit[:12] + '.zip')
    with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED, compresslevel=6) as zipped:
        for path in sorted(stage.rglob('*')):
            if path.is_file():
                zipped.write(path, path.relative_to(stage).as_posix())
    restored = verify_archive(archive, output / 'restoration')
    require(source_snapshot() == (commit, tree, sources), 'Source changed during packaging')
    receipt = dict(schema='routing-release-package-v1', status='passed', source_commit=commit, source_tree=tree,
        source_files=len(sources), reviewer=reviewer, release_checks=release_checks, physical_flow_rerun=False, silicon_tested=False,
        archive=dict(file=archive.name, sha256=sha(archive), bytes=archive.stat().st_size,
                     members=restored['archive_members'], every_byte_and_mode_verified=True, crc_passed=True),
        restored_bundle_clean=True, restored_sources_verified=restored['source_files'], published=False, submitted=False)
    save(output / 'report.json', receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reviewer-run', type=Path)
    parser.add_argument('--physical-run', type=Path)
    parser.add_argument('--release-checks', type=Path)
    parser.add_argument('--verify-archive', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.verify_archive:
        require(not args.reviewer_run and not args.physical_run and not args.release_checks, 'Choose packaging or archive verification')
        result = verify_archive(args.verify_archive.resolve(), args.output.resolve())
    else:
        require(args.reviewer_run and args.physical_run and args.release_checks,
                'Packaging requires --reviewer-run, --physical-run and --release-checks')
        result = package(args)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
