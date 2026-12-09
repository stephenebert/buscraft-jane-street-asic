"""Race-window full-kernel and public-pin RTL co-simulation orchestrator.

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
HERE=ROOT/'experiments/race_window'
BASE=ROOT/'build/linux-integration-01'
sys.path.insert(0, str(ROOT))
from tools.hardware_profile import profile, LEGACY, PROFILES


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


def case_run(output,variant,spec,fixture,guest,timeout,hardware_profile=LEGACY,engine=0):
    hardware=profile(hardware_profile,engine)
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
        'COCOTB_TEST_MODULES = experiments.race_window.bench',
        'VERILOG_SOURCES = '+' '.join(str(ROOT/p) for p in
          [*hardware['rtl_sources'],'experiments/linux_integration/tb.v']),
        'COMPILE_ARGS += -g2012 -DASIC_TOP='+hardware['top'],
        'include $(shell cocotb-config --makefiles)/Makefile.sim','']))
    env=os.environ.copy()
    for key in ('COCOTB_TESTCASE','TESTCASE','COCOTB_TEST_FILTER','GATES','VERILOG_SOURCES',
                'SIM_BUILD','COCOTB_RESULTS_FILE','COCOTB_TEST_MODULES','MODULE','TOPLEVEL','SIM'):
        env.pop(key,None)
    env.update(PYTHONPATH=str(ROOT)+':'+str(ROOT/'test'),LINUX_OUTPUT=str(wire),
               LINUX_BRIDGE_SOCKET=str(sock),LINUX_RPC_TIMEOUT=str(timeout),
               LINUX_HARDWARE_PROFILE=hardware_profile, LINUX_ENGINE=str(engine),
               COCOTB_RANDOM_SEED='20261006', RACE_WINDOW_CASE=spec['id'],
               RACE_WINDOW_DELAY_CLOCKS=str((spec.get('delay_us') or 0)*20))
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
            sim.wait(timeout=20)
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
    passed=len(tests)==1 and not any(tests[0].find(tag) is not None for tag in ['failure','error','skipped'])
    receipt=dict(variant=variant,condition=condition,hardware_profile=hardware_profile,engine=engine,**routing,case_id=spec["id"],
                 delay_us=spec.get("delay_us"),elapsed_seconds=time.time()-start,
                 qemu_exit=None if qemu is None else qemu.returncode,simulator_exit=sim.returncode,
                 simulator_passed=passed,infrastructure_error=failure,
                 kernel_sha256=sha(BASE/'kernel-artifacts/Image'),initramfs_sha256=sha(case/'initramfs.cpio.gz'),
                 fixture_sha256=sha(fixture),guest_sha256=sha(guest))
    save(case/'execution.json',receipt)
    print(json.dumps(receipt),flush=True)
    if failure or not passed or receipt['qemu_exit']!=0 or sim.returncode!=0:
        raise RuntimeError('incomplete case '+case.name)
    return receipt


def source_manifest(hardware_profile=LEGACY,engine=0):
    hardware=profile(hardware_profile,engine)
    routing=dict(pin_mapping=[engine*4+2,engine*4,5-engine*4,engine*4+3],writable_mask=4) if hardware_profile=='flex-v3' else {}
    sources = []
    for directory in ['experiments/race_window', 'experiments/linux_integration',
                      'experiments/robust_trigger', 'experiments/transaction_lifetime',
                      'experiments/linux_physical_profile']:
        sources.extend(p for p in (ROOT/directory).iterdir()
                       if p.suffix in ('.py', '.c', '.h') or p.name == 'Kbuild')
    sources += [*(ROOT/p for p in hardware['rtl_sources']),
                ROOT/'experiments/linux_integration/tb.v', ROOT/'tools/hardware_profile.py',
                ROOT/'tools/protocol_program.py']
    return {str(p.relative_to(ROOT)): sha(p) for p in sorted(sources)}


def validate_frozen_profile(freeze, hardware_profile, engine):
    """Reject an incomplete routing declaration before starting a simulator."""
    profile(hardware_profile, engine)
    if (freeze.get('hardware_profile', LEGACY), freeze.get('engine', 0)) != (hardware_profile, engine):
        raise ValueError('hardware profile/engine differs from pre-execution freeze')
    if hardware_profile == 'flex-v3':
        expected = ([engine*4+2, engine*4, 5-engine*4, engine*4+3], 4)
        if (freeze.get('pin_mapping'), freeze.get('writable_mask')) != expected:
            raise ValueError('pin routing differs from pre-execution freeze')


def main():
    global BASE
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--plan', type=Path, default=HERE/'plan.json')
    parser.add_argument('--frozen-plan', type=Path, required=True,
                        help='pre-execution receipt containing plan_sha256')
    parser.add_argument('--artifacts', type=Path, default=BASE)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--guest', type=Path, required=True)
    parser.add_argument('--timeout', type=int, default=180)
    parser.add_argument('--jobs', type=int, choices=[1,2,3], default=1)
    parser.add_argument('--variant', choices=['old','race_fix','complete_fix'])
    parser.add_argument('--case', dest='case_id')
    parser.add_argument('--hardware-profile',choices=PROFILES,default=LEGACY)
    parser.add_argument('--engine',type=int,default=0)
    args = parser.parse_args()
    profile(args.hardware_profile,args.engine)
    BASE = args.artifacts.resolve()
    plan = json.loads(args.plan.read_text())
    freeze = json.loads(args.frozen_plan.read_text())
    if freeze.get('plan_sha256') != sha(args.plan):
        raise ValueError('plan does not match its pre-execution frozen receipt')
    if freeze.get('execution_authorized') is not True:
        raise ValueError('frozen receipt must explicitly authorize DUT execution')
    validate_frozen_profile(freeze, args.hardware_profile, args.engine)
    cases = plan['cases']
    if args.case_id:
        cases = [c for c in cases if c['id'] == args.case_id]
        if len(cases) != 1:
            raise ValueError('case not uniquely present in frozen plan')
    variants = [args.variant] if args.variant else ['old', 'race_fix', 'complete_fix']
    output = args.output.resolve(); output.mkdir(parents=True, exist_ok=False)
    shutil.copy2(args.plan, output/'plan.json')
    shutil.copy2(args.frozen_plan, output/'plan-freeze.json')
    manifest = source_manifest(args.hardware_profile,args.engine)
    save(output/'source-manifest.json', manifest)
    for name in manifest:
        dest = output/'sources'/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT/name, dest)
    save(output/'input-binaries.json', dict(
        artifact_directory=str(BASE), kernel_sha256=sha(BASE/'kernel-artifacts/Image'),
        fixture_sha256=sha(args.fixture), guest_sha256=sha(args.guest),
        regmap_sha256=sha(BASE/'kernel-artifacts/regmap-i2c.ko'),
        driver_modules={variant: {p.name: sha(p) for p in sorted(
            (BASE/'driver-modules'/variant).glob('*.ko'))} for variant in variants}))
    results = []
    expected_count = len(variants)*len(cases)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(case_run, output, variant, spec, args.fixture.resolve(),
                                   args.guest.resolve(), args.timeout,args.hardware_profile,args.engine)
                       for spec in cases for variant in variants]
            for future in futures:
                results.append(future.result())
    finally:
        unchanged = all(sha(ROOT/name) == expected for name,expected in manifest.items())
        save(output/'execution-summary.json', dict(hardware_profile=args.hardware_profile,engine=args.engine,**(dict(pin_mapping=[args.engine*4+2,args.engine*4,5-args.engine*4,args.engine*4+3],writable_mask=4) if args.hardware_profile=='flex-v3' else {}),cases=results, sources_unchanged=unchanged,
             status='executed' if len(results)==expected_count and unchanged else 'incomplete'))


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
    main()
