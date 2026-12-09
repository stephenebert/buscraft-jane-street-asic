# SPDX-License-Identifier: Apache-2.0
"""Finite-pulse full-kernel and concurrent-UART co-simulation orchestrator.

Derived from the frozen linux_integration runner; driver modules are unchanged.

The guest runs under QEMU TCG. The socket transport has no simulated duration;
bus activity advances the independent RTL clock. This is functional coupling,
not a calibrated physical or real-time simulator.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/'experiments/short_pulse_linux'
SOURCE_ROOT=ROOT
BASE=ROOT/'build/linux-integration-01'
sys.path.insert(0, str(ROOT))
from tools.hardware_profile import profile
from experiments.short_pulse_linux.program import firmware, uart_firmware


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path,value):
    path.write_text(json.dumps(value,indent=2)+'\n')


def initramfs(case,variant,condition,fixture,guest):
    from experiments.linux_integration.prepare_guest import rootfs, make_initramfs
    directory=case/'rootfs'
    rootfs(directory)
    shutil.copy2(BASE/'kernel-artifacts/regmap-i2c.ko',directory/'regmap-i2c.ko')
    for source in (BASE/'driver-modules'/variant).glob('*.ko'):
        shutil.copy2(source,directory/source.name)
    shutil.copy2(fixture,directory/'kernel_fixture.ko')
    shutil.copy2(guest,directory/'guest')
    init='''#!/bin/sh
export PATH=/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
echo FULL_LINUX_BEGIN
uname -a
insmod /regmap-i2c.ko || poweroff -f
insmod /pinctrl-mcp23s08.ko || poweroff -f
insmod /pinctrl-mcp23s08_i2c.ko || poweroff -f
insmod /kernel_fixture.ko || poweroff -f
/guest CONDITION
status=$?
echo FULL_LINUX_GUEST_EXIT=$status
cat /proc/interrupts
poweroff -f
'''.replace('CONDITION',condition)
    (directory/'init').write_text(init)
    (directory/'init').chmod(0o755)
    make_initramfs(directory,case/'initramfs.cpio.gz')


def case_run(output,variant,spec,fixture,guest,timeout,hardware_profile='flex-v3',engine=1,
             *, clock_period_ns=50, phase_ns=0, candidate_core=None):
    if type(clock_period_ns) is not int or clock_period_ns not in (25,50):
        raise ValueError('clock period must be 25 or 50 ns')
    if phase_ns not in (0,clock_period_ns/2):
        raise ValueError('invalid phase')
    if clock_period_ns == 25 and candidate_core is None:
        raise ValueError('40 MHz requires the explicit candidate core')
    hardware=profile(hardware_profile,engine)
    rtl_sources = list(hardware['rtl_sources'])
    if candidate_core is not None:
        if hardware_profile != 'flex-v3':
            raise ValueError('candidate core requires the routing interface')
        rtl_sources[rtl_sources.index('src/flex_core.v')] = str(candidate_core)
    routing=dict(pin_mapping=[engine*4+2,engine*4,5-engine*4,engine*4+3],writable_mask=4) if hardware_profile=='flex-v3' else {}
    condition=spec["condition"]
    case=output/(variant+'-'+spec['id'])
    case.mkdir()
    initramfs(case,variant,condition,fixture,guest)
    wire=case/'wire';wire.mkdir()
    sock=Path('/tmp')/('linux-rtl-'+str(os.getpid())+'-'+variant+'-'+spec['id']+'.sock')
    assert not sock.exists()
    make=case/'Makefile'
    make.write_text('\n'.join([
        'SIM = icarus','TOPLEVEL_LANG = verilog','TOPLEVEL = tb',
        'COCOTB_TEST_MODULES = experiments.short_pulse_linux.bench',
        'VERILOG_SOURCES = '+' '.join(str(SOURCE_ROOT/p) for p in
          [*rtl_sources,'experiments/linux_integration/tb.v']),
        'COMPILE_ARGS += -g2012 -DASIC_TOP='+hardware['top'],
        'include $(shell cocotb-config --makefiles)/Makefile.sim','']))
    env=os.environ.copy()
    for key in ('COCOTB_TESTCASE','TESTCASE','COCOTB_TEST_FILTER','GATES','VERILOG_SOURCES',
                'SIM_BUILD','COCOTB_RESULTS_FILE','COCOTB_TEST_MODULES','MODULE','TOPLEVEL','SIM'):
        env.pop(key,None)
    env.update(PYTHONPATH=str(SOURCE_ROOT),LINUX_OUTPUT=str(wire),
               LINUX_BRIDGE_SOCKET=str(sock),LINUX_RPC_TIMEOUT=str(timeout),
               LINUX_HARDWARE_PROFILE=hardware_profile, LINUX_ENGINE=str(engine),
               LINUX_HALF_PERIOD_CLOCKS=str(5000//clock_period_ns), LINUX_PHASE_NS=str(phase_ns),
               LINUX_CLOCK_PERIOD_NS=str(clock_period_ns),
               COCOTB_RANDOM_SEED='20261010', SHORT_PULSE_SPEC=json.dumps({key:spec[key] for key in
                   ('id','position','delay_clocks','pulse_width_clocks','output_mode')}))
    simcmd=['make','-C',str(case),'-f',str(make),'sim','PYTHON='+sys.executable,
            'COCOTB_RESULTS_FILE='+str(case/'results.xml'),'SIM_BUILD='+str(case/'sim_build'),
            'CMD=/opt/oss-cad-suite/bin/iverilog','ICARUS_BIN_DIR=/opt/reviewer/icarus-bin']
    qcmd=['qemu-system-aarch64','-machine','virt','-cpu','cortex-a57','-smp','2','-m','256',
          '-display','none','-serial','stdio','-monitor','none','-no-reboot','-nic','none',
          '-kernel',str(BASE/'kernel-artifacts/Image'),'-initrd',str(case/'initramfs.cpio.gz'),
          '-append','console=ttyAMA0 rdinit=/init panic=1',
          '-device','virtio-serial-device',
          '-chardev','socket,id=bridge,path='+str(sock),
          '-device','virtserialport,chardev=bridge,name=protocol,nr=1']
    save(case/'commands.json',dict(simulator=simcmd,qemu=qcmd))
    start=time.time(); qemu=None; failure=None
    with (case/'simulation.log').open('w') as slog,(case/'console.log').open('w') as qlog:
        sim=subprocess.Popen(simcmd,env=env,stdout=slog,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+30
            while not sock.exists():
                if sim.poll() is not None or time.monotonic()>deadline:
                    raise RuntimeError('RTL bridge did not start')
                time.sleep(0.1)
            qemu=subprocess.Popen(qcmd,stdout=qlog,stderr=subprocess.STDOUT)
            deadline=time.monotonic()+timeout
            while qemu.poll() is None:
                if sim.poll() not in (None,0):
                    raise RuntimeError('RTL bridge failed while guest was running')
                if time.monotonic()>deadline:
                    raise RuntimeError('guest exceeded execution timeout')
                time.sleep(0.1)
            sim.wait(timeout=timeout)
        except Exception as error:
            failure=str(error)
        finally:
            for process in (qemu,sim):
                if process is not None and process.poll() is None:
                    process.terminate()
                    try:process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill();process.wait()
    if sock.exists():sock.unlink()
    tests=list(ET.parse(case/'results.xml').iter('testcase')) if (case/'results.xml').exists() else []
    passed=({test.get('name') for test in tests} == {'linux_kernel_bridge','isolated_uart_reference'}
            and len(tests)==2 and not any(test.find(tag) is not None
                for test in tests for tag in ('failure','error','skipped')))
    receipt=dict(variant=variant,condition=condition,hardware_profile=hardware_profile,engine=engine,**routing,case_id=spec["id"],
                 delay_us=spec.get("delay_us"),pulse_width_clocks=spec["pulse_width_clocks"],
                 output_mode=spec["output_mode"],elapsed_seconds=time.time()-start,
                 core_clock_hz=1000000000//clock_period_ns, phase_ns=phase_ns,
                 candidate_core=None if candidate_core is None else str(candidate_core),
                 qemu_exit=None if qemu is None else qemu.returncode,simulator_exit=sim.returncode,
                 simulator_passed=passed,infrastructure_error=failure,
                 kernel_sha256=sha(BASE/'kernel-artifacts/Image'),initramfs_sha256=sha(case/'initramfs.cpio.gz'),
                 fixture_sha256=sha(fixture),guest_sha256=sha(guest))
    save(case/'execution.json',receipt)
    print(json.dumps(receipt),flush=True)
    if failure or not passed or receipt['qemu_exit']!=0 or sim.returncode!=0:
        raise RuntimeError('incomplete case '+case.name)
    return receipt



def source_manifest():
    sources = []
    for directory in ['experiments/short_pulse_linux', 'experiments/race_window',
                      'experiments/linux_integration', 'experiments/robust_trigger',
                      'experiments/transaction_lifetime', 'experiments/linux_physical_profile']:
        sources.extend(p for p in (ROOT/directory).iterdir()
            if p.is_file() and (p.suffix in ('.py', '.c', '.h', '.json', '.md', '.sh') or p.name == 'Kbuild'))
    sources += [*(ROOT/p for p in profile('flex-v3',1)['rtl_sources']),
        ROOT/'experiments/linux_integration/tb.v', ROOT/'tools/hardware_profile.py',
        ROOT/'tools/protocol_program.py', ROOT/'tools/uart_program.py',
        ROOT/'tools/check_race_window_dependencies.py',
        ROOT/'experiments/release_integration/run.py', ROOT/'experiments/release_integration/source_cache.py',
        ROOT/'LICENSE', ROOT/'NOTICE',
        ROOT/'experiments/robust_trigger/LICENSE.GPL-2.0']
    return {str(p.relative_to(ROOT)):sha(p) for p in sorted(set(sources))}


def program_manifest(plan):
    def record(words):
        words=list(words)
        return dict(words=words,sha256=hashlib.sha256(b''.join(w.to_bytes(2,'big') for w in words)).hexdigest())
    return dict(schema='short-pulse-frozen-programs-v1',uart=record(uart_firmware()),
        cases={case['id']:record(firmware(case['delay_clocks'],case['pulse_width_clocks'],
            case['output_mode']).words) for case in plan['cases']})


def binary_manifest(artifacts,fixture,guest):
    return dict(artifact_directory=str(artifacts),kernel_sha256=sha(artifacts/'kernel-artifacts/Image'),
        fixture_sha256=sha(fixture),guest_sha256=sha(guest),
        regmap_sha256=sha(artifacts/'kernel-artifacts/regmap-i2c.ko'),
        driver_modules={variant:{p.name:sha(p) for p in sorted(
            (artifacts/'driver-modules'/variant).glob('*.ko'))} for variant in ('old','complete_fix')})


def main():
    global BASE,SOURCE_ROOT
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--plan',type=Path,default=HERE/'plan.json')
    parser.add_argument('--programs',type=Path,required=True)
    parser.add_argument('--frozen-plan',type=Path,required=True)
    parser.add_argument('--artifacts',type=Path,required=True)
    parser.add_argument('--fixture',type=Path,required=True)
    parser.add_argument('--guest',type=Path,required=True)
    parser.add_argument('--timeout',type=int,default=360)
    parser.add_argument('--jobs',type=int,choices=(1,2,3),default=1)
    args=parser.parse_args()
    BASE=args.artifacts.resolve()
    plan=json.loads(args.plan.read_text());freeze=json.loads(args.frozen_plan.read_text())
    manifest=source_manifest();programs=json.loads(args.programs.read_text())
    inputs=binary_manifest(BASE,args.fixture.resolve(),args.guest.resolve())
    if freeze.get('execution_authorized') is not True:
        raise ValueError('pre-execution receipt must authorize this full matrix')
    if freeze.get('plan_sha256') != sha(args.plan) or freeze.get('programs_sha256') != sha(args.programs):
        raise ValueError('plan/program catalog differs from pre-execution freeze')
    if freeze.get('source_manifest') != manifest or freeze.get('input_binaries') != inputs:
        raise ValueError('sources/binaries differ from pre-execution freeze')
    if programs != program_manifest(plan):
        raise ValueError('compiled programs differ from frozen pre-execution catalog')
    if (freeze.get('hardware_profile'),freeze.get('engine'),freeze.get('pin_mapping'),freeze.get('writable_mask')) != ('flex-v3',1,[6,4,1,7],4):
        raise ValueError('unexpected frozen routing configuration')
    cases=plan['cases'];variants=('old','complete_fix')
    if len(cases)!=10 or len({case['id'] for case in cases})!=10 or plan['declared_boot_count']!=20:
        raise ValueError('expected exactly ten recipes and twenty full Linux boots')
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=False)
    for src,name in ((args.plan,'plan.json'),(args.programs,'programs.json'),(args.frozen_plan,'plan-freeze.json')):
        shutil.copy2(src,output/name)
    save(output/'source-manifest.json',manifest)
    for name in manifest:
        dest=output/'sources'/name;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(ROOT/name,dest)
        if sha(dest)!=manifest[name]:raise RuntimeError('snapshot differs from frozen source: '+name)
    SOURCE_ROOT=output/'sources'
    save(output/'input-binaries.json',inputs)
    results=[];errors=[]
    def summary():
        unchanged=all(sha(ROOT/name)==expected and sha(SOURCE_ROOT/name)==expected for name,expected in manifest.items())
        binaries_unchanged=binary_manifest(BASE,args.fixture.resolve(),args.guest.resolve())==inputs
        value=dict(schema='short-pulse-execution-summary-v1',hardware_profile='flex-v3',engine=1,
            pin_mapping=[6,4,1,7],writable_mask=4,cases=sorted(results,key=lambda r:(r['case_id'],r['variant'])),
            errors=errors,expected_case_count=20,sources_unchanged=unchanged,binaries_unchanged=binaries_unchanged,
            status='executed' if len(results)==20 and not errors and unchanged and binaries_unchanged else 'incomplete')
        save(output/'execution-summary.json',value)
        return value
    summary()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            pending={pool.submit(case_run,output,variant,spec,args.fixture.resolve(),args.guest.resolve(),
                args.timeout):variant+'-'+spec['id'] for spec in cases for variant in variants}
            for future in concurrent.futures.as_completed(pending):
                try:results.append(future.result())
                except Exception as error:
                    errors.append(dict(case=pending[future],error=repr(error)))
                summary()
    finally:
        final=summary()
    if final['status']!='executed':
        raise RuntimeError('incomplete matrix; all available attempts and failures retained')


if __name__=='__main__':
    main()
