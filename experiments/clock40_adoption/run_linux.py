# SPDX-License-Identifier: Apache-2.0
"""Run the candidate with real Linux, then independently audit public wires.

Requires the retained application-GPIO dependency packet mounted read-only at
/prepared. These are cached dependencies; this is not a clean dependency build.
"""
import argparse
import gzip
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

from experiments.short_pulse_linux import run as retained, program
from experiments.short_pulse_linux import audit as wire
from experiments.application_gpio_paths.guest_sources import guest, physical_outputs
from experiments.application_gpio_paths.audit import check_metadata
from experiments.race_window.audit_console_v2 import normalize_console
from experiments.clock40_adoption.plan import make_plan
from experiments.clock40_adoption.observer import observer

ROOT = Path(__file__).resolve().parents[2]
CORE = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
DEPENDENCY_FREEZE = '8e8108ed82b836dbc3b2bf5184daa6574e3d8aacfaf6689403f1207769ee6421'


def run(output, prepared):
    require, sha, save = wire.require, wire.sha, retained.save
    require(not output.exists(), 'use a new output directory')
    require(sha(prepared/'freeze.json') == DEPENDENCY_FREEZE, 'cached dependency packet differs')
    prior = wire.read(prepared/'freeze.json')
    names = ['artifacts/kernel-artifacts/Image', 'artifacts/kernel-artifacts/regmap-i2c.ko',
             'artifacts/driver-modules/edge_snapshot/pinctrl-mcp23s08.ko',
             'artifacts/driver-modules/edge_snapshot/pinctrl-mcp23s08_i2c.ko', 'kernel_fixture.ko']
    for name in names:
        require(sha(prepared/name) == prior['binaries'][name], 'cached dependency differs: '+name)
    plan = make_plan()
    require(sha(ROOT/plan['candidate_core']) == CORE, 'candidate RTL changed')
    output.mkdir(parents=True)
    save(output/'plan.json', plan)
    for name in names:
        dest = output/name; dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(prepared/name, dest)
    shutil.copyfile(prepared/'freeze.json', output/'dependency-freeze.json')
    sources = retained.source_manifest()
    for folder in ('experiments/clock40_adoption', 'experiments/application_gpio_paths',
                   'experiments/both_edge_repair', 'experiments/short_pulse_repair'):
        for p in (ROOT/folder).glob('*'):
            if p.is_file(): sources[str(p.relative_to(ROOT))] = sha(p)
    sources[plan['candidate_core']] = CORE
    for name, digest in sources.items():
        dest = output/'sources'/name; dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/name, dest)
        require(sha(dest) == digest, 'source changed during snapshot')
    guests = output/'guests'; guests.mkdir()
    (guests/'outputs.c').write_text(physical_outputs())
    builds, programs = [], {}
    for spec in plan['cases']:
        mhz = spec['clock_hz']//1000000
        source = guest(spec)
        old = 'quantum_clocks=100 unmask_before='
        require(source.count(old) == 1, 'guest clock ledger anchor changed')
        source = source.replace(old, f'quantum_clocks={mhz*5} unmask_before=')
        (guests/(spec['id']+'.c')).write_text(source)
        command = ['gcc', '-static', '-O2', '-Wall', '-Wextra', '-Werror',
                   '-I'+str(output/'sources/experiments/short_pulse_linux'),
                   str(guests/(spec['id']+'.c')), str(guests/'outputs.c'), '-Wl,--wrap=ioctl',
                   '-o', str(guests/spec['id'])]
        with (guests/(spec['id']+'.log')).open('x') as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
        builds.append(dict(command=command, returncode=result.returncode))
        save(output/'builds.json', builds); result.check_returncode()
        programs[spec['id']] = dict(trigger=list(program.firmware(spec['delay_clocks'],
            spec['pulse_width_clocks'], spec['output_mode'], clock_hz=spec['clock_hz']).words),
            uart=program.uart_firmware(mhz*128//20))
    save(output/'programs.json', programs)
    binaries = {name:sha(output/name) for name in names}
    binaries.update({'guests/'+s['id']:sha(guests/s['id']) for s in plan['cases']})
    freeze = dict(plan_sha256=sha(output/'plan.json'), programs_sha256=sha(output/'programs.json'),
                  source_manifest=sources, binaries=binaries,
                  dependency_freeze_sha256=sha(output/'dependency-freeze.json'),
                  reused_dependencies=True, candidate_core_sha256=CORE)
    save(output/'freeze.json', freeze)
    retained.BASE = output/'artifacts'; retained.SOURCE_ROOT = output/'sources'
    matrix = output/'matrix'; matrix.mkdir()
    results, errors = [], []
    for spec in plan['cases']:
        try:
            ex = retained.case_run(matrix, 'edge_snapshot', spec, output/'kernel_fixture.ko',
                guests/spec['id'], 360, clock_period_ns=1000000000//spec['clock_hz'],
                phase_ns=spec['phase_ns'], candidate_core=plan['candidate_core'])
            case = matrix/('edge_snapshot-'+spec['id'])
            obs, isolated = wire.read(case/'wire/observations.json'), wire.read(case/'wire/uart-isolated.json')
            require(obs['program_words'] == programs[spec['id']]['trigger'], 'actual trigger image differs')
            require(obs['short_pulse']['uart_program_words'] == programs[spec['id']]['uart'], 'actual UART image differs')
            console, normalizations = normalize_console((case/'console.log').read_text())
            marker = f"BE_REQUEST abi={spec['abi']} edge={spec['edge_request']} active_low={int(spec['active_low'])}"
            require(console.splitlines().count(marker) == 1, 'actual guest subscription differs')
            observe, observer_sha = observer(spec['clock_hz'], spec['phase_ns'])
            result = observe(obs, 'edge_snapshot', spec, console, isolated)
            ids = [int(x) for x in re.findall(r'^LI_EVENT id=(\d+) timestamp=\d+\r?$', console, re.M)]
            require(ids == spec['expected_event_ids'], 'application event direction/order differs')
            live = re.findall(r'^BE_LIVE value=(\d+)\r?$', console, re.M)
            require(live == [str(spec['expected_live_value'])], 'application live GPIO differs')
            last = result['handler_reads'][-1]
            require(last['pointer'] == 18 and (last['data'][0]&1)^int(spec['active_low']) == int(live[0]),
                    'live value differs from actual GPIO wire response')
            metadata = check_metadata(console, spec, ids)
            require(not result['discrepancies'], 'driver result differs from predeclared requirement')
            actual_boot = wire.cpio_files(gzip.decompress((case/'initramfs.cpio.gz').read_bytes()))
            wanted = {'guest':binaries['guests/'+spec['id']], 'kernel_fixture.ko':binaries['kernel_fixture.ko'],
                      'regmap-i2c.ko':binaries['artifacts/kernel-artifacts/regmap-i2c.ko']}
            wanted.update({Path(n).name:d for n,d in binaries.items() if n.startswith('artifacts/driver-modules/')})
            for name,digest in wanted.items():
                require(hashlib.sha256(actual_boot[name]).hexdigest() == digest, 'boot bytes differ: '+name)
            require(ex['kernel_sha256'] == binaries['artifacts/kernel-artifacts/Image'], 'kernel identity differs')
            result.update(clock_hz=spec['clock_hz'], phase_ns=spec['phase_ns'],
                          observed_clock=obs['clock_observation'], actual_event_ids=ids,
                          v2_metadata=metadata, observer_sha256=observer_sha,
                          console_normalizations=normalizations)
            result['evidence_sha256'] = {name:sha(case/name) for name in
                ('console.log','execution.json','commands.json','wire/observations.json','wire/uart-isolated.json','initramfs.cpio.gz')}
            results.append(result)
        except Exception as error:
            errors.append(dict(case=spec['id'], error=str(error)))
        save(output/'progress.json', dict(results=results, errors=errors))
    unchanged = all(sha(ROOT/n) == d == sha(output/'sources'/n) for n,d in sources.items())
    require(all(sha(output/n) == d for n,d in binaries.items()), 'binary changed during execution')
    require(sha(output/'plan.json') == freeze['plan_sha256'] and
            sha(output/'programs.json') == freeze['programs_sha256'], 'plan or program freeze changed')
    passed = len(results) == 9 and not errors and unchanged
    report = dict(status='passed' if passed else 'failed', cases=results, errors=errors,
                  sources_unchanged=unchanged, plan_sha256=sha(output/'plan.json'),
                  freeze_sha256=sha(output/'freeze.json'), limits=plan['limits'])
    save(output/'report.json', report)
    print(json.dumps(dict(status=report['status'], qualified_cases=len(results), errors=errors)), flush=True)
    require(passed, 'Linux clock migration checks failed; retain all observations')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--prepared', type=Path, required=True)
    args=parser.parse_args()
    run(args.output.resolve(), args.prepared.resolve())
