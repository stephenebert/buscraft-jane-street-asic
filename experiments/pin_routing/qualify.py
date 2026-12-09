#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit completed pin-routing physical, official-precheck and gate receipts.

No flow is launched or repaired. Use a fresh --output directory: failed audits
are retained. Passing this bounded qualification does not promote a release.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
TOP = 'tt_um_stephen_ebert_flex'
CHECKS = ['KLayout pin label overlapping drawing', 'KLayout SG13CMOS5L DRC',
          'KLayout zero area', 'KLayout Checks', 'Pin check', 'Boundary check',
          'Layer check', 'Cell name check', 'Analog pin check']


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def check_completion(prepared, process, completed):
    require(completed.get('status') == 'passed' and type(completed.get('exit_code')) is int
            and completed['exit_code'] == 0 and completed.get('image') == prepared['image'],
            'physical flow did not complete successfully in its prepared image')
    state = completed.get('state', {})
    require(state.get('Status') == 'exited' and state.get('Running') is False
            and type(state.get('ExitCode')) is int and state['ExitCode'] == 0
            and state.get('OOMKilled') is False and not state.get('Error'),
            'physical container did not exit cleanly')
    require(process.get('launch_returncode') == 0 and completed.get('container_id')
            == process.get('stdout', '').strip(), 'flow launch/container identity differs')
    command = process.get('command', [])
    require(command.count('--detach') == 1 and
            [item for item in command if item != '--detach'] == prepared['flow_command'],
            'executed command differs from prepared fresh flow')


def check_case_log(log, receipt):
    passed = re.findall(r'^PASS (.+)$', log, re.M)
    totals = re.findall(r'^RESULT cases=(\d+) assertions=(\d+)$', log, re.M)
    require(len(totals) == 1 and len(passed) == len(set(passed))
            and passed == receipt['cases'] and len(passed) == receipt['directed_cases']
            and [int(value) for value in totals[0]] ==
            [receipt['directed_cases'], receipt['public_port_assertions']],
            'raw simulation outcomes differ from receipt')


def postflight_inputs(prepared, preflight, destination):
    """Re-read resolved inputs after completion, without changing their mounts."""
    record = dict(schema='pin-routing-postflight-inputs-v1', status='failed',
                  observed_at_utc=datetime.now(timezone.utc).isoformat(), files={},
                  image=prepared['image'], errors=[], limits=[
                      'Resolved configuration files only; not every transitive runtime file.',
                      'Post-run equality cannot prove no temporary host-side change occurred during execution.'])
    try:
        command = prepared['flow_command']
        require(command[:2] == ['docker', '--host'] and command[2].startswith('unix://'),
                'postflight requires the prepared local Docker socket')
        mounts = []
        for index, argument in enumerate(command[:-1]):
            if argument == '--mount':
                mounts.append(dict(item.split('=', 1) if '=' in item else (item, True)
                                   for item in command[index + 1].split(',')))
        image_files = {}
        for source, expected in preflight['resolved_file_sha256'].items():
            matches = [mount for mount in mounts if Path(source).is_relative_to(mount['target'])]
            observation = dict(expected_sha256=expected)
            if matches:
                mount = max(matches, key=lambda item: len(item['target']))
                require(mount.get('type') == 'bind' and mount.get('readonly') is True,
                        'resolved input is not read-only mounted: ' + source)
                path = Path(mount['source']) / Path(source).relative_to(mount['target'])
                observation.update(host_path=str(path), actual_sha256=sha(path))
            else:
                require(source.startswith('/nix/store/'), 'unmapped resolved input: ' + source)
                image_files[source] = expected
            record['files'][source] = observation
        if image_files:
            code = ('import json,hashlib,sys;'
                    'print(json.dumps({p:hashlib.sha256(open(p,"rb").read()).hexdigest()'
                    ' for p in json.loads(sys.argv[1])},sort_keys=True))')
            argv = command[:3] + ['run', '--rm', '--pull', 'never', '--network', 'none',
                                  '--entrypoint', 'python3', prepared['image'], '-I', '-c',
                                  code, json.dumps(sorted(image_files))]
            result = subprocess.run(argv, capture_output=True, text=True, timeout=60)
            record['image_read'] = dict(command=argv, returncode=result.returncode,
                                        stdout=result.stdout, stderr=result.stderr)
            require(result.returncode == 0, 'pinned image input read failed')
            actual = json.loads(result.stdout)
            require(set(actual) == set(image_files), 'image input set differs')
            for source, digest in actual.items():
                record['files'][source]['actual_sha256'] = digest
        require(set(record['files']) == set(preflight['resolved_file_sha256']), 'postflight input set incomplete')
        record['errors'] = [source for source, item in record['files'].items()
                            if item.get('actual_sha256') != item['expected_sha256']]
        require(not record['errors'], 'resolved input bytes differ after flow')
        record['status'] = 'passed'
    except Exception as error:
        record['errors'].append(str(error))
    destination.write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--physical-root', type=Path, required=True)
    parser.add_argument('--precheck', type=Path, required=True)
    parser.add_argument('--routed', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, default=ROOT / 'build/flexibility-physical-05')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    require(not output.exists(), 'use a fresh output directory to preserve prior audits')
    output.mkdir(parents=True)
    report = dict(schema='pin-routing-physical-qualification-v1', status='failed',
                  release_promoted=False, manufactured_silicon_tested=False, limits=[
                      'Local pinned flow, nominal extracted RC and three cell PVT corners.',
                      'Generic block I/O constraints; no package, board or analog pad qualification.',
                      'No measured power or top-level power-integrity qualification; no voltage-source location file supplied.',
                      'Default constraints model reset as a timed input, not arbitrary asynchronous release.',
                      'Functional gate replay has no SDF; no exhaustive equivalence or analog glitch proof.',
                      'Independent KLayout checks are the official precheck; flow KLayout DRC/XOR and EQY remain disabled.',
                      'Netgen LVS uses routed DEF/LEF extraction with library SPICE; it is not transistor extraction from the exported GDS.',
                      'Passing this candidate audit does not migrate adapters or replace the verified release.'])
    evidence = {}

    def bind(path, expected=None):
        path = Path(path).resolve()
        require(path.is_file(), 'missing evidence: ' + str(path))
        digest = sha(path)
        require(expected is None or digest == expected, 'changed evidence: ' + str(path))
        require(str(path) not in evidence or evidence[str(path)]['sha256'] == digest,
                'evidence changed between reads: ' + str(path))
        evidence[str(path)] = dict(sha256=digest, bytes=path.stat().st_size)
        return path

    def load(path):
        return read(bind(path))

    def artifacts(directory, record, key):
        for name, digest in record[key].items():
            relative = Path(name)
            require(not relative.is_absolute() and '..' not in relative.parts,
                    'unsafe artifact path: ' + name)
            path = directory / relative
            require(directory in path.resolve().parents, 'escaping artifact: ' + name)
            bind(path, digest)

    rc = 1
    try:
        physical, baseline = args.physical_root.resolve(), args.baseline.resolve()
        run = physical / 'runs/candidate'
        prepared = load(physical / 'preparation.json')
        preflight = load(physical / 'preflight.json')
        resolved = load(run / 'resolved.json')
        require(prepared.get('schema') == 'pin-routing-physical-preparation-v1'
                and prepared.get('fresh_synthesis') is True
                and prepared.get('initial_state_imported') is False
                and prepared.get('electrical_and_acceptance_limits_changed') is False,
                'wrong physical preparation or relaxed limits')
        require(preflight.get('status') == 'passed' and not preflight.get('errors')
                and preflight.get('resolved_config_changes') == {}
                and set(preflight['resolved_file_changes']) == {'/input/flex_loader.v', '/input/flex_top.v'},
                'preflight did not preserve the qualified constraints and inputs')
        expected_files = load(baseline / 'preflight.json')['resolved_file_sha256'].copy()
        for name in ('flex_loader.v', 'flex_top.v'):
            expected_files['/input/' + name] = prepared['candidate_rtl_sha256'][
                'experiments/pin_routing/rtl/' + name]
        require(preflight['resolved_file_sha256'] == expected_files,
                'resolved input manifest omits or changes files beyond candidate loader/top')
        require(resolved == load(physical / 'preflight-resolved.json') ==
                load(baseline / 'runs/candidate/resolved.json'),
                'executed constraints differ from preflight or qualified baseline')
        require(sha(bind(physical / 'input/config.json', prepared['config_sha256'])) ==
                sha(bind(baseline / 'input/config.json')), 'physical configuration bytes differ')
        for item in prepared['input_files']:
            bind(item['original'], item['sha256'])
            bind(item['snapshot'], item['sha256'])
        for name, digest in prepared['candidate_rtl_sha256'].items():
            bind(ROOT / name, digest)
            bind(physical / 'input' / Path(name).name, digest)
        require(load(physical / 'image-inspect.json')['Id'] == prepared['image'], 'physical image differs')
        completed, process = load(physical / 'completion.json'), load(physical / 'process.json')
        check_completion(prepared, process, completed)
        bind(physical / 'flow.log', completed.get('flow_log_sha256'))
        if 'process_sha256' in completed:
            bind(physical / 'process.json', completed['process_sha256'])
        postflight_path = output / 'postflight-inputs.json'
        postflight = postflight_inputs(prepared, preflight, postflight_path)
        bind(postflight_path)
        report['postflight_inputs'] = dict(path=str(postflight_path), sha256=sha(postflight_path),
                                           status=postflight['status'], files=len(postflight['files']))
        require(postflight['status'] == 'passed', 'postflight input check failed: ' + str(postflight['errors']))
        for observation in postflight['files'].values():
            if 'host_path' in observation:
                bind(observation['host_path'], observation['expected_sha256'])
        report['source_commit'] = process.get('source_commit')
        report['rtl_sha256'] = prepared['candidate_rtl_sha256']

        checker_path = bind(ROOT / 'tools/check_physical_reports.py')
        spec = importlib.util.spec_from_file_location('unchanged_physical_checker', checker_path)
        checker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        metrics = load(run / 'final/metrics.json')
        errors = checker.check_reports(metrics, resolved)
        require(not errors, '; '.join(errors))
        last = list(run.glob('*-misc-reportmanufacturability/state_out.json'))
        require(len(last) == 1, 'missing or ambiguous final flow state')
        state = load(last[0])
        require(state['metrics'] == metrics, 'final metrics differ from completed flow state')

        def execution_path(value):
            path = Path(value)
            require(path.is_relative_to('/output'), 'unexpected flow state path: ' + value)
            return physical / path.relative_to('/output')

        exports = {}
        for kind, extension in (('nl', 'nl.v'), ('gds', 'gds'), ('lef', 'lef'), ('sdc', 'sdc'),
                                ('def', 'def'), ('pnl', 'pnl.v'), ('spice', 'spice')):
            final = bind(run / 'final' / kind / (TOP + '.' + extension))
            bind(execution_path(state[kind]), sha(final))
            exports[kind] = dict(path=str(final), sha256=sha(final))
        require(set(state['spef']) == {'nom_*'}, 'unexpected extracted RC corner set')
        spef = bind(run / 'final/spef/nom' / (TOP + '.nom.spef'))
        bind(execution_path(state['spef']['nom_*']), sha(spef))
        timing_steps = list(run.glob('*-openroad-stapostpnr'))
        require(len(timing_steps) == 1, 'missing or ambiguous extracted timing stage')
        coverage = {}
        for corner in resolved['STA_CORNERS']:
            directory = timing_steps[0] / corner
            # Require fresh per-corner reports: flow state dictionaries also
            # carry earlier stage values, which are not signoff evidence.
            sta_log = bind(directory / 'sta.log').read_text()
            observations = re.findall(r'^%OL_METRIC_[IF] (\S+) (\S+)$', sta_log, re.M)
            fresh_metrics = {}
            for key, value in observations:
                require(key not in fresh_metrics, 'duplicate extracted metric: ' + key)
                fresh_metrics[key] = float(value)
            filtered = load(directory / 'filter_unannotated_metrics.json')
            for name in (*checker.CORNER_ZERO_COUNTS, *checker.CORNER_NONNEGATIVE_SLACKS):
                key = name + '__corner:' + corner
                source = filtered if name == 'timing__unannotated_net_filtered__count' else fresh_metrics
                require(key in source and source[key] == metrics[key],
                        'final metric differs from fresh extracted report: ' + key)
            checks = bind(directory / 'checks.rpt').read_text()
            unpropagated = bind(directory / 'unpropagated.rpt').read_text()
            marker = 'check_setup -verbose -unconstrained_endpoints -multiple_clock -no_clock -no_input_delay -loops -generated_clocks'
            require(marker in checks, 'missing timing coverage report for ' + corner)
            tail = checks.split(marker, 1)[1].strip().strip('=').strip()
            coverage[corner] = dict(check_setup_messages=tail, unpropagated_clocks=unpropagated.strip())
            annotation = re.search(r'Found (\d+) unannotated drivers\.\n(.*?)Found (\d+) partially unannotated drivers\.',
                                   checks, re.S)
            require(annotation is not None, 'missing raw parasitic annotation report')
            leaves = annotation.group(2).split()
            require(len(leaves) == int(annotation.group(1)), 'raw annotation count differs')
            coverage[corner].update(raw_unannotated_drivers=len(leaves),
                                    raw_unannotated_are_clock_load_outputs=all(
                                        re.fullmatch(r'clkload\d+/[XY]', leaf) for leaf in leaves),
                                    partially_unannotated_drivers=int(annotation.group(3)))
            require(not tail and not unpropagated.strip(), 'timing coverage warnings require review: ' + corner)
            for path in directory.glob('*.rpt'):
                bind(path)
        for pattern in ('*-magic-drc/*.rpt', '*-magic-drc/*.log', '*-netgen-lvs/*.log',
                        '*-netgen-lvs/*.json', '*-netgen-lvs/reports/*',
                        '*-openroad-checkantennas*/*.rpt', '*-verilator-lint/*.log'):
            for path in run.glob(pattern):
                bind(path)
        extraction = list(run.glob('*-magic-spiceextraction'))
        drc = list(run.glob('*-magic-drc'))
        lvs = list(run.glob('*-netgen-lvs'))
        require(len(extraction) == len(drc) == len(lvs) == 1, 'missing or ambiguous physical check stage')
        extraction_env = bind(extraction[0] / '_env.tcl').read_text()
        extraction_log = bind(extraction[0] / 'magic-spiceextraction.log').read_text()
        drc_env = bind(drc[0] / '_env.tcl').read_text()
        lvs_script = bind(lvs[0] / 'lvs_script.lvs').read_text()
        require('set ::env(MAGIC_EXT_USE_GDS) 0\n' in extraction_env
                and ('set ::env(CURRENT_DEF) ' + state['def'] + '\n') in extraction_env
                and ('> def read ' + state['def'] + ' -noblockage') in extraction_log
                and state['spice'] in lvs_script and state['pnl'] in lvs_script,
                'actual LVS extraction source differs from documented DEF/LEF scope')
        require('set ::env(MAGIC_DRC_USE_GDS) 1\n' in drc_env
                and ('set ::env(CURRENT_GDS) ' + state['gds'] + '\n') in drc_env,
                'Magic DRC did not select the exported GDS source')
        routing_logs = list(run.glob('*-openroad-detailedrouting/openroad-detailedrouting.log'))
        baseline_routing_logs = list((baseline / 'runs/candidate').glob(
            '*-openroad-detailedrouting/openroad-detailedrouting.log'))
        require(len(routing_logs) == len(baseline_routing_logs) == 1, 'missing detailed routing log')
        warning_pattern = r'^.*\[WARNING DRT-0349\].*$'
        routing_warnings = re.findall(warning_pattern, bind(routing_logs[0]).read_text(), re.M)
        baseline_warnings = re.findall(warning_pattern, bind(baseline_routing_logs[0]).read_text(), re.M)

        precheck_dir = args.precheck.resolve()
        official = load(precheck_dir / 'report.json')
        official_preparation = load(precheck_dir / 'preparation.json')
        require(official.get('schema') == 'pin-routing-official-precheck-result-v1'
                and official.get('status') == 'passed' and official.get('returncode') == 0,
                'official precheck did not pass')
        require(official['preparation_sha256'] == sha(precheck_dir / 'preparation.json')
                and official_preparation['physical_preparation_sha256'] == sha(physical / 'preparation.json'),
                'official precheck preparation differs')
        artifacts(precheck_dir, official, 'artifacts')
        cases_tree = ET.parse(bind(precheck_dir / 'tools/precheck/reports/results.xml'))
        cases = cases_tree.findall('.//testcase')
        require([case.get('name') for case in cases] == CHECKS
                and [case['name'] for case in official['checks']] == CHECKS
                and not any(cases_tree.findall('.//' + label) for label in ('error', 'failure', 'skipped')),
                'official check names, count or failure state differs')
        require(official['input_sha256'] == {exports[k]['path']: exports[k]['sha256'] for k in ('gds', 'lef')},
                'official precheck tested a different GDS or LEF')
        official_log = bind(precheck_dir / 'precheck.log').read_text()
        enclosure_rules = ['Cnt.c', 'Cnt.d', 'V1.c', 'V2.c', 'V3.c', 'TV1.c', 'TV1.d']
        require('PreCheck DRC enabled: false' in official_log and
                all(re.search(r'Executing rule ' + re.escape(rule) + r'\s*$', official_log, re.M)
                    for rule in enclosure_rules), 'full official enclosure-rule execution not observed')
        for original, observation in official['physical_evidence'].items():
            bind(original, observation['sha256'])
            bind(observation['snapshot'], observation['sha256'])

        routed_dir = args.routed.resolve()
        routed = load(routed_dir / 'report.json')
        require(routed.get('schema') == 'pin-routing-routed-replay-v1' and routed.get('status') == 'pass'
                and routed.get('inputs_unchanged') is True and routed.get('compiled_from_snapshots') is True
                and routed.get('rtl_raw_observations_reaudited') is True
                and routed.get('exact_rtl_trace_match') is True and routed.get('sdf_annotated') is False
                and routed.get('directed_cases') == 151 and routed.get('public_port_assertions') == 1758
                and routed.get('netlist_sha256') == exports['nl']['sha256'], 'routed replay differs or failed')
        artifacts(routed_dir, routed, 'evidence_hashes')
        commands = routed.get('commands', [])
        require(commands and all(type(item.get('returncode')) is int and item['returncode'] == 0
                                 for item in commands)
                and {'compile.log', 'simulation.log', 'compatibility-console.log'} <=
                {item.get('log') for item in commands}, 'routed command evidence incomplete or failed')
        check_case_log(bind(routed_dir / 'simulation.log').read_text(), routed)
        compatibility = routed.get('default_route_compatibility', {})
        require(compatibility.get('status') == 'pass' and compatibility.get('directed_cases') == 32
                and compatibility.get('public_port_assertions') == 11610
                and compatibility.get('sdf_annotated') is False
                and compatibility.get('matched_trace_cycles') ==
                {'uart_alone.csv': 16000, 'uart_peer_activity.csv': 16000},
                'default-route compatibility did not pass its declared scope')
        compatible_receipt = read(bind(routed_dir / 'compatibility/report.json', compatibility['report_sha256']))
        check_case_log(bind(routed_dir / 'compatibility/simulation.log').read_text(), compatible_receipt)
        require(compatible_receipt.get('status') == 'pass'
                and compatible_receipt.get('inputs_unchanged') is True
                and compatible_receipt.get('compiled_from_snapshots') is True,
                'compatibility child receipt did not pass unchanged')
        for original, digest in routed['source_hashes'].items():
            bind(original, digest)
            bind(routed['source_snapshots'][original], digest)

        baseline_metrics = load(baseline / 'runs/candidate/final/metrics.json')
        require(not checker.check_reports(baseline_metrics, resolved), 'baseline metrics are not qualified')
        for path, observation in evidence.items():
            require(sha(path) == observation['sha256'], 'evidence changed during audit: ' + path)
        area_key = 'design__instance__area__stdcell'
        area, old_area = metrics[area_key], baseline_metrics[area_key]
        report.update(status='passed', physical_root=str(physical), exports=exports,
                      constraints=dict(clock_period_ns=resolved['CLOCK_PERIOD'], die_area_um=resolved['DIE_AREA'],
                                       sta_corners=resolved['STA_CORNERS']),
                      strict_checks_passed=28, official_checks=CHECKS,
                      routed_cases=routed['directed_cases'], routed_assertions=routed['public_port_assertions'],
                      default_route_compatibility=compatibility,
                      matched_trace_cycles=routed['matched_trace_cycles'], timing_coverage=coverage,
                      warning_review=dict(router_unsupported_enclosure_warnings=routing_warnings,
                                          same_as_qualified_baseline=routing_warnings == baseline_warnings,
                                          independent_enclosure_rules_observed=enclosure_rules,
                                          magic_drc_source='exported GDS from KLayout stream-out',
                                          lvs_source='routed DEF/LEF extraction with library SPICE',
                                          gds_transistor_lvs_performed=False),
                      physical=dict(standard_cell_area_um2=area, baseline_standard_cell_area_um2=old_area,
                                    routed_area_change_percent=100 * (area / old_area - 1),
                                    core_area_um2=metrics['design__core__area'],
                                    core_utilization_percent=100 * area / metrics['design__core__area'],
                                    standard_cell_count=metrics['design__instance__count__stdcell']),
                      corners={corner: {name: dict(candidate=metrics[name + '__corner:' + corner],
                                                   baseline=baseline_metrics[name + '__corner:' + corner])
                                        for name in (*checker.CORNER_ZERO_COUNTS, *checker.CORNER_NONNEGATIVE_SLACKS)}
                               for corner in resolved['STA_CORNERS']},
                      aggregate={name: metrics[name] for name in checker.AGGREGATE_ZERO_COUNTS})
        rc = 0
    except Exception as error:
        report.update(status='failed', error=str(error))
    bind(Path(__file__))
    report['evidence'] = evidence
    (output / 'report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(report['status'].upper(), output / 'report.json')
    if rc:
        print(report['error'], file=sys.stderr)
    return rc


if __name__ == '__main__':
    sys.exit(main())
