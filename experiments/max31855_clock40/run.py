#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run matched Linux sensor application paths at explicit 20 and 40 MHz clocks."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.application_sensor_paths import run as stream
from experiments.application_sensor_paths.audit import BINARIES, GENERIC_UTILITY, words_for
from experiments.max31855_linux import run as linux
from experiments.max31855_clock40.bridge import make_bridge
from experiments.max31855_clock40.plan import make, CORE, CORE_SHA, SPECIALIZED_SOURCE_SHA
from experiments.max31855_fault_display.build import build as build_utility

sha, save, require = stream.sha, stream.save, stream.require


def guest_cleanup(text):
    old = '    printf("MX_GENERIC_CLEANUP buffer_enabled=%s\\n", text);'
    new = old + '''
    {
        char trigger_path[256], selected_trigger[128];
        snprintf(trigger_path, sizeof(trigger_path), "%s/trigger/current_trigger", device_dir);
        if (read_text(trigger_path, selected_trigger, sizeof(selected_trigger)) < 0)
            die("observe application trigger cleanup");
        printf("MX_TRIGGER_AFTER value=%s\\n", selected_trigger[0] ? selected_trigger : "NONE");
    }
'''
    return stream.replace_once(text, old, new)


def snapshot_sources(output, paths):
    """Keep the 20 MHz comparator frozen after adopting the 40 MHz core."""
    current = {name: sha(ROOT/name) for name in paths}
    frozen = ROOT/'experiments/flexibility/rtl/flex_core.v'
    require(sha(frozen) == linux.RTL_HASHES['src/flex_core.v'], 'retained frozen core differs')
    for name, digest in linux.RTL_HASHES.items():
        allowed = (digest, CORE_SHA) if name == 'src/flex_core.v' else (digest,)
        require(current[name] in allowed, 'unqualified production RTL: ' + name)
    manifest = {}
    for name in sorted(paths):
        dest = output/'source'/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        source = frozen if name == 'src/flex_core.v' else ROOT/name
        shutil.copy2(source, dest)
        manifest[name] = sha(dest)
    save(output/'source-manifest.json', manifest)
    save(output/'checkout-source-manifest.json', current)
    require(all(sha(ROOT/n) == digest for n, digest in current.items()), 'checkout changed while freezing')
    return current


def run(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    plan = make()
    require(sha(ROOT / CORE) == CORE_SHA, 'candidate core differs')
    save(output / 'plan.json', plan)
    paths = set(linux.RTL_HASHES) | {CORE, 'demo/asic-bringup/clock_profiles.py',
        'experiments/linux_integration/prepare_guest.py', 'experiments/linux_integration/provenance.py',
        'tools/protocol_program.py', 'tools/uart_program.py', 'tools/hardware_profile.py', 'LICENSE', 'NOTICE'}
    for folder in ('experiments/application_sensor_paths', 'experiments/max31855_linux',
                   'experiments/max31855', 'experiments/max31855_fault_display', 'experiments/max31855_clock40'):
        paths.update(str(p.relative_to(ROOT)) for p in (ROOT/folder).iterdir() if p.is_file())
    manifest = snapshot_sources(output, paths)
    binary_source = args.input_binaries.resolve()
    utility = output/'utility-current'
    build_utility(args.scale_build.resolve(), utility)
    specialized, generic = utility/'iio_max31855_fault_buffer', args.scale_utility.resolve()
    receipt = json.loads((utility/'build.json').read_text())
    for name,digest in receipt['source_hashes'].items():
        require(sha(utility/name) == digest, 'utility source differs: '+name)
    for name,digest in BINARIES.items():
        require(sha(binary_source/name) == digest, 'qualified kernel dependency differs: '+name)
    require(sha(utility/'source/iio_max31855_fault_buffer.c') == SPECIALIZED_SOURCE_SHA, 'current specialized source differs')
    require(sha(specialized) == receipt['binaries']['iio_max31855_fault_buffer'] and sha(generic) == GENERIC_UTILITY, 'qualified utilities differ')
    dependency = output/'dependency-source'; dependency.mkdir()
    shutil.copytree(utility/'source', dependency/'utility/source')
    shutil.copytree(utility/'include', dependency/'utility/include')
    shutil.copy2(utility/'build.json', dependency/'utility/build.json')
    shutil.copy2(binary_source.parent/'original-kernel-build.json', dependency/'original-kernel-build.json')
    shutil.copytree(binary_source.parent/'upstream-original', dependency/'upstream-original')
    build = output/'build'; build.mkdir()
    wrapped = build/'iio_max31855_fault_buffer_wrapped'
    command = ['gcc','-static','-O2','-Wall','-Wextra','-D_GNU_SOURCE','-I'+str(utility/'include'),
        str(utility/'source/iio_max31855_fault_buffer.c'),str(utility/'source/iio_utils.c'),
        str(ROOT/'experiments/application_sensor_paths/read_injection.c'),'-Wl,--wrap=read','-o',str(wrapped)]
    linux.execute(command, build/'wrapper-build.log')
    inputs = {str(p):sha(p) for p in (specialized, generic, utility/'build.json', wrapped)}
    inputs.update({str(binary_source/n):sha(binary_source/n) for n in BINARIES})
    save(output/'inputs.json', dict(files=inputs, wrapper_sha256=sha(wrapped), wrapper_command=command,
        compiler=subprocess.check_output(['gcc','--version'],text=True), cached_dependencies=True))
    for case in plan['cases']:
        cbuild = build/case['name']; cbuild.mkdir()
        bins = cbuild/'binaries'; bins.mkdir()
        guest = cbuild/'guest.c'; guest.write_text(guest_cleanup(stream.guest_source(case)))
        cmd = ['gcc','-static','-O2','-Wall','-Wextra','-I'+str(utility/'include'),
               '-I'+str(ROOT/'experiments/max31855_linux'),str(guest),'-o',str(bins/'guest')]
        linux.execute(cmd, cbuild/'guest-build.log')
        for name in BINARIES: shutil.copy2(binary_source/name, bins/name)
        selected = {'specialized':specialized,'scale_only':generic,'wrapped':wrapped}[case['utility']]
        shutil.copy2(selected, bins/'iio_generic_buffer')
        save(cbuild/'build.json', dict(case=case, guest_command=cmd, guest_source_sha256=sha(guest),
            binary_hashes={p.name:sha(p) for p in bins.iterdir()}, wire_words=words_for(plan,case)))
    constants = build/'constants'; constants.mkdir()
    bins = constants/'binaries'; bins.mkdir()
    guest = constants/'guest.c'; guest.write_text(guest_cleanup((ROOT/'experiments/max31855_linux/guest.c').read_text()))
    cmd = ['gcc','-static','-O2','-Wall','-Wextra','-I'+str(utility/'include'),'-I'+str(ROOT/'experiments/max31855_linux'),str(guest),'-o',str(bins/'guest')]
    linux.execute(cmd, constants/'guest-build.log')
    for name in BINARIES: shutil.copy2(binary_source/name,bins/name)
    shutil.copy2(specialized,bins/'iio_generic_buffer')
    save(constants/'build.json',dict(guest_command=cmd,guest_source_sha256=sha(guest),binary_hashes={p.name:sha(p) for p in bins.iterdir()}))
    report = dict(schema='max31855-clock-migration-run-v1', status='running', cases=[], watchdogs=[],
        plan_sha256=sha(output/'plan.json'), cached_dependencies=True)
    try:
        for selected in plan['clocks']:
            name = selected['clock_profile']
            group = output/name; group.mkdir()
            for case in plan['cases']:
                if args.case and case['name'] != args.case: continue
                words = words_for(plan,case)
                print(name+': '+case['name'], flush=True)
                previous = linux.SensorBridge
                linux.SensorBridge = lambda case, unused_root, *a: make_bridge(case, output/'source', *a, clock_profile=name, words=words)
                try:
                    result = linux.one(group/case['name'], dict(name=case['name'],raw_word='01941400'),
                        build/case['name']/'binaries', args.iverilog, args.vvp)
                finally:
                    linux.SensorBridge = previous
                result.update(clock_profile=name,kind='stream',case_id=case['name'])
                report['cases'].append(result)
                save(output/'report.json',report)
            if not args.case:
                for profile in plan['constant_profiles']:
                    print(name+': constant_'+profile['name'],flush=True)
                    previous = linux.SensorBridge
                    linux.SensorBridge = lambda case, unused_root, *a: make_bridge(case,output/'source',*a,clock_profile=name,words=[profile['raw_word'].lower().removeprefix('0x')]*8)
                    try:
                        result = linux.one(group/('constant_'+profile['name']),profile,constants/'binaries',args.iverilog,args.vvp)
                    finally:
                        linux.SensorBridge = previous
                    result.update(clock_profile=name,kind='constant',case_id='constant_'+profile['name'])
                    report['cases'].append(result); save(output/'report.json',report)
            probe = make_bridge(group/'watchdog', output/'source', args.iverilog, args.vvp, 0x01941400,
                                clock_profile=name)
            try: probe.stall()
            finally: probe.close()
            report['watchdogs'].append(dict(clock_profile=name, path=str((group/'watchdog').relative_to(output))))
        report['status'] = 'executed; requires independent clock and application audit'
    except Exception as error:
        report.update(status='failed', error=repr(error))
        raise
    finally:
        report['source_unchanged'] = all(sha(ROOT/n) == digest for n,digest in manifest.items())
        report['plan_unchanged'] = plan == json.loads((output/'plan.json').read_text())
        save(output/'report.json', report)
    require(report['source_unchanged'] and report['plan_unchanged'], 'sources or plan changed during execution')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('output','input-binaries','scale-build','scale-utility'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--case', help='development subset only; full audit requires all cases')
    parser.add_argument('--iverilog', default='/opt/oss-cad-suite/bin/iverilog')
    parser.add_argument('--vvp', default='/opt/oss-cad-suite/bin/vvp')
    run(parser.parse_args())
