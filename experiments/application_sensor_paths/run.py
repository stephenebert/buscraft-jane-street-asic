#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run mixed sensor frames and real application cleanup in one Linux session."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.application_sensor_paths.bridge import SensorBridge
from experiments.max31855_linux import run as original
from experiments.max31855_fault_display.build import sha
from experiments.application_sensor_paths.audit import BINARIES, SENSOR_UTILITY, GENERIC_UTILITY

HERE = Path(__file__).resolve().parent

def require(value, message):
    if not value:
        raise ValueError(message)

def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')

def replace_once(text, old, new):
    require(text.count(old) == 1, 'guest patch context differs: ' + old)
    return text.replace(old, new, 1)

def guest_source(case):
    text = (ROOT / 'experiments/max31855_linux/guest.c').read_text()
    count = case.get('trigger_count', len(case['display_rows']))
    text = replace_once(text, '"-t", "sysfstrig0", "-l", "1", "-c", "3",',
                        f'"-t", "sysfstrig0", "-l", "1", "-c", "{count}",')
    text = replace_once(text, 'for (int i = 0; i < 3; ++i) trigger_once();',
                        f'for (int i = 0; i < {count}; ++i) trigger_once();')
    text = replace_once(text, 'WEXITSTATUS(status) != 1', f'WEXITSTATUS(status) != {case["exit"]}')
    text = replace_once(text, 'state.started != 8 || state.completed != 8',
                        f'state.started != {5+count} || state.completed != {5+count}')
    text = replace_once(text, '        execl("/iio_generic_buffer",',
                        f'        setenv("BC_INJECT_READ", "{case["injection"]}", 1);\n        execl("/iio_generic_buffer",')
    return text

class ChangingBridge(SensorBridge):
    def __init__(self, *args, words):
        self.expected_words = words
        super().__init__(*args)

    def transfer(self, length=4):
        index = len(self.frames)
        require(index < len(self.expected_words), 'unexpected extra SPI read')
        self.reload(int(self.expected_words[index], 16))
        return super().transfer(length)


def run(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    plan_bytes = (HERE / 'plan.json').read_bytes()
    require(hashlib.sha256(plan_bytes).hexdigest() == (HERE / 'plan.sha256').read_text().split()[0], 'plan changed')
    plan = json.loads(plan_bytes)
    save(output / 'plan.json', plan)
    paths = set(original.RTL_HASHES)
    paths.update(['experiments/linux_integration/prepare_guest.py', 'experiments/linux_integration/provenance.py',
                  'tools/protocol_program.py', 'tools/uart_program.py', 'tools/hardware_profile.py', 'LICENSE'])
    for folder in ('experiments/application_sensor_paths', 'experiments/max31855_linux',
                   'experiments/max31855', 'experiments/max31855_fault_display'):
        paths.update(str(p.relative_to(ROOT)) for p in (ROOT/folder).iterdir() if p.is_file())
    for name in paths:
        dest = output / 'source' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, dest)
    manifest = {name:sha(output/'source'/name) for name in sorted(paths)}
    save(output/'source-manifest.json',manifest)
    binary_source = args.input_binaries.resolve()
    utility = args.utility.resolve()
    specialized = utility/'iio_max31855_fault_buffer'
    receipt = json.loads((utility/'build.json').read_text())
    require(sha(specialized) == receipt['binaries']['iio_max31855_fault_buffer'], 'specialized binary changed')
    for name,digest in receipt['source_hashes'].items():
        require(sha(utility/name) == digest,'specialized source changed')
    for name,digest in BINARIES.items():
        require(sha(binary_source/name)==digest,'qualified input differs '+name)
    require(sha(specialized)==SENSOR_UTILITY and sha(args.scale_utility)==GENERIC_UTILITY,'qualified utility differs')
    dependency=output/'dependency-source';dependency.mkdir()
    shutil.copytree(utility/'source',dependency/'utility/source')
    shutil.copytree(utility/'include',dependency/'utility/include')
    shutil.copy2(utility/'build.json',dependency/'utility/build.json')
    shutil.copy2(binary_source.parent/'original-kernel-build.json',dependency/'original-kernel-build.json')
    shutil.copytree(binary_source.parent/'upstream-original',dependency/'upstream-original')
    build = output/'build';build.mkdir()
    wrapped = build/'iio_max31855_fault_buffer_wrapped'
    command=['gcc','-static','-O2','-Wall','-Wextra','-D_GNU_SOURCE','-I'+str(utility/'include'),
             str(utility/'source/iio_max31855_fault_buffer.c'),str(utility/'source/iio_utils.c'),
             str(HERE/'read_injection.c'),'-Wl,--wrap=read','-o',str(wrapped)]
    original.execute(command,build/'wrapper-build.log')
    source_inputs={str(p):sha(p) for p in [specialized,args.scale_utility.resolve(),utility/'build.json',wrapped]}
    source_inputs.update({str(binary_source/name):sha(binary_source/name) for name in ('Image','config','kernel_fixture.ko')})
    save(output/'inputs.json',dict(files=source_inputs,wrapper_sha256=sha(wrapped),wrapper_command=command,compiler=subprocess.check_output(['gcc','--version'],text=True)))
    results=[]
    report=dict(schema='application-sensor-paths-run-v1',status='running',plan_sha256=hashlib.sha256(plan_bytes).hexdigest(),cases=results)
    try:
        for case in plan['cases']:
            if args.case and case['name'] != args.case:
                continue
            print('Executing '+case['name'],flush=True)
            cbuild=build/case['name'];cbuild.mkdir()
            binaries=cbuild/'binaries';binaries.mkdir()
            guest=cbuild/'guest.c';guest.write_text(guest_source(case))
            cmd=['gcc','-static','-O2','-Wall','-Wextra','-I'+str(utility/'include'),'-I'+str(ROOT/'experiments/max31855_linux'),str(guest),'-o',str(binaries/'guest')]
            original.execute(cmd,cbuild/'guest-build.log')
            for name in ('Image','config','kernel_fixture.ko'):
                shutil.copy2(binary_source/name,binaries/name)
            selected={'specialized':specialized,'scale_only':args.scale_utility.resolve(),'wrapped':wrapped}[case['utility']]
            shutil.copy2(selected,binaries/'iio_generic_buffer')
            count=case.get('trigger_count',len(case['display_rows']))
            stream=plan['sequence_rows'][:count]
            words=plan['prefix_words']+[row.split()[1].split('=')[1] for row in stream]
            save(cbuild/'build.json',dict(case=case,guest_command=cmd,guest_source_sha256=sha(guest),binary_hashes={p.name:sha(p) for p in binaries.iterdir()},wire_words=words))
            old=original.SensorBridge
            original.SensorBridge=lambda *a:ChangingBridge(*a,words=words)
            try:
                result=original.one(output/case['name'],dict(name=case['name'],raw_word='01941400'),binaries,
                                    '/opt/oss-cad-suite/bin/iverilog','/opt/oss-cad-suite/bin/vvp')
            finally:
                original.SensorBridge=old
            results.append(result)
        report['status']='executed; requires independent application audit'
    except Exception as error:
        report.update(status='failed',error=repr(error))
        raise
    finally:
        report['source_unchanged']=all(sha(ROOT/n)==h for n,h in manifest.items())
        save(output/'report.json',report)
    require(report['source_unchanged'],'source changed during execution')

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--input-binaries',required=True,type=Path)
    p.add_argument('--utility',required=True,type=Path)
    p.add_argument('--scale-utility',required=True,type=Path)
    p.add_argument('--case')
    run(p.parse_args())
