#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit one completed 40 MHz candidate flow without changing its evidence.

Use a fresh output directory. The audit checks all three PVT corners even though
the flow's default timing acceptance selects only the typical corner. Passing
does not replace the frozen release or qualify a board, package or silicon.
"""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.pin_routing.qualify import check_completion, postflight_inputs
from tools import check_physical_reports as checker

IMAGE = 'sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a'
BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
CORE = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
TOP = 'tt_um_stephen_ebert_flex'
REFERENCE = ROOT / 'results/pin_routing_release_evidence/physical'
CORNERS = ['nom_fast_1p32V_m40C', 'nom_slow_1p08V_125C', 'nom_typ_1p20V_25C']
INPUTS = ['ena', 'rst_n'] + [f'{bus}[{n}]' for bus in ('ui_in', 'uio_in') for n in range(8)]
OUTPUTS = [f'{bus}[{n}]' for bus in ('uio_oe', 'uio_out', 'uo_out') for n in range(8)]
SETUP_MARKER = ('check_setup -verbose -unconstrained_endpoints -multiple_clock '
                '-no_clock -no_input_delay -loops -generated_clocks')
OPTIMIZATION_SETTINGS = {
    'default': {},
    'setup-margin-1ns': {'PL_RESIZER_SETUP_SLACK_MARGIN': 1.0,
                         'GRT_RESIZER_SETUP_SLACK_MARGIN': 1.0},
    'setup-margin-2ns': {'PL_RESIZER_SETUP_SLACK_MARGIN': 2.0,
                         'GRT_RESIZER_SETUP_SLACK_MARGIN': 2.0},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def normalized(value):
    """Ignore only the Nix installation prefix; scripts remain hash-bound."""
    if isinstance(value, dict):
        return {key: normalized(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalized(item) for item in value]
    if isinstance(value, str):
        return re.sub(r'/nix/store/[^/]+/lib/python[^/]+/site-packages/librelane/scripts',
                      '/pinned-librelane/scripts', value)
    return value


def optimization_profile(prepared, declaration):
    """Accept only a named, captured optimizer change; old runs remain valid."""
    name = prepared.get('optimization_profile', 'default')
    require(type(name) is str and name in OPTIMIZATION_SETTINGS,
            'unknown optimization profile')
    if 'optimization_profile' in prepared:
        require(declaration == {'profile': name}, 'optimization declaration differs from preparation')
    else:
        require(declaration is None, 'undeclared optimization profile file')
    return name, dict(OPTIMIZATION_SETTINGS[name])


def check_setup_margin(profile, measured):
    """The optimizer experiment must earn extra margin under unchanged SDC."""
    require(profile in OPTIMIZATION_SETTINGS, 'unknown optimization profile')
    target = 0.0 if profile == 'default' else 0.5
    values = {corner: measured.get('timing__setup__ws__corner:' + corner) for corner in CORNERS}
    require(all(type(value) in (int, float) and math.isfinite(value) for value in values.values()),
            'missing or invalid setup margin metric')
    minimum = min(values.values())
    require(minimum >= target,
            f'{profile} minimum setup slack {minimum:.9f} ns is below {target:.3f} ns target')
    return dict(profile=profile, required_minimum_ns=target, minimum_setup_ns=minimum,
                setup_by_corner_ns=values, status='passed',
                scope='Additional acceptance target, not a changed clock or I/O constraint.')


def check_sdc(text):
    """Require the effective, exported SDC, including every timed public port.

    This intentionally accepts only the commands emitted by the qualified
    template. Unknown commands, duplicate constraints and timing exceptions
    require review instead of quietly changing the accepted timing domain.
    """
    lines = [line.strip() for line in text.splitlines()
             if line.strip() and not line.lstrip().startswith('#')]
    expected = [f'current_design {TOP}',
                'create_clock -name clk -period 25.0000 [get_ports {clk}]',
                'set_clock_transition 0.1500 [get_clocks {clk}]',
                'set_clock_uncertainty 0.2500 clk',
                'set_propagated_clock [get_clocks {clk}]',
                'set_timing_derate -early 0.9500',
                'set_timing_derate -late 1.0500',
                'set_max_fanout 10.0000 [current_design]']
    for direction, ports in [('input', INPUTS), ('output', OUTPUTS)]:
        expected += [f'set_{direction}_delay 10.0000 -clock [get_clocks {{clk}}] '
                     f'-add_delay [get_ports {{{port}}}]' for port in ports]
    expected += [f'set_load -pin_load 0.0060 [get_ports {{{port}}}]' for port in OUTPUTS]
    expected += ['set_driving_cell -lib_cell sg13cmos5l_buf_4 -pin {X} '
                 '-input_transition_rise 0.0000 -input_transition_fall 0.0000 '
                 f'[get_ports {{{port}}}]' for port in ['clk'] + INPUTS]
    require(len(lines) == len(set(lines)), 'duplicate effective SDC commands')
    missing, extra = sorted(set(expected) - set(lines)), sorted(set(lines) - set(expected))
    require(not missing and not extra,
            'effective SDC differs: ' + json.dumps({'missing': missing, 'extra': extra}))
    return dict(clock_ns=25, input_delay_ns=10, output_delay_ns=10,
                uncertainty_ns=0.25, clock_transition_ns=0.15, load_pf=0.006,
                early_derate=0.95, late_derate=1.05, timed_inputs=INPUTS,
                timed_outputs=OUTPUTS, timing_exceptions=[])


def fresh_metrics(text):
    result = {}
    for key, raw in re.findall(r'^%OL_METRIC_[IF] (\S+) (\S+)$', text, re.M):
        require(key not in result, 'duplicate raw timing metric: ' + key)
        value = float(raw)
        # Some unused report metrics may be infinite. Required values are
        # checked separately, rather than rejecting unrelated optional data.
        result[key] = value
    return result


def annotation_coverage(checks, netlist):
    require(checks.count(SETUP_MARKER) == 1, 'missing or duplicate check_setup report')
    tail = checks.split(SETUP_MARKER, 1)[1].strip().strip('=').strip()
    require(not tail, 'timing coverage warnings: ' + tail)
    matches = re.findall(r'Found (\d+) unannotated drivers\.\n(.*?)'
                         r'Found (\d+) partially unannotated drivers\.', checks, re.S)
    require(len(matches) == 1, 'missing or ambiguous raw parasitic coverage report')
    count, names, partial = matches[0]
    leaves = names.split()
    require(len(leaves) == int(count) and len(leaves) == len(set(leaves)),
            'raw parasitic coverage count differs')
    require(int(partial) == 0, 'partially unannotated drivers remain')
    # Name matching is insufficient: demonstrate that each ignored output is
    # actually absent or unconnected in this run's exported netlist.
    declarations = {}
    for cell, instance, body in re.findall(
            r'\b(sg13cmos5l_(?:buf|inv)_\d+)\s+(clkload\d+)\s*\((.*?)\);', netlist, re.S):
        require(instance not in declarations, 'duplicate clock-load instance: ' + instance)
        declarations[instance] = (cell, body)
    for leaf in leaves:
        require(re.fullmatch(r'clkload\d+/[XY]', leaf), 'unreviewed unannotated driver: ' + leaf)
        instance, port = leaf.split('/')
        require(instance in declarations, 'clock-load instance missing: ' + instance)
        cell, body = declarations[instance]
        require(port == ('Y' if '_inv_' in cell else 'X'), 'unexpected clock-load output: ' + leaf)
        port_pattern = r'\.([A-Za-z_][A-Za-z0-9_]*)\s*\(([^()]*)\)'
        ports = re.findall(port_pattern, body)
        require(not re.sub(port_pattern, '', body).strip(' \t\r\n,'),
                'unparsed clock-load port syntax: ' + leaf)
        require(len(ports) == len({name for name, _ in ports}), 'duplicate clock-load port: ' + leaf)
        require(set(dict(ports)) <= {'A', port}, 'unexpected clock-load port: ' + leaf)
        require(dict(ports).get('A', '').strip(), 'clock-load input is not connected: ' + leaf)
        require(not dict(ports).get(port, '').strip(), 'unannotated output is connected: ' + leaf)
    return dict(check_setup_messages='', raw_unannotated_drivers=len(leaves),
                partially_unannotated_drivers=0,
                unannotated_outputs_confirmed_disconnected=len(leaves),
                unannotated_driver_names=leaves)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--physical-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='new audit directory')
    args = parser.parse_args()
    physical, output = args.physical_root.resolve(), args.output.resolve()
    require(not output.exists(), 'choose a new audit directory; prior results are retained')
    require(output != physical and not physical.is_relative_to(output), 'audit output overlaps physical root')
    require(not output.is_relative_to(physical / 'runs'), 'keep audit files outside the archived flow outputs')
    output.mkdir(parents=True)
    report = dict(schema='buscraft-hardware-physical-audit-v1', status='failed',
                  audited_at_utc=datetime.now(timezone.utc).isoformat(), baseline_commit=BASELINE,
                  candidate_core_sha256=CORE, clock_mhz=40, sections={}, errors=[], evidence={},
                  baseline_replaced=False, limits=[
                      'Local pinned LibreLane flow with nominal extracted RC and three cell PVT corners.',
                      'Generic block I/O constraints; no board, package or analog pad qualification.',
                      'LVS uses routed DEF/LEF extraction and library SPICE, not direct GDS transistor extraction.',
                      'Flow KLayout DRC/XOR and EQY are disabled. Official precheck and candidate routed replay are separate checks.',
                      'No SDF-annotated functional test or board/silicon measurements are established by this audit.',
                      'Passing does not promote the candidate or change the frozen hardware baseline.'])

    def bind(path, expected=None):
        path = Path(path).resolve()
        require(path.is_file(), 'missing evidence: ' + str(path))
        digest = sha(path)
        require(expected is None or digest == expected, 'evidence hash differs: ' + str(path))
        old = report['evidence'].get(str(path))
        require(old is None or old['sha256'] == digest, 'evidence changed during audit: ' + str(path))
        report['evidence'][str(path)] = dict(sha256=digest, bytes=path.stat().st_size)
        return path

    def load(path):
        return json.loads(bind(path).read_text())

    def single(pattern):
        paths = list(run.glob(pattern))
        require(len(paths) == 1, 'missing or ambiguous stage: ' + pattern)
        return paths[0]

    def execution_path(value):
        path = Path(value)
        require(path.is_relative_to('/output') and '..' not in path.parts, 'invalid state path: ' + value)
        host = physical / path.relative_to('/output')
        require(host.resolve().is_relative_to(physical), 'state path escapes output: ' + value)
        return host

    def section(name, function):
        try:
            details = function()
            report['sections'][name] = dict(status='passed', details=details)
        except Exception as error:
            report['sections'][name] = dict(status='failed', error=str(error))
            report['errors'].append(name + ': ' + str(error))

    run = physical / 'runs/candidate'
    data = {}

    def inputs():
        prepared, preflight = load(physical / 'preparation.json'), load(physical / 'preflight.json')
        resolved, previous = load(run / 'resolved.json'), load(REFERENCE / 'preflight-resolved.json')
        data.update(prepared=prepared, preflight=preflight, resolved=resolved)
        declaration = physical / 'input/optimization.json'
        profile, optimizer_settings = optimization_profile(
            prepared, load(declaration) if declaration.exists() else None)
        data['optimization_profile'] = profile
        report['optimization_profile'] = profile
        report['optimizer_setting_changes'] = optimizer_settings
        report['minimum_setup_target_ns'] = 0.0 if profile == 'default' else 0.5
        require(prepared['schema'] == 'buscraft-hardware-physical-preparation-v1'
                and prepared['status'] == 'prepared_and_preflight_passed'
                and prepared['fresh_synthesis'] is True and prepared['initial_state_imported'] is False
                and prepared['physical_run_started'] is True and prepared['image'] == IMAGE
                and prepared['baseline_commit'] == BASELINE, 'wrong source, runtime or flow preparation')
        require(prepared['tt_revision'] == 'f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e'
                and prepared['pdk_revision'] == '2bbec755dc67ca3db0261c3d6163e15735d66710', 'asset revision changed')
        image = load(physical / 'image-inspect.json')
        require(image['Id'] == IMAGE and image['Architecture'] == 'arm64', 'physical image differs')
        require(preflight['status'] == 'passed' and not preflight['errors'], 'preflight failed')
        require(resolved == load(physical / 'preflight-resolved.json'), 'executed settings differ from preflight')
        expected = normalized(previous)
        expected.update(CLOCK_PERIOD=25, IO_DELAY_CONSTRAINT=40)
        expected.update(optimizer_settings)
        require(normalized(resolved) == expected,
                'settings changed beyond clock, preserved absolute I/O delays and declared optimizer profile')
        prior_settings = normalized(previous)
        expected_changes = {key: {'before': prior_settings.get(key), 'after': expected.get(key)}
                            for key in set(prior_settings) | set(expected)
                            if prior_settings.get(key) != expected.get(key)}
        require(preflight['resolved_config_changes'] == expected_changes,
                'preflight setting changes differ from declared optimization profile')
        require(resolved['STA_CORNERS'] == CORNERS and resolved['DIE_AREA'] == [0, 0, 1289.28, 710.64]
                and resolved['DESIGN_NAME'] == TOP, 'corner set, geometry or top differs')
        config = load(physical / 'input/config.json')
        old_config = load(REFERENCE / 'input/config.json')
        old_config.update(CLOCK_PERIOD=25, IO_DELAY_CONSTRAINT=40)
        old_config.update(optimizer_settings)
        require(config == old_config, 'input configuration has unreviewed changes')
        bind(physical / 'input/config.json', prepared['config_sha256'])
        prior = load(REFERENCE / 'preflight.json')
        expected_files = {normalized(name): value for name, value in prior['resolved_file_sha256'].items()}
        expected_files['/input/flex_core.v'] = CORE
        actual_files = {normalized(name): value for name, value in preflight['resolved_file_sha256'].items()}
        require(actual_files == expected_files, 'physical inputs changed beyond candidate core')
        require(preflight['steps'] == prior['steps'] and len(preflight['steps']) == 80, 'flow step sequence differs')
        require(preflight['openroad'] == 'dcf36133a369abc8f3c5e5738cd4d82e4903c0e0'
                and preflight['librelane'].startswith('LibreLane v3.1.0.dev3'), 'tool version changed')
        for item in prepared['input_files']:
            bind(item['original'], item['sha256'])
            bind(item['snapshot'], item['sha256'])
        for name in ('flex_core.v', 'flex_loader.v', 'flex_top.v', 'programmable_output.v', 'project.v'):
            frozen = hashlib.sha256(subprocess.check_output(['git', 'show', BASELINE + ':src/' + name], cwd=ROOT)).hexdigest()
            bind(ROOT / 'src' / name, frozen)
            if name in ('flex_loader.v', 'flex_top.v'):
                bind(physical / 'input' / name, frozen)
        bind(physical / 'input/flex_core.v', CORE)
        expected_sources = ['experiments/hardware_extension/rtl/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v']
        require(set(prepared['candidate_rtl_sha256']) == set(expected_sources), 'candidate source set differs')
        for name, digest in prepared['candidate_rtl_sha256'].items():
            bind(ROOT / name, digest)
            bind(physical / 'input' / Path(name).name, digest)
        completed, process = load(physical / 'completion.json'), load(physical / 'process.json')
        check_completion(prepared, process, completed)
        bind(physical / 'flow.log', completed['flow_log_sha256'])
        bind(physical / 'process.json', completed['process_sha256'])
        command = prepared['flow_command']
        suffix = command[command.index(IMAGE) + 1:]
        require(suffix == ['-m', 'librelane', '--manual-pdk', '--pdk-root', '/assets/pdk',
                           '--pdk', 'ihp-sg13cmos5l', '--design-dir', '/output', '--run-tag',
                           'candidate', '--jobs', '4', '--condensed', '/input/config.json'],
                'flow does not start fresh from the exact configured source')
        require(command[command.index('--network') + 1] == 'none'
                and command[command.index('--pull') + 1] == 'never', 'run allowed network or image replacement')
        synth = single('*-yosys-synthesis')
        initial = load(synth / 'state_in.json')
        require(not any(initial.get(key) for key in ('nl', 'pnl', 'gds', 'def', 'odb', 'spef')),
                'synthesis imported a previous implementation')
        synth_config = load(synth / 'config.json')
        require(synth_config['VERILOG_FILES'] == ['/input/' + Path(name).name for name in expected_sources],
                'synthesis used different source files')
        bind(synth / 'yosys-synthesis.log')
        bind(synth / (TOP + '.nl.v'))
        post = postflight_inputs(prepared, preflight, output / 'postflight-inputs.json')
        require(post['status'] == 'passed', 'resolved inputs changed after execution: ' + str(post['errors']))
        return dict(source_commit=prepared['source_commit'], candidate_core_sha256=CORE, image=IMAGE,
                    fresh_synthesis=True, steps=80, configured_period_ns=25, absolute_io_delay_ns=10,
                    optimization_profile=profile, optimizer_setting_changes=optimizer_settings)

    def metrics():
        measured, resolved = load(run / 'final/metrics.json'), load(run / 'resolved.json')
        data['metrics'] = measured
        require(resolved['STA_CORNERS'] == CORNERS, 'wrong timing corner set')
        errors = checker.check_reports(measured, resolved)
        count = len(CORNERS) * (len(checker.CORNER_ZERO_COUNTS) + len(checker.CORNER_NONNEGATIVE_SLACKS)) + len(checker.AGGREGATE_ZERO_COUNTS)
        require(count == 28, 'physical acceptance check count changed')
        report['physical_metric_checks'] = count
        report['physical_metric_errors'] = errors
        require(not errors, '; '.join(errors))
        require('optimization_profile' in data, 'optimization profile was not validated')
        report['setup_margin_check'] = check_setup_margin(data['optimization_profile'], measured)
        return dict(checks=count, corners={corner: {
            name: measured[name + '__corner:' + corner] for name in
            (*checker.CORNER_ZERO_COUNTS, *checker.CORNER_NONNEGATIVE_SLACKS)} for corner in CORNERS},
            aggregate={name: measured[name] for name in checker.AGGREGATE_ZERO_COUNTS})

    def exports():
        state = load(single('*-misc-reportmanufacturability/state_out.json'))
        require(state['metrics'] == load(run / 'final/metrics.json'), 'final state metrics differ')
        data['state'] = state
        result = {}
        for kind, extension in [('nl', 'nl.v'), ('gds', 'gds'), ('lef', 'lef'), ('sdc', 'sdc'),
                                ('def', 'def'), ('pnl', 'pnl.v'), ('spice', 'spice')]:
            final = bind(run / 'final' / kind / (TOP + '.' + extension))
            bind(execution_path(state[kind]), sha(final))
            result[kind] = dict(path=str(final), sha256=sha(final))
        require(set(state['spef']) == {'nom_*'}, 'extracted RC corner set differs')
        spef = bind(run / 'final/spef/nom' / (TOP + '.nom.spef'))
        bind(execution_path(state['spef']['nom_*']), sha(spef))
        result['spef'] = dict(path=str(spef), sha256=sha(spef))
        def_text = Path(result['def']['path']).read_text()
        units = re.findall(r'^UNITS DISTANCE MICRONS (\d+)\s*;', def_text, re.M)
        area = re.findall(r'^DIEAREA\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*'
                          r'\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*;', def_text, re.M)
        require(len(units) == len(area) == 1 and int(units[0]) > 0, 'missing or ambiguous DEF boundary')
        geometry = [Decimal(value) / Decimal(units[0]) for value in area[0]]
        require(geometry == [Decimal('0'), Decimal('0'), Decimal('1289.28'), Decimal('710.64')],
                'exported DEF does not have the 6x4 boundary')
        lef_text = Path(result['lef']['path']).read_text()
        sizes = re.findall(r'^\s*SIZE ([0-9.]+) BY ([0-9.]+)\s*;', lef_text, re.M)
        require(re.findall(r'^MACRO (\S+)\s*$', lef_text, re.M) == [TOP]
                and len(sizes) == 1 and [Decimal(value) for value in sizes[0]] == geometry[2:],
                'exported LEF top or boundary differs')
        result['geometry'] = dict(width_um=1289.28, height_um=710.64, tile_size='6x4',
                                  checked_in=['configuration', 'DEF', 'LEF'])
        data['exports'] = result
        return result

    def timing():
        measured = load(run / 'final/metrics.json')
        timing_dir = single('*-openroad-stapostpnr')
        final_state = load(single('*-misc-reportmanufacturability/state_out.json'))
        timing_state = load(timing_dir / 'state_in.json')
        for kind in ('nl', 'def', 'sdc', 'spef', 'odb'):
            require(timing_state.get(kind) == final_state.get(kind) and timing_state.get(kind),
                    'final STA input differs from exported implementation: ' + kind)
            if kind != 'spef':
                bind(execution_path(timing_state[kind]))
        sta_config = load(timing_dir / 'config.json')
        resolved = load(run / 'resolved.json')
        for key in ('CLOCK_PERIOD', 'CLOCK_TRANSITION_CONSTRAINT', 'IO_DELAY_CONSTRAINT',
                    'CLOCK_UNCERTAINTY_CONSTRAINT', 'OUTPUT_CAP_LOAD', 'TIME_DERATING_CONSTRAINT',
                    'STA_CORNERS', 'FALLBACK_SDC', 'PNR_SDC_FILE', 'SIGNOFF_SDC_FILE'):
            require(normalized(sta_config[key]) == normalized(resolved[key]),
                    'final STA uses a different constraint: ' + key)
        netlist = bind(run / 'final/nl' / (TOP + '.nl.v')).read_text()
        effective = check_sdc(bind(run / 'final/sdc' / (TOP + '.sdc')).read_text())
        coverage, issues = {}, []
        for corner in CORNERS:
            try:
                directory = timing_dir / corner
                raw = bind(directory / 'sta.log').read_text()
                fresh = fresh_metrics(raw)
                filtered = load(directory / 'filter_unannotated_metrics.json')
                for name in (*checker.CORNER_ZERO_COUNTS, *checker.CORNER_NONNEGATIVE_SLACKS):
                    key = name + '__corner:' + corner
                    source = filtered if name == 'timing__unannotated_net_filtered__count' else fresh
                    require(key in source and math.isfinite(source[key]) and source[key] == measured[key],
                            'final metric differs from fresh extracted report: ' + key)
                checks = bind(directory / 'checks.rpt').read_text()
                result = annotation_coverage(checks, netlist)
                require(not bind(directory / 'unpropagated.rpt').read_text().strip(),
                        'unpropagated clock remains: ' + corner)
                labels, propagated = [], False
                for path in directory.glob('*.rpt'):
                    text = bind(path).read_text()
                    labels += re.findall(r'^.*Path Group:.*unconstrained.*$', text, re.M | re.I)
                    propagated |= 'clock network delay (propagated)' in text
                require(not labels, 'unconstrained timing path labels remain: ' + corner)
                require(propagated, 'no propagated clock network in final timing paths: ' + corner)
                warnings = re.findall(r'^.*\[(?:WARNING|ERROR) [^\]]+\].*$', raw, re.M)
                require(not warnings, 'raw final STA warnings/errors: ' + '\n'.join(warnings))
                result.update(unpropagated_clocks=[], unconstrained_path_labels=[],
                              fresh_raw_metrics_match_final=True, propagated_clock_in_paths=True)
                coverage[corner] = result
            except Exception as error:
                coverage[corner] = dict(status='failed', error=str(error))
                issues.append(corner + ': ' + str(error))
        baseline = load(ROOT / 'results/hosted_flex_v3/timing-review.json')
        report['timing_coverage'] = coverage
        report['timing_coverage_comparison'] = {corner: dict(
            baseline_raw_unannotated=baseline['corners'][corner]['raw_unannotated_drivers'],
            baseline_disconnected=baseline['corners'][corner]['unannotated_outputs_confirmed_disconnected'],
            candidate_raw_unannotated=coverage[corner].get('raw_unannotated_drivers'),
            candidate_disconnected=coverage[corner].get('unannotated_outputs_confirmed_disconnected')) for corner in CORNERS}
        require(not issues, '; '.join(issues))
        return dict(constraints=effective, corners=coverage)

    def physical_scope():
        state = load(single('*-misc-reportmanufacturability/state_out.json'))
        extraction, drc, lvs = [single(pattern) for pattern in
                                ('*-magic-spiceextraction', '*-magic-drc', '*-netgen-lvs')]
        extraction_env = bind(extraction / '_env.tcl').read_text()
        extraction_log = bind(extraction / 'magic-spiceextraction.log').read_text()
        drc_env = bind(drc / '_env.tcl').read_text()
        lvs_script = bind(lvs / 'lvs_script.lvs').read_text()
        require('set ::env(MAGIC_EXT_USE_GDS) 0\n' in extraction_env
                and 'set ::env(CURRENT_DEF) ' + state['def'] + '\n' in extraction_env
                and '> def read ' + state['def'] + ' -noblockage' in extraction_log
                and state['spice'] in lvs_script and state['pnl'] in lvs_script,
                'LVS extraction is not bound to final DEF/LEF and powered netlist')
        require('set ::env(MAGIC_DRC_USE_GDS) 1\n' in drc_env
                and 'set ::env(CURRENT_GDS) ' + state['gds'] + '\n' in drc_env,
                'Magic DRC source differs from final GDS')
        warnings = []
        for pattern in ('*-magic-drc/*.rpt', '*-magic-drc/*.log', '*-netgen-lvs/*.log',
                        '*-netgen-lvs/*.json', '*-netgen-lvs/reports/*',
                        '*-openroad-checkantennas*/*.rpt', '*-verilator-lint/*.log'):
            for path in run.glob(pattern):
                if path.is_file(): bind(path)
        routing_log = bind(single('*-openroad-detailedrouting/openroad-detailedrouting.log')).read_text()
        warnings += re.findall(r'^.*\[(?:WARNING|ERROR) [^\]]+\].*$', routing_log, re.M)
        return dict(drc_input='exported GDS', lvs_input='routed DEF/LEF with library SPICE',
                    direct_gds_lvs=False, routing_warnings=warnings)

    def warnings():
        observations, errors = [], []
        for path in sorted(set(run.glob('*-*/*.log')) | set(run.glob('*-*/*/*.log'))):
            codes = {}
            with bind(path).open() as stream:
                for line in stream:
                    match = re.search(r'\[(WARNING|ERROR) ([^\]]+)\]', line)
                    if not match:
                        continue
                    key = match.group(1) + ' ' + match.group(2)
                    entry = codes.setdefault(key, dict(count=0, examples=[]))
                    entry['count'] += 1
                    if len(entry['examples']) < 3:
                        entry['examples'].append(line.rstrip())
                    if match.group(1) == 'ERROR':
                        errors.append(str(path.relative_to(run)) + ': ' + line.rstrip())
            if codes:
                observations.append(dict(path=str(path.relative_to(run)), messages=codes))
        report['stage_warnings'] = observations
        require(not errors, 'tool errors retained in stage logs: ' + '; '.join(errors[:10]))
        return dict(logs_with_warnings=len(observations), observations=observations,
                    interpretation='Intermediate route estimates can lack routes after optimization edits. '
                    'Their messages remain recorded. Acceptance separately requires clean final extracted '
                    'STA coverage and all 28 final physical metric checks; this does not erase warnings.')

    for name, function in [('source_and_runtime', inputs), ('physical_metrics', metrics),
                           ('export_identity', exports), ('timing_coverage', timing),
                           ('physical_check_scope', physical_scope), ('stage_warning_inventory', warnings)]:
        section(name, function)
    for source in (Path(__file__), ROOT / 'experiments/pin_routing/qualify.py',
                   ROOT / 'tools/check_physical_reports.py'):
        bind(source)
    for name, record in list(report['evidence'].items()):
        if not Path(name).is_file() or sha(name) != record['sha256']:
            report['errors'].append('bound evidence changed during audit: ' + name)
    report['status'] = 'passed' if not report['errors'] else 'failed'
    report['audit_source_sha256'] = sha(__file__)
    destination = output / 'audit.json'
    destination.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(json.dumps(dict(status=report['status'], output=str(destination), errors=report['errors'])))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    sys.exit(main())
