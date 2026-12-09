#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Connect an unchanged Linux IIO driver/application to public RTL SPI pins."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.linux_integration.prepare_guest import rootfs, make_initramfs
from experiments.max31855.run import RTL_HASHES, BASELINE
from experiments.max31855_linux.bridge import SensorBridge


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True)+'\n')


def execute(command, log):
    with Path(log).open('x') as stream:
        subprocess.run(list(map(str, command)), stdout=stream,
                       stderr=subprocess.STDOUT, check=True)


def prepare(out, kernel):
    module = out/'module'
    module.mkdir()
    for name in ['kernel_fixture.c', 'guest_protocol.h', 'Kbuild']:
        shutil.copy2(ROOT/'experiments/max31855_linux'/name, module/name)
    execute(['make', '-C', '/kernel-work/build', 'ARCH=arm64', 'M='+str(module),
             '-j4', 'modules'], out/'fixture-build.log')
    binaries = out/'binaries'
    binaries.mkdir()
    shutil.copy2(module/'kernel_fixture.ko', binaries/'kernel_fixture.ko')
    execute(['gcc', '-static', '-O2', '-Wall', '-Wextra', '-I'+str(kernel/'include'),
             str(ROOT/'experiments/max31855_linux/guest.c'), '-o', str(binaries/'guest')],
            out/'guest-build.log')
    for name in ['Image', 'config', 'iio_generic_buffer']:
        shutil.copy2(kernel/'binaries'/name, binaries/name)
    save(out/'binary-manifest.json', {p.name: sha(p) for p in binaries.iterdir()})
    shutil.copy2(kernel/'kernel-build.json', out/'kernel-build.json')
    shutil.copytree(kernel/'upstream', out/'upstream')
    return binaries


def one(case, profile, binaries, iverilog, vvp):
    case.mkdir()
    fs = case/'rootfs'
    rootfs(fs)
    for name in ['guest', 'kernel_fixture.ko', 'iio_generic_buffer']:
        shutil.copy2(binaries/name, fs/name)
    (fs/'init').write_text('''#!/bin/sh
export PATH=/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
echo MAX31855_LINUX_BEGIN
uname -a
insmod /kernel_fixture.ko || { echo FIXTURE_LOAD_FAILED; poweroff -f; }
/guest
echo GUEST_EXIT=$?
echo MAX31855_LINUX_END
poweroff -f
''')
    (fs/'init').chmod(0o755)
    make_initramfs(fs, case/'initramfs.cpio.gz')
    bridge = SensorBridge(case/'wire', ROOT, iverilog, vvp, int(profile['raw_word'], 16))
    commands = []
    started = time.monotonic()
    error = None
    qemu = None
    proof = None
    try:
        with tempfile.TemporaryDirectory(prefix='max31855-') as tmp:
            address = str(Path(tmp)/'bridge.sock')
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(address)
                server.listen(1)
                server.settimeout(60)
                cmd = ['/usr/bin/qemu-system-aarch64', '-machine', 'virt', '-cpu', 'cortex-a57',
                       '-smp', '2', '-m', '256', '-display', 'none', '-serial', 'stdio',
                       '-monitor', 'none', '-no-reboot', '-nic', 'none', '-kernel', str(binaries/'Image'),
                       '-initrd', str(case/'initramfs.cpio.gz'), '-append', 'console=ttyAMA0 rdinit=/init panic=1',
                       '-device', 'virtio-serial-device', '-chardev', 'socket,id=bridge,path='+address,
                       '-device', 'virtserialport,chardev=bridge,name=protocol,nr=1']
                save(case/'qemu-command.json', cmd)
                with (case/'console.log').open('x') as console:
                    qemu = subprocess.Popen(cmd, stdout=console, stderr=subprocess.STDOUT)
                    connection, _ = server.accept()
                    with connection:
                        connection.settimeout(60)
                        stream = connection.makefile('rb')
                        while True:
                            line = stream.readline(128)
                            if not line:
                                break
                            fields = line.decode('ascii').strip().split()
                            assert len(fields) == 3 and fields[0] == 'SPI', repr(line)
                            seq, length = map(int, fields[1:])
                            assert seq == len(commands)+1 and length == 4, fields
                            data = bridge.transfer(length)
                            reply = f'DATA {seq} 0 {data.hex()}\n'
                            commands.append(dict(id=seq, length=length, received=data.hex(), status=0))
                            connection.sendall(reply.encode('ascii'))
                    qemu.wait(timeout=30)
                    if qemu.returncode != 0:
                        raise RuntimeError('QEMU exit '+str(qemu.returncode))
    except Exception as exc:
        error = repr(exc)
    finally:
        if qemu is not None and qemu.poll() is None:
            qemu.terminate()
            try:
                qemu.wait(timeout=5)
            except subprocess.TimeoutExpired:
                qemu.kill()
                qemu.wait()
        try:
            proof = bridge.close()
        except Exception as exc:
            error = (error or '')+'; bridge audit: '+repr(exc)
        save(case/'transfers.json', commands)
        save(case/'execution.json', dict(profile=profile, elapsed_seconds=time.monotonic()-started,
              qemu_exit=None if qemu is None else qemu.returncode, error=error,
              initramfs_sha256=sha(case/'initramfs.cpio.gz'), kernel_sha256=sha(binaries/'Image'),
              fixture_sha256=sha(binaries/'kernel_fixture.ko'), guest_sha256=sha(binaries/'guest'),
              utility_sha256=sha(binaries/'iio_generic_buffer'), bridge_proof=proof))
    if error:
        raise RuntimeError(str(case)+': '+error)
    console = (case/'console.log').read_text()
    assert 'GUEST_EXIT=0' in console, 'guest experiment failed: '+str(case/'console.log')
    return dict(profile=profile['name'], transfers=len(commands), execution_sha256=sha(case/'execution.json'))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--kernel', type=Path, required=True)
    p.add_argument('--profile', help='one profile for development; omit for all eight')
    p.add_argument('--iverilog', default='/opt/oss-cad-suite/bin/iverilog')
    p.add_argument('--vvp', default='/opt/oss-cad-suite/bin/vvp')
    args = p.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    assert all(sha(ROOT/n) == h for n, h in RTL_HASHES.items()), 'frozen RTL differs'
    plan = ROOT/'experiments/max31855_linux/plan.md'
    assert sha(plan) == (plan.with_suffix('.sha256')).read_text().split()[0], 'plan changed'
    paths = set(RTL_HASHES)
    for folder in ['experiments/max31855', 'experiments/max31855_linux']:
        paths.update(str(x.relative_to(ROOT)) for x in (ROOT/folder).iterdir() if x.is_file())
    paths.update(['tools/protocol_program.py', 'tools/hardware_profile.py', 'tools/uart_program.py',
                  'experiments/linux_integration/prepare_guest.py', 'LICENSE', 'NOTICE'])
    for name in sorted(paths):
        dest = out/'source'/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT/name, dest)
    save(out/'source-manifest.json', {n: sha(out/'source'/n) for n in sorted(paths)})
    report = dict(status='running', baseline=BASELINE, cases=[], plan_sha256=sha(plan),
                  qualification=args.profile is None, time_scope='RTL advances only during explicit bus cycles; wall time and guest time are separate')
    try:
        binaries = prepare(out, args.kernel.resolve())
        profiles = json.loads((ROOT/'experiments/max31855/profiles.json').read_text())
        if args.profile:
            profiles = [x for x in profiles if x['name'] == args.profile]
            assert profiles, 'unknown profile'
        for profile in profiles:
            print('Running '+profile['name'], flush=True)
            report['cases'].append(one(out/profile['name'], profile, binaries, args.iverilog, args.vvp))
        report['status'] = 'executed; requires independent result audit'
    except Exception as exc:
        report.update(status='failed', error=repr(exc))
        raise
    finally:
        report['source_unchanged'] = all(sha(ROOT/n) == sha(out/'source'/n) for n in paths)
        if not report['source_unchanged']:
            report.update(status='failed', error='experiment sources changed during execution')
        save(out/'report.json', report)
    assert report['source_unchanged'], report['error']


if __name__ == '__main__':
    main()
