# SPDX-License-Identifier: Apache-2.0
"""Freeze and execute bounded real Linux i2c-dev recovery boots using cached local CPU tools."""
import argparse,hashlib,json,os,re,shutil,subprocess,sys,time
from pathlib import Path
from datetime import datetime,timezone
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[2]
IMAGE='sha256:001a5f02271f00a6b9dc994eac27a76957695e1c2fa6b195137a0df80e32a97e'
FIXTURE_SOURCES = {
    'experiments/stalled_host_linux/kernel_fixture.c',
    'experiments/race_window/kernel_fixture.c',
    'experiments/stalled_host_linux/Kbuild',
    'experiments/linux_integration/guest_protocol.h',
}
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):Path(path).write_text(json.dumps(value,indent=2)+'\n')
def read(path):return json.loads(Path(path).read_text())
def require(condition, message):
    if not condition:
        raise ValueError(message)
def runtime_identity(value):
    require(isinstance(value, str) and re.fullmatch(r'sha256:[0-9a-f]{64}', value),
            'immutable runtime identity required')
def sources():
    paths=[*list((ROOT/'experiments/application_recovery_paths').glob('*'))]
    paths += [ROOT/name for name in ['tools/check_race_window_dependencies.py','experiments/release_integration/run.py','experiments/release_integration/source_cache.py','experiments/stalled_host_linux/kernel_fixture.c','experiments/stalled_host_linux/Kbuild','experiments/stalled_host_linux/build_fixture.py','experiments/stalled_host/flex_program.py','experiments/stalled_host/audit.py','experiments/stalled_host/audit_host.py','experiments/linux_integration/guest_protocol.h','experiments/linux_integration/kernel_fixture.c','experiments/race_window/kernel_fixture.c','experiments/race_window/Kbuild','experiments/linux_integration/prepare_guest.py','experiments/short_pulse_linux/guest.c','tools/protocol_program.py','tools/hardware_profile.py','src/flex_top.v','src/flex_core.v','src/flex_loader.v','LICENSE','NOTICE','experiments/robust_trigger/LICENSE.GPL-2.0']]
    return {str(p.relative_to(ROOT)):sha(p) for p in paths if p.is_file() and p.suffix!='.pyc'}
def prepare(args):
    runtime_identity(args.runtime_image)
    receipt=read(args.fixture.parent/'fixture-build.json')
    require(isinstance(receipt, dict), 'fixture build receipt must be an object')
    require(type(receipt.get('exit_code')) is int and receipt['exit_code']==0,
            'fixture build did not succeed')
    require(receipt.get('fixture_sha256')==sha(args.fixture), 'fixture build/module differ')
    require(receipt.get('kernel_image_sha256')==sha(args.artifacts/'kernel-artifacts/Image'),
            'fixture build/kernel Image differ')
    require(receipt.get('kernel_config_sha256')==sha(args.artifacts/'kernel-artifacts/config'),
            'fixture build/kernel configuration differ')
    fixture_sources=receipt.get('sources')
    require(isinstance(fixture_sources, dict) and set(fixture_sources)==FIXTURE_SOURCES,
            'fixture build source set differs')
    for name,digest in fixture_sources.items():
        require(sha(ROOT/name)==digest, 'fixture build source differs: '+name)
    require((args.fixture.parent/'fixture-build.log').is_file(), 'fixture build log missing')
    manifest=sources()
    plan=read(ROOT/'experiments/application_recovery_paths/plan.json')
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    for name,digest in manifest.items():
        destination=out/'source'/name;destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,destination)
        require(sha(destination)==digest, 'copied source differs: '+name)
    (out/'binaries').mkdir();shutil.copy2(args.fixture,out/'binaries/kernel_fixture.ko')
    require(sha(out/'binaries/kernel_fixture.ko')==receipt['fixture_sha256'],
            'copied fixture differs')
    (out/'dependency').mkdir();shutil.copy2(args.fixture.parent/'fixture-build.json',out/'dependency/fixture-build.json');shutil.copy2(args.fixture.parent/'fixture-build.log',out/'dependency/fixture-build.log')
    shutil.copy2(args.artifacts/'kernel-artifacts/config',out/'dependency/kernel.config')
    require(sources()==manifest, 'sources changed during preparation')
    require(read(out/'dependency/fixture-build.json')==receipt, 'fixture receipt changed during preparation')
    require(sha(args.artifacts/'kernel-artifacts/Image')==receipt['kernel_image_sha256'],
            'kernel Image changed during preparation')
    require(sha(out/'dependency/kernel.config')==receipt['kernel_config_sha256'],
            'copied kernel configuration differs')
    freeze=dict(schema='application-recovery-paths-freeze-v1',phase=args.phase,frozen_at_utc=datetime.now(timezone.utc).isoformat(),source_manifest=manifest,
        image=args.runtime_image,kernel_sha256=receipt['kernel_image_sha256'],kernel_config_sha256=receipt['kernel_config_sha256'],fixture_sha256=receipt['fixture_sha256'],
        source_parent_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        source_identity_note='Exact measured files bound by source_manifest, not commit alone.',
        plan=plan,network='none',runtime_mode='cached previously qualified local ARM64 CPU image; no fresh dependency build')
    save(out/'freeze.json',freeze);print(json.dumps(freeze,indent=2))
def initramfs(case,guest,fixture):
    from experiments.linux_integration.prepare_guest import rootfs,make_initramfs
    directory=case/'rootfs';rootfs(directory)
    shutil.copy2(guest,directory/'guest');shutil.copy2(fixture,directory/'kernel_fixture.ko')
    (directory/'init').write_text('''#!/bin/sh
export PATH=/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
echo STALLED_LINUX_BEGIN
uname -a
insmod /kernel_fixture.ko || poweroff -f
/guest
status=$?
echo STALLED_LINUX_GUEST_EXIT=$status
poweroff -f
''');(directory/'init').chmod(0o755)
    make_initramfs(directory,case/'initramfs.cpio.gz')
def execute(args):
    out=args.output.resolve();freeze=read(out/'freeze.json')
    require(isinstance(freeze, dict) and freeze.get('schema')=='application-recovery-paths-freeze-v1',
            'invalid freeze schema')
    runtime_identity(freeze.get('image'))
    require(sources()==freeze.get('source_manifest'), 'source differs from freeze')
    for name,digest in freeze['source_manifest'].items():
        require(sha(out/'source'/name)==digest, 'captured source differs from freeze: '+name)
    require(os.environ.get('STALLED_RUNTIME_ID')==freeze['image'], 'runtime invocation identity not bound')
    require(sha(args.artifacts/'kernel-artifacts/Image')==freeze.get('kernel_sha256'),
            'kernel Image differs from freeze')
    require(sha(args.artifacts/'kernel-artifacts/config')==freeze.get('kernel_config_sha256'),
            'kernel configuration differs from freeze')
    require(sha(out/'binaries/kernel_fixture.ko')==freeze.get('fixture_sha256'),
            'fixture differs from freeze')
    require(freeze.get('plan')==read(ROOT/'experiments/application_recovery_paths/plan.json'),
            'plan differs from freeze')
    command=['gcc','-static','-O2','-Wall','-Wextra','-Werror','-Wno-unused-function',str(ROOT/'experiments/application_recovery_paths/guest.c'),'-o',str(out/'binaries/guest')]
    r=subprocess.run(command,text=True,capture_output=True);(out/'guest-build.log').write_text(r.stdout+r.stderr)
    save(out/'guest-build.json',dict(command=command,exit_code=r.returncode,guest_sha256=sha(out/'binaries/guest') if r.returncode==0 else None,gcc_version=subprocess.check_output(['gcc','--version'],text=True)))
    if r.returncode:raise RuntimeError('guest build failed')
    control_command=command[:-2]+['-DREPLAY_OLD_PAYLOAD','-o',str(out/'binaries/guest-stale')]
    r=subprocess.run(control_command,text=True,capture_output=True)
    (out/'guest-control-build.log').write_text(r.stdout+r.stderr)
    save(out/'guest-control-build.json',dict(command=control_command,exit_code=r.returncode,guest_sha256=sha(out/'binaries/guest-stale') if r.returncode==0 else None))
    if r.returncode:raise RuntimeError('negative-control guest build failed')
    results=[]
    for spec in freeze['plan']['cases']:
        case=out/spec['id'];case.mkdir();wire=case/'wire';wire.mkdir();initramfs(case,out/('binaries/guest-stale' if spec.get('guest_replays_old_payload') else 'binaries/guest'),out/'binaries/kernel_fixture.ko')
        sock=Path('/tmp')/('stalled-linux-'+str(os.getpid())+'-'+spec['id']+'.sock')
        make=case/'Makefile';make.write_text('\n'.join(['SIM = icarus','TOPLEVEL_LANG = verilog','TOPLEVEL = tb','COCOTB_TEST_MODULES = experiments.application_recovery_paths.bench','VERILOG_SOURCES = '+' '.join(str(ROOT/name) for name in ['src/flex_top.v','src/flex_core.v','src/flex_loader.v','experiments/application_recovery_paths/tb.v']),'COMPILE_ARGS += -g2012','include $(shell cocotb-config --makefiles)/Makefile.sim','']))
        env=dict(os.environ)
        for key in ('COCOTB_TESTCASE','TESTCASE','COCOTB_TEST_FILTER','GATES','VERILOG_SOURCES','SIM_BUILD','COCOTB_RESULTS_FILE','COCOTB_TEST_MODULES','MODULE','TOPLEVEL','SIM','PYTHONOPTIMIZE'):env.pop(key,None)
        env.update(PYTHONPATH=str(ROOT),PYTHONDONTWRITEBYTECODE='1',LINUX_OUTPUT=str(wire),LINUX_BRIDGE_SOCKET=str(sock),SHR_CASE=spec['id'],SHR_PLAN=str(ROOT/'experiments/application_recovery_paths/plan.json'),COCOTB_RANDOM_SEED='20261010')
        simcmd=['make','-C',str(case),'-f',str(make),'sim','PYTHON='+sys.executable,'COCOTB_RESULTS_FILE='+str(case/'results.xml'),'SIM_BUILD='+str(case/'sim_build'),'CMD=/opt/oss-cad-suite/bin/iverilog','ICARUS_BIN_DIR=/opt/reviewer/icarus-bin']
        qcmd=['qemu-system-aarch64','-machine','virt','-cpu','cortex-a57','-smp','2','-m','256','-display','none','-serial','stdio','-monitor','none','-no-reboot','-nic','none','-kernel',str(args.artifacts/'kernel-artifacts/Image'),'-initrd',str(case/'initramfs.cpio.gz'),'-append','console=ttyAMA0 rdinit=/init panic=1','-device','virtio-serial-device','-chardev','socket,id=bridge,path='+str(sock),'-device','virtserialport,chardev=bridge,name=protocol,nr=1']
        save(case/'commands.json',dict(simulator=simcmd,qemu=qcmd));start=time.monotonic();qemu=None;failure=None
        with (case/'simulation.log').open('w') as slog,(case/'console.log').open('w') as qlog:
            sim=subprocess.Popen(simcmd,env=env,stdout=slog,stderr=subprocess.STDOUT)
            try:
                limit=time.monotonic()+60
                while not(sock.exists() and (wire/'socket-ready.json').exists()):
                    if sim.poll() is not None or time.monotonic()>limit:raise RuntimeError('RTL bridge did not start')
                    time.sleep(.1)
                qemu=subprocess.Popen(qcmd,stdout=qlog,stderr=subprocess.STDOUT);limit=time.monotonic()+args.timeout
                while qemu.poll() is None:
                    if sim.poll() not in (None,0):raise RuntimeError('RTL bridge failed')
                    if time.monotonic()>limit:raise RuntimeError('QEMU wallclock infrastructure limit')
                    time.sleep(.1)
                sim.wait(timeout=args.timeout)
            except Exception as error:failure=repr(error)
            finally:
                for p in (qemu,sim):
                    if p is not None and p.poll() is None:
                        p.terminate()
                        try:p.wait(timeout=5)
                        except subprocess.TimeoutExpired:p.kill();p.wait()
        if sock.exists():sock.unlink()
        tests=list(ET.parse(case/'results.xml').iter('testcase')) if (case/'results.xml').exists() else []
        passed=len(tests)==2 and {x.get('name') for x in tests}=={'linux_kernel_bridge','isolated_uart_reference'} and not any(x.find(tag) is not None for x in tests for tag in ('failure','error','skipped'))
        receipt=dict(case=spec['id'],elapsed_seconds=time.monotonic()-start,simulator_exit=sim.returncode,qemu_exit=qemu.returncode if qemu else None,infrastructure_error=failure,simulator_passed=passed,initramfs_sha256=sha(case/'initramfs.cpio.gz'))
        save(case/'execution.json',receipt);results.append(receipt);print(json.dumps(receipt),flush=True)
        if failure or not passed or receipt['qemu_exit']!=0 or sim.returncode!=0:break
    unchanged=sources()==freeze['source_manifest'];save(out/'execution.json',dict(cases=results,sources_unchanged=unchanged))
    if len(results)!=len(freeze['plan']['cases']) or not all(r['simulator_passed'] and r['qemu_exit']==0 and not r['infrastructure_error'] for r in results) or not unchanged:raise RuntimeError('incomplete Linux matrix')

def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='command',required=True)
    a=s.add_parser('prepare');a.add_argument('--output',type=Path,required=True);a.add_argument('--artifacts',type=Path,required=True);a.add_argument('--fixture',type=Path,required=True);a.add_argument('--phase',choices=['engineering','measured'],required=True);a.add_argument('--runtime-image',default=IMAGE)
    a=s.add_parser('run');a.add_argument('--output',type=Path,required=True);a.add_argument('--artifacts',type=Path,required=True);a.add_argument('--timeout',type=int,default=300)
    args=p.parse_args();prepare(args) if args.command=='prepare' else execute(args)
if __name__=='__main__':main()
