# SPDX-License-Identifier: Apache-2.0
"""Compare complete public observations from fresh RTL and routed executions.

Output latch bits are observable only while their corresponding enable is set.
All output enables, resolved inputs, external inputs, host inputs and status
bits remain significant. Timestamps are never shifted or rounded.
"""
import hashlib
import json
from pathlib import Path

from experiments.checksum_recovery import audit

FIELDS = ('pins', 'oe', 'ext', 'inputs', 'status', 'host')
ALGORITHMS = ('sum8', 'crc8_smbus', 'crc8_maxim')
CAPTURE_INPUTS = ('schedule.json', 'stimulus.dat', 'meta.json', 'observed.json',
                  'clock.csv', 'host.csv', 'actions.csv')
PROGRAM_INPUTS = ('program.json', 'target.hex', 'uart.hex')
CORE_SHA = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
RETAINED_CORE = 'experiments/flexibility/rtl/flex_core.v'
CANDIDATE_CORE = 'experiments/hardware_extension/rtl/flex_core.v'
FROZEN_RTL = {
    'src/flex_core.v': '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
    'src/flex_loader.v': '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
    'src/flex_top.v': '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46',
    'src/programmable_output.v': 'c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a',
    'src/project.v': 'd761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c',
}
GATE_SHA = (
    '2e12fec09a69bb6b862360162a0161382507114283537a9ed4e7d47673475243',
    'b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2',
    '5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055',
)
RTL_SHA = (
    '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46',
    '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325', CORE_SHA,
)
FIXTURE_SHA = '6d7d7db0a86f5ab190346e2e237ea1f9c500478aef272cf41a2fa234c372f675'
LIMITS = [
    'Functional RTL and routed logic comparison without SDF or physical measurements.',
    'Exact public timestamps at the existing one-ps settled monitor; no time alignment or tolerance.',
    'Only disabled output-latch bits and consecutive redundant public states are ignored.',
    'Selected external phases and bounded cases do not prove all asynchronous input timings.',
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    def unique(items):
        result = {}
        for key, value in items:
            require(key not in result, 'duplicate JSON field: '+key)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(), object_pairs_hook=unique)


def digest_value(value):
    return hashlib.sha256(json.dumps(value, separators=(',', ':'), sort_keys=True).encode()).hexdigest()


def expected_configurations(quick=False):
    """The bounded routed study, with an explicitly smaller integration pilot."""
    cases = []
    modes = [(0, 1, 'quick')] if quick else [(0, 1, 'full'), (1, 13, 'quick')]
    for engine, phase, suite in modes:
        for algorithm in ALGORITHMS:
            cases.append(dict(name=f'{algorithm}-40000000-e{engine}-p{phase}', algorithm=algorithm,
                clock_hz=40_000_000, engine=engine, phase_ns=phase, length=4,
                suite=suite, watchdog_units=128, mutation=None, expected_success=True))
    if not quick:
        for algorithm in ALGORITHMS:
            cases.append(dict(name=f'{algorithm}-length-9', algorithm=algorithm,
                clock_hz=40_000_000, engine=0, phase_ns=13, length=9,
                suite='boundary', watchdog_units=2048, mutation=None, expected_success=True))
        cases.append(dict(name='crc8_maxim-length-255', algorithm='crc8_maxim',
            clock_hz=40_000_000, engine=0, phase_ns=13, length=255,
            suite='boundary', watchdog_units=2048, mutation=None, expected_success=True))
    for algorithm, mutation, suite in (
        ('sum8', 'no-cs', 'abort-control'), ('sum8', 'no-acc-reset', 'reset-control'),
        ('crc8_smbus', 'zero-crc-feedback', 'crc-control'),
        ('crc8_maxim', 'zero-crc-feedback', 'crc-control')):
        cases.append(dict(name=f'{algorithm}-{mutation}', algorithm=algorithm,
            clock_hz=40_000_000, engine=0, phase_ns=13, length=4, suite=suite,
            watchdog_units=128, mutation=mutation, expected_success=False))
    return cases


def inventory(planned, actual, quick=False):
    expected = expected_configurations(quick)
    require(planned == expected, 'planned configuration inventory differs')
    require(actual == expected, 'completed configuration inventory differs')
    return dict(configurations=len(expected), expected_pass=sum(c['expected_success'] for c in expected),
                expected_rejection=sum(not c['expected_success'] for c in expected))


def normalized_trace(trace, expected_end):
    require(trace.times[0] == 0 and trace.times[-1] == expected_end, 'truncated or shifted capture')
    require(trace.times == sorted(trace.times), 'nonmonotonic public capture')
    result = []
    previous_raw_time, previous_state = None, None
    for row in trace.rows:
        require(type(row['time_ps']) is int and 0 <= row['time_ps'] <= expected_end,
                'invalid public timestamp')
        require(all(type(row[k]) is int and 0 <= row[k] <= 255 for k in FIELDS),
                'invalid or unknown public byte')
        require(row['inputs'] == ((row['pins'] & row['oe']) | (row['ext'] & ~row['oe'] & 255)),
                'resolved input differs from driven and external values')
        state = (row['pins'] & row['oe'], *(row[k] for k in FIELDS[1:]))
        require(row['time_ps'] != previous_raw_time or state == previous_state,
                'conflicting settled states at the same timestamp')
        if not result or state != tuple(result[-1][1:]):
            result.append([row['time_ps'], *state])
        previous_raw_time, previous_state = row['time_ps'], state
    # The complete interval is part of the evidence even if no signal changes at its end.
    if result[-1][0] != expected_end:
        result.append([expected_end, *previous_state])
    return result


def compare_signals(left, right, expected_end):
    rtl, gates = normalized_trace(left, expected_end), normalized_trace(right, expected_end)
    if rtl != gates:
        first = next((i for i, (a, b) in enumerate(zip(rtl, gates)) if a != b), min(len(rtl), len(gates)))
        raise ValueError('public signal difference at normalized event '+str(first)+': '+
                         repr(rtl[first:first+1])+' != '+repr(gates[first:first+1]))
    return dict(events=len(rtl), normalized_sha256=digest_value(rtl),
                rtl_raw_rows=len(left.rows), gates_raw_rows=len(right.rows),
                exact_driven_public_state_and_timestamps=True)


def matching_files(left, right, names):
    result = {}
    for name in names:
        a, b = Path(left)/name, Path(right)/name
        require(a.is_file() and b.is_file(), 'missing paired input: '+name)
        value = audit.sha(a)
        require(value == audit.sha(b), 'paired input differs: '+name)
        result[name] = value
    return result


def check_schedule(schedule, config):
    require(schedule['suite'] == config['suite'] and
            audit.case_inventory_matches(schedule, config['length'], config['algorithm']),
            'case inventory or required behavioral roles differ')
    return len(schedule['cases'])


def check_clock_pair(left, right, hz, end):
    a = audit.clock_coverage(Path(left)/'clock.csv', hz, end)
    b = audit.clock_coverage(Path(right)/'clock.csv', hz, end)
    require(a == b, 'actual clock observations differ')
    return a


def compile_record(folder, kind, hz, inputs):
    """Accept only the declared sources, without file lists, wrappers or flags."""
    folder = Path(folder).resolve()
    record = read(folder/'compile.json')
    command = record['command']
    require(isinstance(command, list) and command and all(type(v) is str for v in command),
            'invalid compiler command')
    require(Path(command[0]).is_absolute(), 'compiler path must be absolute')
    expected = [command[0], '-g2012']+(['-DFUNCTIONAL'] if kind == 'gates' else [])+[
        '-s', 'checksum_recovery_tb', '-Pchecksum_recovery_tb.CLOCK_PERIOD_PS='+str(10**12//hz),
        '-o', str(folder/'test.vvp'), *map(str, inputs)]
    require(command == expected, 'compiler arguments or exact source inventory differ')
    require(record['returncode'] == 0 and record['log_sha256'] == audit.sha(folder/'compile.log'),
            'compilation failed or log identity differs')
    require((folder/'test.vvp').is_file() and (folder/'test.vvp').stat().st_size > 0,
            'compiled simulator image missing')
    return dict(command=command, vvp_sha256=audit.sha(folder/'test.vvp'),
                compile_record_sha256=audit.sha(folder/'compile.json'),
                source_sha256={str(path): audit.sha(path) for path in inputs})


def tool_identity(command, recorded):
    require(isinstance(command, list) and command and type(command[0]) is str and
            Path(command[0]).is_absolute() and command[0] in recorded,
            'actual executable is absent from the frozen tool identities')
    require(audit.sha(command[0]) == recorded[command[0]], 'actual executable hash differs from frozen tool identity')
    return dict(path=command[0], sha256=recorded[command[0]])


def physical_binding(output, planned):
    output = Path(output).resolve()
    source = read(output/'physical-inputs.json')
    tools = read(output/'declaration.json')['tool_sha256']
    require(source['core_sha256'] == CORE_SHA, 'candidate core identity differs')
    def checked(item, expected=None):
        require(set(item) == {'path', 'sha256'} and type(item['path']) is str, 'source role schema differs')
        path = Path(item['path'])
        require(path.is_absolute() and path.resolve().is_relative_to(output), 'source is outside the captured experiment')
        require(path.is_file() and audit.sha(path) == item['sha256'], 'captured physical/source hash differs')
        if expected is not None:
            require(item['sha256'] == expected, 'source identity differs from qualified implementation')
        return path
    require(len(source['models']) == 2 and len(source['rtl_sources']) == 3, 'implementation source count differs')
    gate_inputs = [checked(item, digest) for item, digest in zip([source['netlist'], *source['models']], GATE_SHA)]
    rtl_inputs = [checked(item, digest) for item, digest in zip(source['rtl_sources'], RTL_SHA)]
    fixture = checked(source['fixture'], FIXTURE_SHA)
    physical_record = checked(source['physical_record'])
    physical_audit = checked(source['physical_audit'])
    require(audit.sha(physical_audit) == '35a2d4007123454aa7491b60551ab3e234223ea2628ce958df060895268e3050',
            'qualified physical audit identity differs')
    record, qualified = read(physical_record), read(physical_audit)
    exported = record['final_exports']['nl']
    require(record['candidate_core_sha256'] == qualified['candidate_core_sha256'] == CORE_SHA and
            record['physical_audit_sha256'] == audit.sha(physical_audit) and
            qualified['status'] == 'passed' and qualified['errors'] == [] and
            exported['sha256'] == GATE_SHA[0] and
            qualified['evidence'][exported['path']]['sha256'] == GATE_SHA[0],
            'compiled gate circuit is not the independently audited final export')
    result = dict(physical_inputs_sha256=audit.sha(output/'physical-inputs.json'),
                  physical_record_sha256=audit.sha(physical_record),
                  physical_audit_sha256=audit.sha(physical_audit), compiled={})
    for kind, sources in (('rtl', rtl_inputs), ('gates', gate_inputs)):
        for hz in sorted({config['clock_hz'] for config in planned}):
            folder = output/kind/('compiled-'+str(hz))
            compiled = compile_record(folder, kind, hz, [*sources, fixture])
            compiled['compiler'] = tool_identity(compiled['command'], tools)
            result['compiled'][kind+'-'+str(hz)] = compiled
            for config in (case for case in planned if case['clock_hz'] == hz):
                for capture in ('busy', 'isolated'):
                    launch = read(output/kind/config['name']/capture/'launch.json')
                    tool_identity(launch['command'], tools)
                    require(Path(launch['command'][1]).resolve() == folder/'test.vvp' and
                            launch['vvp_sha256'] == compiled['vvp_sha256'],
                            'capture did not use the bound implementation simulator')
    return result


def hardware_binding(sources, declaration):
    """Independently check current source identity without relabeling old evidence."""
    require(set(FROZEN_RTL) | {CANDIDATE_CORE} <= set(sources), 'hardware source inventory incomplete')
    production = {name: sources[name] for name in FROZEN_RTL}
    for name, digest in FROZEN_RTL.items():
        allowed = {digest, CORE_SHA} if name == 'src/flex_core.v' else {digest}
        require(production[name] in allowed, 'unqualified production RTL: ' + name)
    require(sources[CANDIDATE_CORE] == CORE_SHA, 'compiled candidate core differs')
    expected = dict(frozen_baseline=BASELINE, frozen_rtl_hashes=dict(FROZEN_RTL),
                    production_rtl_hashes=production, compiled_core_sha256=CORE_SHA)
    if 'hardware_binding' not in declaration:
        # Original receipts predate adoption and contain only frozen production.
        require(production == FROZEN_RTL and RETAINED_CORE not in sources,
                'separate hardware identity declaration missing')
        return dict(expected, historical_declaration=True)
    require(sources.get(RETAINED_CORE) == FROZEN_RTL['src/flex_core.v'], 'retained frozen core differs')
    expected['retained_core'] = dict(path=RETAINED_CORE, sha256=FROZEN_RTL['src/flex_core.v'])
    require(declaration['hardware_binding'] == expected, 'separate hardware identities differ')
    return dict(expected, historical_declaration=False)


def source_binding(output):
    output = Path(output).resolve()
    declaration = read(output/'declaration.json')
    for filename, key in (('plan.json', 'plan_sha256'), ('planned.json', 'planned_sha256'),
                          ('physical-inputs.json', 'physical_inputs_sha256'),
                          ('source-manifest.json', 'source_manifest_sha256')):
        require(audit.sha(output/filename) == declaration[key], 'frozen input declaration differs: '+filename)
    sources = read(output/'source-manifest.json')
    hardware = hardware_binding(sources, declaration)
    required = {'experiments/checksum_recovery/'+name for name in ('audit.py', 'plan.json', 'program.py', 'testbench.v', 'run.py', 'schedule.py')}
    required |= {'experiments/checksum_recovery_routed/'+name for name in ('run.py', 'compare.py', 'plan.json')}
    require(required <= set(sources), 'source manifest omits required observer or execution input')
    for name, digest in sources.items():
        path = output/'source'/name
        require(not Path(name).is_absolute() and path.resolve().is_relative_to(output/'source'),
                'captured source path escapes manifest root')
        require(audit.sha(path) == digest, 'captured source hash differs: '+name)
    require(audit.sha(output/'plan.json') == sources['experiments/checksum_recovery_routed/plan.json'],
            'prospective plan differs from captured source')
    for path, digest in declaration['tool_sha256'].items():
        require(audit.sha(path) == digest, 'recorded simulator/tool executable changed')
    return dict(files=len(sources), source_manifest_sha256=declaration['source_manifest_sha256'],
                plan_sha256=declaration['plan_sha256'], hardware_binding=hardware)


def expectation(result, config):
    failures = set(result.get('failure_counts', {}))
    if config['expected_success']:
        require(result.get('passed') is True and not failures, 'correct firmware failed behavioral audit')
        return 'passed'
    wanted = {'deselection_release_bound'} if config['mutation'] == 'no-cs' else {'reply_bit', 'reply_byte'}
    allowed = {'deselection_release_bound', 'deselected_reenabled', 'reply_bit', 'reply_byte',
               'reply_setup_hold', 'public_execution_status', 'idle_miso_driven', 'final_execution_status'}
    require(result.get('passed') is False and bool(failures & wanted) and failures <= allowed,
            'incorrect firmware did not fail for the intended behavior')
    return 'intended behavioral rejection'


def compare_pair(rtl, gates, config):
    """Compare one matching busy or isolated capture, recomputing its observations."""
    rtl, gates = Path(rtl), Path(gates)
    result = dict(passed=False, configuration=config['name'], capture=rtl.name, limits=LIMITS)
    try:
        require(rtl.name == gates.name and rtl.name in ('busy', 'isolated'), 'capture roles differ')
        alone = rtl.name == 'isolated'
        result['program_inputs'] = matching_files(rtl.parent, gates.parent, PROGRAM_INPUTS)
        result['capture_inputs'] = matching_files(rtl, gates, CAPTURE_INPUTS)
        meta, schedule, left = audit._inputs(rtl)
        other_meta, other_schedule, right = audit._inputs(gates)
        require(meta == other_meta and schedule == other_schedule, 'paired capture metadata differs')
        require(meta['alone'] is alone and meta['spi_engine'] == config['engine'], 'capture role or engine differs')
        require(all(meta[k] == config[k] for k in ('clock_hz', 'algorithm', 'length', 'phase_ns', 'watchdog_units', 'suite')),
                'capture metadata differs from planned configuration')
        require(meta['plan_sha256'] == audit.sha(audit.PLAN), 'original behavioral plan identity differs')
        result['cases'] = check_schedule(schedule, config)
        end = meta['stimulus_epoch_ps']+schedule['duration_ns']*1000+2
        require(meta['trace_end_ps'] == end, 'capture duration metadata differs')
        result['clock'] = check_clock_pair(rtl, gates, config['clock_hz'], end)
        for folder, item in ((rtl, meta), (gates, other_meta)):
            require(read(folder/'launch.json')['configuration'] == config, 'launch configuration differs from inventory')
            audit.image_observation(folder, item)
        result['signals'] = compare_signals(left, right, end)
        result['raw_trace_sha256'] = dict(rtl=audit.sha(rtl/'trace.csv'), gates=audit.sha(gates/'trace.csv'))
        if not alone:
            observed = [audit.audit_run(folder) for folder in (rtl, gates)]
            for folder, value in zip((rtl, gates), observed):
                require(read(folder/'audit.json') == value, 'stored behavioral audit differs from fresh observation')
            result['behavior'] = [expectation(value, config) for value in observed]
            # Row-count dependent bookkeeping may differ after harmless redundant events.
            for key in ('passed', 'failure_counts', 'case_count', 'replies', 'releases', 'worst_release_observed_ps'):
                require(observed[0][key] == observed[1][key], 'behavioral observations differ: '+key)
            result['behavior_audits'] = observed
        result['passed'] = True
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        result['error'] = str(error)
    return result


def compare_matrix(output, planned, quick=False):
    output = Path(output)
    result = dict(passed=False, limits=LIMITS, pairs=[], uart=[])
    try:
        require(read(output/'planned.json') == planned, 'saved plan differs from supplied plan')
        result['inventory'] = inventory(planned, planned, quick)
        result['planned_sha256'] = audit.sha(output/'planned.json')
        result['source_binding'] = source_binding(output)
        result['physical_binding'] = physical_binding(output, planned)
        for kind in ('rtl', 'gates'):
            reports = read(output/kind/'report.json')
            inventory(planned, [row['configuration'] for row in reports['runs']], quick)
            require(reports['status'] == 'passed', 'implementation execution did not complete: '+kind)
            for row in reports['runs']:
                name = row['configuration']['name']
                require(row['program_sha256'] == audit.sha(output/kind/name/'program.json'),
                        'reported instruction image identity differs: '+kind+'/'+name)
                require([(item['alone'], item['folder']) for item in row['captures']] ==
                        [(False, name+'/busy'), (True, name+'/isolated')],
                        'reported capture inventory differs: '+kind+'/'+name)
            names = {path.name for path in (output/kind).iterdir() if path.is_dir() and
                     (path/'program.json').exists()}
            require(names == {config['name'] for config in planned}, 'actual configuration directories differ: '+kind)
            for config in planned:
                captures = {path.name for path in (output/kind/config['name']).iterdir() if path.is_dir()}
                require(captures == {'busy', 'isolated'}, 'capture directory inventory differs: '+kind+'/'+config['name'])
        for config in planned:
            for capture in ('busy', 'isolated'):
                pair = compare_pair(output/'rtl'/config['name']/capture,
                                    output/'gates'/config['name']/capture, config)
                result['pairs'].append(pair)
                require(pair['passed'], config['name']+'/'+capture+': '+pair.get('error', 'pair comparison failed'))
            for kind in ('rtl', 'gates'):
                folder = output/kind/config['name']
                uart = audit.compare_uart([folder/'busy', folder/'isolated'])
                result['uart'].append(dict(implementation=kind, configuration=config['name'], result=uart))
                require(uart['passed'], 'busy/isolated UART differs: '+kind+'/'+config['name'])
        require(len(result['pairs']) == len(result['uart']) == 2*len(planned), 'incomplete comparison inventory')
        result['passed'] = True
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        result['error'] = str(error)
    return result
