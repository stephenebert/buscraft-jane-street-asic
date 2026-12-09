# SPDX-License-Identifier: Apache-2.0
"""Read-only re-audit of a retained clock-adoption Linux packet.

No simulation, compilation, dependency download or packet rewrite is performed.
The checker can be newer than the execution freeze; its identity is explicit.
"""
import argparse
import copy
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import xml.etree.ElementTree as ET

from experiments.application_gpio_paths.audit import check_metadata
from experiments.application_gpio_paths.guest_sources import guest, physical_outputs
from experiments.clock40_adoption.observer import observer
from experiments.clock40_adoption.plan import make_plan
from experiments.race_window.audit_console_v2 import normalize_console
from experiments.short_pulse_linux import audit as wire

ROOT = Path(__file__).resolve().parents[2]
CORE = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
DEPENDENCY = '8e8108ed82b836dbc3b2bf5184daa6574e3d8aacfaf6689403f1207769ee6421'
RAW = ('console.log', 'execution.json', 'commands.json', 'wire/observations.json',
       'wire/uart-isolated.json', 'initramfs.cpio.gz')
DEPS = ('artifacts/kernel-artifacts/Image', 'artifacts/kernel-artifacts/regmap-i2c.ko',
        'artifacts/driver-modules/edge_snapshot/pinctrl-mcp23s08.ko',
        'artifacts/driver-modules/edge_snapshot/pinctrl-mcp23s08_i2c.ko', 'kernel_fixture.ko')
require, sha, read = wire.require, wire.sha, wire.read


def member(root, name):
    path = PurePosixPath(name)
    require(not path.is_absolute() and '..' not in path.parts and str(path) == name,
            'unsafe artifact path')
    result = root / name
    require(result.is_file() and result.resolve().is_relative_to(root.resolve()),
            'missing or external artifact: ' + name)
    return result


def clock_capture_coverage(recording, period_ps):
    """Require clock evidence across the whole raw capture, including its tail.

    Internally consistent first/last/count fields alone could describe only a
    tiny prefix. The execution observer is unchanged; this re-auditor binds its
    independent RisingEdge observations to the retained public-pin interval.
    """
    require(type(period_ps) is int and period_ps in (25000, 50000), 'unknown capture clock period')
    rows, clock = recording.get('pin_rows'), recording.get('clock_observation')
    require(type(rows) is list and len(rows) >= 2 and type(rows[0]) is dict and type(rows[-1]) is dict,
            'missing raw capture endpoints for clock coverage')
    require(type(clock) is dict, 'missing clock capture coverage')
    endpoints = (rows[0].get('t_ps'), rows[-1].get('t_ps'), recording.get('end_ps'),
                 clock.get('first_ps'), clock.get('last_ps'))
    require(all(type(value) is int for value in endpoints), 'clock capture endpoints must be integer picoseconds')
    start, last_row, end, first_rise, last_rise = endpoints
    require(0 <= start < end and last_row == end, 'raw capture endpoints disagree')
    require(start <= first_rise <= last_rise <= end, 'clock observer lies outside raw capture')
    require(first_rise - start <= period_ps, 'clock observer omits capture prefix')
    require(end - last_rise <= period_ps, 'clock observer omits capture tail')
    require(type(clock.get('rises')) is int and clock['rises'] > 100,
            'invalid observed clock count')
    require(all(type(clock.get(key)) is int and clock[key] == period_ps
                for key in ('minimum_period_ps', 'maximum_period_ps')),
            'invalid observed clock period')
    require(last_rise - first_rise == (clock['rises'] - 1) * period_ps,
            'clock capture count does not cover its interval')


def observed_case(spec, obs, isolated, raw_console, programs):
    require(obs['program_words'] == programs['trigger'], 'trigger program differs from freeze')
    require(obs['short_pulse']['uart_program_words'] == programs['uart'], 'UART program differs from freeze')
    require(type(spec.get('clock_hz')) is int and spec['clock_hz'] in (20000000, 40000000), 'unknown case clock')
    period = 1000000000000 // spec['clock_hz']
    clock_capture_coverage(obs, period)
    clock_capture_coverage(isolated, period)
    console, changes = normalize_console(raw_console)
    marker = f"BE_REQUEST abi={spec['abi']} edge={spec['edge_request']} active_low={int(spec['active_low'])}"
    require(console.splitlines().count(marker) == 1, 'actual guest subscription differs')
    observe, observer_sha = observer(spec['clock_hz'], spec['phase_ns'])
    result = observe(obs, 'edge_snapshot', spec, console, isolated)
    ids = [int(x) for x in re.findall(r'^LI_EVENT id=(\d+) timestamp=\d+\r?$', console, re.M)]
    require(ids == spec['expected_event_ids'], 'application event direction/order differs')
    live = re.findall(r'^BE_LIVE value=(\d+)\r?$', console, re.M)
    require(live == [str(spec['expected_live_value'])], 'application live GPIO differs')
    last = result['handler_reads'][-1]
    require(last['pointer'] == 18 and (last['data'][0] & 1) ^ int(spec['active_low']) == int(live[0]),
            'live value differs from actual GPIO wire response')
    require(not result['discrepancies'], 'predeclared driver requirement failed')
    result.update(clock_hz=spec['clock_hz'], phase_ns=spec['phase_ns'],
                  observed_clock=obs['clock_observation'], actual_event_ids=ids,
                  v2_metadata=check_metadata(console, spec, ids), observer_sha256=observer_sha,
                  console_normalizations=changes)
    return result


def guest_poweroff_complete(raw_console):
    """The frozen guest powers off itself; the parent shell never regains control."""
    console, _ = normalize_console(raw_console)
    lines = console.splitlines()
    complete = [i for i, line in enumerate(lines) if line == 'LI_COMPLETE']
    poweroff = [i for i, line in enumerate(lines) if line.endswith('reboot: Power down')]
    require(len(complete) == len(poweroff) == 1 and complete[0] < poweroff[0],
            'actual guest completion/poweroff sequence missing or duplicated')
    require(not any(line.startswith('FULL_LINUX_GUEST_EXIT=') for line in lines),
            'guest returned unexpectedly instead of its declared direct poweroff')
    require('LI_ERROR' not in console, 'guest reported an error before poweroff')


def execution_case(packet, case, spec, freeze):
    execution, commands = read(case/'execution.json'), read(case/'commands.json')
    binaries = freeze['binaries']
    for key, value in dict(variant='edge_snapshot', condition=spec['condition'],
        hardware_profile='flex-v3', engine=1, pin_mapping=[6,4,1,7], writable_mask=4,
        case_id=spec['id'], delay_us=spec['delay_us'], pulse_width_clocks=spec['pulse_width_clocks'],
        output_mode=spec['output_mode'], core_clock_hz=spec['clock_hz'], phase_ns=spec['phase_ns'],
        candidate_core='experiments/hardware_extension/rtl/flex_core.v',
        qemu_exit=0, simulator_exit=0, simulator_passed=True, infrastructure_error=None).items():
        require(execution.get(key) == value, 'execution receipt differs: ' + key)
    expected_hashes = dict(kernel_sha256=binaries[DEPS[0]],
        initramfs_sha256=sha(case/'initramfs.cpio.gz'), fixture_sha256=binaries['kernel_fixture.ko'],
        guest_sha256=binaries['guests/'+spec['id']])
    require(all(execution.get(k) == v for k,v in expected_hashes.items()), 'execution binary hashes differ')
    qemu = commands['qemu']
    require(qemu.count('-initrd') == qemu.count('-kernel') == qemu.count('-chardev') == 1,
            'missing or duplicate QEMU boot parameters')
    suffix = '/matrix/'+case.name+'/initramfs.cpio.gz'
    initrd = qemu[qemu.index('-initrd')+1]
    require(initrd.endswith(suffix), 'QEMU boot packet path differs')
    original = initrd[:-len(suffix)]
    require(original.startswith('/'), 'QEMU packet path is not absolute')
    socket = qemu[qemu.index('-chardev')+1]
    require(re.fullmatch(r'socket,id=bridge,path=/tmp/linux-rtl-\d+-'+re.escape(case.name)+r'\.sock', socket),
            'unexpected QEMU bridge socket')
    expected_qemu = ['qemu-system-aarch64','-machine','virt','-cpu','cortex-a57','-smp','2','-m','256',
        '-display','none','-serial','stdio','-monitor','none','-no-reboot','-nic','none',
        '-kernel',original+'/'+DEPS[0],'-initrd',initrd,'-append','console=ttyAMA0 rdinit=/init panic=1',
        '-device','virtio-serial-device','-chardev',socket,
        '-device','virtserialport,chardev=bridge,name=protocol,nr=1']
    require(qemu == expected_qemu, 'QEMU invocation differs from reviewed fixture')
    case_path = original+'/matrix/'+case.name
    sim = commands['simulator']
    require(len(sim) == 11 and sim[:6] == ['make','-C',case_path,'-f',case_path+'/Makefile','sim']
            and sim[6].startswith('PYTHON=/') and sim[7:] == [
                'COCOTB_RESULTS_FILE='+case_path+'/results.xml','SIM_BUILD='+case_path+'/sim_build',
                'CMD=/opt/oss-cad-suite/bin/iverilog','ICARUS_BIN_DIR=/opt/reviewer/icarus-bin'],
            'unexpected simulator invocation')
    rtl = ('src/flex_top.v','src/flex_loader.v','experiments/hardware_extension/rtl/flex_core.v',
           'experiments/linux_integration/tb.v')
    expected_make = '\n'.join(['SIM = icarus','TOPLEVEL_LANG = verilog','TOPLEVEL = tb',
        'COCOTB_TEST_MODULES = experiments.short_pulse_linux.bench',
        'VERILOG_SOURCES = '+' '.join(original+'/sources/'+name for name in rtl),
        'COMPILE_ARGS += -g2012 -DASIC_TOP=tt_um_stephen_ebert_flex',
        'include $(shell cocotb-config --makefiles)/Makefile.sim',''])
    require((case/'Makefile').read_text() == expected_make, 'compiled candidate RTL selection differs')
    require(all(name in freeze['source_manifest'] for name in rtl), 'compiled source missing from freeze')
    tests = list(ET.parse(case/'results.xml').iter('testcase'))
    require(len(tests) == 2 and {t.get('name') for t in tests} == {'linux_kernel_bridge','isolated_uart_reference'}
        and not any(t.find(tag) is not None for t in tests for tag in ('failure','error','skipped')),
        'incomplete simulator test evidence')
    boot = wire.cpio_files(gzip.decompress((case/'initramfs.cpio.gz').read_bytes()))
    expected_boot = {'guest':binaries['guests/'+spec['id']], 'kernel_fixture.ko':binaries['kernel_fixture.ko'],
        **{Path(name).name:binaries[name] for name in DEPS[1:-1]}}
    for name,digest in expected_boot.items():
        require(hashlib.sha256(boot[name]).hexdigest() == digest == sha(case/'rootfs'/name),
                'actual boot bytes differ: ' + name)
    init = boot['init'].decode()
    require(init == (case/'rootfs/init').read_text() and
            init.splitlines().count('/guest '+spec['condition']) == 1, 'actual boot guest invocation differs')
    guest_poweroff_complete((case/'console.log').read_text())
    return original


def audit(packet):
    packet = Path(packet).resolve()
    freeze, plan, programs, report = (read(packet/name) for name in
                                     ('freeze.json','plan.json','programs.json','report.json'))
    require(plan == make_plan() and len(plan['cases']) == 9, 'plan differs from reviewed nine cases')
    require(sha(packet/'plan.json') == freeze['plan_sha256'] == report['plan_sha256'], 'plan hash differs')
    require(sha(packet/'programs.json') == freeze['programs_sha256'], 'program catalog hash differs')
    require(sha(packet/'freeze.json') == report['freeze_sha256'], 'freeze hash differs')
    require(freeze['dependency_freeze_sha256'] == sha(packet/'dependency-freeze.json') == DEPENDENCY,
            'cached dependency packet differs')
    require(freeze['candidate_core_sha256'] == CORE and freeze['reused_dependencies'] is True,
            'candidate/dependency identity differs')
    prior = read(packet/'dependency-freeze.json')
    sources = freeze['source_manifest']
    required_sources = ('experiments/clock40_adoption/plan.py', 'experiments/clock40_adoption/observer.py',
        'experiments/clock40_adoption/run_linux.py', 'experiments/short_pulse_linux/audit.py',
        'experiments/short_pulse_linux/startup_adapter.py', 'experiments/linux_integration/audit.py',
        'experiments/linux_integration/provenance.py', 'experiments/application_gpio_paths/plan.py',
        'experiments/application_gpio_paths/audit.py', 'experiments/application_gpio_paths/guest_sources.py',
        'experiments/both_edge_repair/plan.py', 'experiments/both_edge_repair/guest_sources.py',
        'experiments/both_edge_repair/patches.py', 'experiments/short_pulse_repair/plan.py',
        'experiments/short_pulse_linux/recipe.py', 'experiments/race_window/audit_console_v2.py')
    require(all(name in sources for name in required_sources), 'audit dependency missing from freeze')
    for name,digest in sources.items():
        require(sha(member(packet/'sources',name)) == digest, 'snapshot source hash differs: '+name)
        # The decoder/generator code used now must match that used at execution.
        # This separately identified checker and its tests may be added later.
        if name.endswith('.py') and not name.endswith(('/check_linux.py','/test_check_linux.py')):
            require(sha(member(ROOT,name)) == digest, 'current audit dependency differs: '+name)
    require(sources[plan['candidate_core']] == CORE, 'wrong frozen candidate RTL')
    expected_binary_names = set(DEPS) | {'guests/'+s['id'] for s in plan['cases']}
    require(set(freeze['binaries']) == expected_binary_names, 'binary inventory differs')
    for name,digest in freeze['binaries'].items():
        require(sha(member(packet,name)) == digest, 'binary hash differs: '+name)
        if name in DEPS: require(digest == prior['binaries'][name], 'dependency binary changed: '+name)
    require(set(programs) == {s['id'] for s in plan['cases']}, 'program case inventory differs')
    require(report['status'] == 'passed' and report['errors'] == [] and report['sources_unchanged'] is True,
            'original execution did not pass')
    require([r['case_id'] for r in report['cases']] == [s['id'] for s in plan['cases']], 'result inventory differs')
    require(report['limits'] == plan['limits'], 'result limits differ')
    require({p.name for p in (packet/'matrix').iterdir()} == {'edge_snapshot-'+s['id'] for s in plan['cases']},
            'matrix inventory differs')
    builds = read(packet/'builds.json')
    require(len(builds) == 9, 'guest build inventory differs')
    require((packet/'guests/outputs.c').read_text() == physical_outputs(), 'generated output helper differs')
    results = []
    for spec, old, build in zip(plan['cases'], report['cases'], builds):
        case = packet/'matrix'/('edge_snapshot-'+spec['id'])
        hashes = {name:sha(member(case,name)) for name in RAW}
        require(old['evidence_sha256'] == hashes, 'raw evidence hashes differ: '+spec['id'])
        original = execution_case(packet, case, spec, freeze)
        source = guest(spec).replace('quantum_clocks=100 unmask_before=',
                                    f"quantum_clocks={spec['clock_hz']//200000} unmask_before=")
        require((packet/'guests'/(spec['id']+'.c')).read_text() == source, 'generated guest source differs')
        require(build == dict(returncode=0, command=['gcc','-static','-O2','-Wall','-Wextra','-Werror',
            '-I'+original+'/sources/experiments/short_pulse_linux', original+'/guests/'+spec['id']+'.c',
            original+'/guests/outputs.c','-Wl,--wrap=ioctl','-o',original+'/guests/'+spec['id']]),
            'guest compiler invocation differs')
        result = observed_case(spec, read(case/'wire/observations.json'),
            read(case/'wire/uart-isolated.json'), (case/'console.log').read_text(), programs[spec['id']])
        result['evidence_sha256'] = hashes
        require(result == old, 'recomputed result differs: '+spec['id'])
        results.append(result)
    return dict(status='passed', qualified_cases=len(results), cases=results,
        freeze_sha256=sha(packet/'freeze.json'), original_report_sha256=sha(packet/'report.json'),
        checker_sha256=sha(Path(__file__)), checker_was_in_execution_freeze=
            sources.get(str(Path(__file__).relative_to(ROOT))) == sha(Path(__file__)),
        limits=plan['limits'], simulation_rerun=False)


def controls(packet):
    receipt = audit(packet)
    packet = Path(packet)
    spec = next(s for s in read(packet/'plan.json')['cases']
                if s['clock_hz'] == 40000000 and s['phase_ns'] == 0 and s['previous_case_id'] == 'v2-low-both-1500us')
    case = packet/'matrix'/('edge_snapshot-'+spec['id'])
    obs, isolated = read(case/'wire/observations.json'), read(case/'wire/uart-isolated.json')
    console = (case/'console.log').read_text()
    programs = read(packet/'programs.json')[spec['id']]
    rejected = []
    def reject(name, mutate):
        values = [copy.deepcopy(spec), copy.deepcopy(obs), copy.deepcopy(isolated), console, copy.deepcopy(programs)]
        mutate(values)
        try: observed_case(*values)
        except (ValueError, KeyError, IndexError, TypeError) as error:
            rejected.append(dict(name=name, rejected=True, reason=str(error)))
        else: raise ValueError('damaged evidence accepted: '+name)
    def phase(values):
        values[0]['phase_ns'] = values[1]['phase_ns'] = 12.5
    reject('relabel phase without moving actual SCL edges', phase)
    def cadence(values):
        values[1]['clock_observation']['maximum_period_ps'] = 50000
    reject('wrong observed clock cadence', cadence)
    def shortened(values, index):
        clock = values[index]['clock_observation']
        clock['rises'] = 101
        clock['last_ps'] = clock['first_ps'] + 100 * 25000
    reject('shortened busy clock observation', lambda values: shortened(values, 1))
    reject('shortened isolated clock observation', lambda values: shortened(values, 2))
    def noninteger(values, index, endpoint):
        clock = values[index]['clock_observation']
        clock[endpoint] = float(clock[endpoint])
    reject('noninteger busy clock endpoint', lambda values: noninteger(values, 1, 'first_ps'))
    reject('noninteger isolated clock endpoint', lambda values: noninteger(values, 2, 'last_ps'))
    def uart(values):
        row = next(r for r in values[1]['pin_rows'] if r['uio_oe'] & 8 and r['armed'])
        row['uio_out'] ^= 8; row['uio_in'] ^= 8
    reject('damage actual UART pin value', uart)
    def pulse(values):
        rows = values[1]['pin_rows']
        row = next(b for a,b in zip(rows, rows[1:]) if a['gpa0'] and not b['gpa0'])
        row['t_ps'] += 25000
    reject('move actual pulse falling edge', pulse)
    reject('wrong guest subscription', lambda v: v.__setitem__(3, v[3].replace('BE_REQUEST abi=v2 edge=both', 'BE_REQUEST abi=v2 edge=rising')))
    reject('wrong userspace event direction', lambda v: v.__setitem__(3, v[3].replace('LI_EVENT id=2 ', 'LI_EVENT id=1 ', 1)))
    reject('wrong live GPIO value', lambda v: v.__setitem__(3, v[3].replace('BE_LIVE value=1', 'BE_LIVE value=0')))
    def live_association(values):
        values[0]['expected_live_value'] = 0
        values[3] = values[3].replace('BE_LIVE value=1', 'BE_LIVE value=0')
    reject('forge live label and prediction without corresponding wire read', live_association)
    receipt['negative_controls'] = rejected
    receipt['rejected_count'] = len(rejected)
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packet', type=Path)
    parser.add_argument('--controls', action='store_true')
    parser.add_argument('--report', type=Path, help='New report outside the retained evidence packet')
    args = parser.parse_args()
    result = (controls if args.controls else audit)(args.packet)
    if args.report:
        require(not args.report.resolve().is_relative_to(args.packet.resolve()), 'do not write into retained packet')
        with args.report.open('x') as stream:
            json.dump(result, stream, indent=2); stream.write('\n')
    print(json.dumps({key:result[key] for key in ('status','qualified_cases','rejected_count','checker_sha256') if key in result}))
