#!/usr/bin/env python3
"""Run the complete Linux acquisition path with an explicit sequence-arm barrier."""
import argparse
import json
import os
from pathlib import Path
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.identity_regression.run import RTL, sha, save, need
from experiments.application_sensor_paths.audit import BINARIES
from experiments.reply_sequence.linux.run import IMAGE, UTILITY_SOURCES


RUNTIME_SOURCES = ('tools/build_buscraft40_runtime.py', 'tools/package_buscraft40.py')


def capture_runtime(receipt, out, endpoint):
    """Retain the portable build record before checking its live local image."""
    from tools.build_buscraft40_runtime import RECIPES, verify_receipt
    receipt = Path(receipt)
    need(receipt.is_file() and not receipt.is_symlink(), 'runtime receipt must be a regular file')
    receipt = receipt.resolve()
    target = Path(out)/'runtime-build'
    target.mkdir()
    files = {'runtime.json': receipt}
    for name in ('reviewer.iid', 'linux.iid', 'reviewer-build.log', 'linux-build.log'):
        files[name] = receipt.parent/name
    for name in RECIPES:
        files['recipes/'+name] = receipt.parent/'recipes'/name
    if (receipt.parent/'progress.json').exists():
        files['progress.json'] = receipt.parent/'progress.json'
    for name, source in files.items():
        need(source.is_file() and not source.is_symlink(), 'runtime bundle file missing or not regular: '+name)
        destination = target/name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    image = verify_receipt(target/'runtime.json', endpoint, live=True)
    binding = dict(schema='buscraft-acquisition-runtime-v1', mode='fresh-receipt',
                   receipt='runtime-build/runtime.json', receipt_sha256=sha(target/'runtime.json'),
                   files={name: sha(target/name) for name in sorted(files)},
                   verifier_sources={name: sha(ROOT/name) for name in RUNTIME_SOURCES})
    return image, binding


def container_command(docker, snapshot, out, runtime):
    return docker+['run', '--rm', '--pull', 'never', '--network', 'none', '--platform', 'linux/arm64',
        '--cpus', '2', '--memory', '3g', '--mount', f'type=bind,source={snapshot},target=/work,readonly',
        '--mount', f'type=bind,source={out},target=/out', '--workdir', '/work', '--env', 'PYTHONDONTWRITEBYTECODE=1',
        '--entrypoint', 'python3', runtime, '-B', '/work/experiments/reply_sequence_acquisition/run.py',
        '--inside', '--output', '/out']


def one(case, binaries, extra, *, no_advance=False, omit_arm=False):
    from experiments.linux_integration.prepare_guest import rootfs, make_initramfs
    from experiments.reply_sequence_acquisition.bridge import make_bridge
    case.mkdir()
    fs = case/'rootfs'
    rootfs(fs)
    for name in ('guest', 'kernel_fixture.ko', 'iio_generic_buffer'):
        shutil.copy2(binaries/name, fs/name)
    (fs/'init').write_text('''#!/bin/sh
export PATH=/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
echo MAX31855_LINUX_BEGIN
uname -a
insmod /kernel_fixture.ko || { echo FIXTURE_LOAD_FAILED; poweroff -f; }
BUSCRAFT_EXTRA_READS=%d /guest
echo GUEST_EXIT=$?
echo MAX31855_LINUX_END
poweroff -f
''' % extra)
    (fs/'init').chmod(0o755)
    make_initramfs(fs, case/'initramfs.cpio.gz')
    bridge = make_bridge(case/'wire', ROOT, no_advance=no_advance, omit_arm=omit_arm)
    transfers, handshakes = [], []
    started = time.monotonic()
    error = qemu = proof = None
    sockets = []
    try:
        with tempfile.TemporaryDirectory(prefix='acquisition-') as tmp:
            servers = {}
            for name in ('spi', 'arm'):
                server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                server.bind(str(Path(tmp)/(name+'.sock')))
                server.listen(1)
                server.settimeout(60)
                servers[name] = server
                sockets.append(server)
            cmd = ['/usr/bin/qemu-system-aarch64', '-machine', 'virt', '-cpu', 'cortex-a57',
                   '-smp', '2', '-m', '256', '-display', 'none', '-serial', 'stdio',
                   '-monitor', 'none', '-no-reboot', '-nic', 'none', '-kernel', str(binaries/'Image'),
                   '-initrd', str(case/'initramfs.cpio.gz'), '-append', 'console=ttyAMA0 rdinit=/init panic=1',
                   '-device', 'virtio-serial-device']
            for nr, name in enumerate(('spi', 'arm'), 1):
                cmd += ['-chardev', 'socket,id='+name+',path='+str(Path(tmp)/(name+'.sock')),
                        '-device', 'virtserialport,chardev='+name+',name='+name+',nr='+str(nr)]
            save(case/'qemu-command.json', cmd)
            with (case/'console.log').open('x') as console:
                qemu = subprocess.Popen(cmd, stdout=console, stderr=subprocess.STDOUT)
                active = {}
                pending = {}
                for name, server in servers.items():
                    connection, _ = server.accept()
                    connection.settimeout(60)
                    sockets.append(connection)
                    active[connection] = name
                    pending[connection] = b''
                while active:
                    ready, _, _ = select.select(list(active), [], [], 60)
                    need(bool(ready), 'guest channel timeout')
                    for connection in ready:
                        data = connection.recv(128)
                        if not data:
                            need(not pending[connection], 'unterminated guest request')
                            del active[connection]
                            continue
                        pending[connection] += data
                        need(len(pending[connection]) <= 128, 'oversized guest request')
                        while b'\n' in pending[connection]:
                            line, pending[connection] = pending[connection].split(b'\n', 1)
                            text = line.decode('ascii')
                            if active[connection] == 'spi':
                                match = re.fullmatch(r'SPI ([1-9][0-9]*) 4', text)
                                need(match is not None, 'invalid SPI request: '+repr(line))
                                seq = int(match[1])
                                need(seq == len(transfers)+1, 'SPI sequence mismatch')
                                data = bridge.transfer(4)
                                transfers.append(dict(id=seq, length=4, received=data.hex(), status=0))
                                connection.sendall(f'DATA {seq} 0 {data.hex()}\n'.encode('ascii'))
                            else:
                                match = re.fullmatch(r'ARM ([1-9][0-9]*) 0', text)
                                need(match is not None, 'invalid ARM request: '+repr(line))
                                completed = int(match[1])
                                need(not handshakes and completed == len(transfers) == 5+extra,
                                     'ARM must follow all original and additional diagnostics exactly once')
                                bridge.arm(completed)
                                reply = f'ARMED {completed} 0'
                                entry = bridge.arms[-1]
                                handshakes.append(dict(request=text, response=reply, completed_reads=completed,
                                                       start_ns=entry['start_ns'], end_ns=entry['end_ns']))
                                connection.sendall((reply+'\n').encode('ascii'))
                qemu.wait(timeout=30)
                need(qemu.returncode == 0, 'QEMU exit '+str(qemu.returncode))
    except Exception as exc:
        error = repr(exc)
    finally:
        for connection in sockets:
            connection.close()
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
            error = (error or '')+'; bridge: '+repr(exc)
        save(case/'transfers.json', transfers)
        save(case/'arm-handshake.json', handshakes)
        save(case/'execution.json', dict(extra_diagnostic_reads=extra, no_advance=no_advance, omit_arm=omit_arm,
             elapsed_seconds=time.monotonic()-started, qemu_exit=None if qemu is None else qemu.returncode,
             error=error, initramfs_sha256=sha(case/'initramfs.cpio.gz'), kernel_sha256=sha(binaries/'Image'),
             fixture_sha256=sha(binaries/'kernel_fixture.ko'), guest_sha256=sha(binaries/'guest'),
             utility_sha256=sha(binaries/'iio_generic_buffer'), bridge_proof=proof))
    if error:
        raise RuntimeError(str(case)+': '+error)
    need('GUEST_EXIT=0' in (case/'console.log').read_text(), 'guest failed: '+str(case/'console.log'))
    return dict(name=case.name, extra_diagnostic_reads=extra, transfers=len(transfers),
                execution_sha256=sha(case/'execution.json'))


def observer_controls(out):
    from experiments.reply_sequence_acquisition.audit import audit
    results = []
    source = out/'extra-0'
    for name, expected in (('missing-arm-record', 'one_explicit_arm'),
                           ('deleted-diagnostic-transfer', 'socket_bytes'),
                           ('hidden-acquisition-command', 'no_acquisition_host_writes')):
        folder = out/'observer-controls'/name
        (folder/'wire').mkdir(parents=True)
        for path in source.iterdir():
            if path.is_file() and path.suffix in ('.json', '.log'):
                shutil.copyfile(path, folder/path.name)
        for path in (source/'wire').iterdir():
            if path.is_file() and path.suffix in ('.json', '.csv'):
                shutil.copyfile(path, folder/'wire'/path.name)
        if name == 'missing-arm-record':
            save(folder/'arm-handshake.json', [])
        elif name == 'deleted-diagnostic-transfer':
            path = folder/'transfers.json'
            save(path, json.loads(path.read_text())[1:])
        else:
            path = folder/'wire/trace.csv'
            lines = path.read_text().splitlines()
            boundary = json.loads((folder/'wire/arms.json').read_text())[0]['end_ns']
            for i, line in enumerate(lines[1:], 1):
                fields = line.split(',')
                if int(fields[0]) > boundary+1000:
                    fields[6] = f'{int(fields[6], 16)^8:02x}'
                    lines[i] = ','.join(fields)
                    break
            path.write_text('\n'.join(lines)+'\n')
        result = audit(folder, 0)
        save(folder/'audit.json', result)
        detected = not result['passed'] and expected in result['failure_counts']
        results.append(dict(name=name, detected=detected, expected_failure=expected, audit=result))
        need(detected, 'observer accepted corrupted evidence: '+name)
    return results


def inside(out):
    from experiments.reply_sequence_acquisition.guest import source
    from experiments.reply_sequence_acquisition.audit import audit
    out = Path(out)
    bins = out/'binaries'
    bins.mkdir()
    deps = out/'dependencies'
    report = dict(status='running', cases=[])
    def execute(command, label):
        with (out/(label+'.log')).open('x') as log:
            subprocess.run(list(map(str, command)), stdout=log, stderr=subprocess.STDOUT, check=True)
    try:
        (out/'guest.c').write_text(source((ROOT/'experiments/max31855_linux/guest.c').read_text()))
        guest_cmd = ['gcc', '-static', '-O2', '-Wall', '-Wextra', '-I'+str(deps/'utility/include'),
                     '-I'+str(ROOT/'experiments/max31855_linux'), out/'guest.c', '-o', bins/'guest']
        execute(guest_cmd, 'guest-build')
        utility_cmd = ['gcc', '-static', '-O2', '-Wall', '-Wextra', '-D_GNU_SOURCE',
                       '-I'+str(deps/'utility/include'), deps/'utility/source/iio_max31855_fault_buffer.c',
                       deps/'utility/source/iio_utils.c', '-o', bins/'iio_generic_buffer']
        execute(utility_cmd, 'utility-build')
        for name in BINARIES:
            shutil.copyfile(deps/'binaries'/name, bins/name)
        report['build'] = dict(guest_command=list(map(str, guest_cmd)), utility_command=list(map(str, utility_cmd)),
                              guest_source_sha256=sha(out/'guest.c'),
                              binaries={p.name: sha(p) for p in bins.iterdir()})
        for name, extra, no_advance, omit_arm in (
                ('extra-0', 0, False, False), ('extra-1', 1, False, False), ('extra-7', 7, False, False),
                ('missing-arm-control', 0, False, True), ('no-advance-control', 0, True, False)):
            print('Running '+name, flush=True)
            try:
                record = one(out/name, bins, extra, no_advance=no_advance, omit_arm=omit_arm)
                result = audit(out/name, extra)
                save(out/name/'audit.json', result)
                record['audit'] = result
                if no_advance or omit_arm:
                    expected = {'literal_application_rows', 'kernel_response_bytes', 'socket_bytes',
                                'wire_bit_and_hold', 'wire_word'}
                    if omit_arm:
                        expected |= {'arm_performed', 'public_stop_start_only', 'arm_idle_bus'}
                    else:
                        expected |= {'original_raw_diagnostics'}
                    failures = set(result['failure_counts'])
                    record['expectation_met'] = not result['passed'] and {'literal_application_rows', 'wire_word'} <= failures <= expected
                else:
                    record['expectation_met'] = result['passed']
            except Exception as error:
                record = dict(name=name, expectation_met=False, error=repr(error))
            report['cases'].append(record)
            save(out/'linux-result.json', report)
        need(all(c['expectation_met'] for c in report['cases']), 'Linux acquisition matrix failed; preserve all observations')
        report['observer_controls'] = observer_controls(out)
        report['status'] = 'passed'
    except Exception as error:
        report.update(status='failed', error=repr(error))
        raise
    finally:
        save(out/'linux-result.json', report)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--inside', action='store_true')
    p.add_argument('--dependencies', type=Path, help='qualified cached directory containing binaries/ and utility/')
    p.add_argument('--runtime-receipt', type=Path,
                   help='runtime.json from tools/build_buscraft40_runtime.py; verify copied record and live local image')
    p.add_argument('--docker', default=shutil.which('docker') or '/Applications/Docker.app/Contents/Resources/bin/docker')
    p.add_argument('--socket', type=Path, default=(Path('/var/run/docker.sock') if Path('/var/run/docker.sock').is_socket() else Path.home()/'.docker/run/docker.sock'))
    args = p.parse_args()
    if args.inside:
        return inside(args.output)
    if args.dependencies is None:
        p.error('--dependencies is required for an offline run')
    endpoint = 'unix://'+str(args.socket.expanduser().resolve())
    need(Path(endpoint[7:]).is_socket(), 'local Docker Unix socket required')
    cached = args.dependencies.resolve()
    out = args.output.resolve()
    need(ROOT/'experiments/reply_sequence_acquisition' in out.parents and not out.exists(), 'choose a new acquisition output directory')
    out.mkdir(parents=True)
    snapshot = out/'source'
    report = dict(status='running', runtime=IMAGE if args.runtime_receipt is None else None,
                  network='none', dependency_origin=str(cached),
                  dependency_scope='Cached kernel, kernel fixture and runtime; guest and unchanged specialized application rebuilt locally.',
                  time_scope='RTL advances during explicit simulated transfers and arm only. Guest, wall and RTL time are separate.',
                  frozen_baseline='39baefd6d366a2acd9d109141b951e8599530738')
    if args.runtime_receipt is not None:
        report['runtime_receipt_requested'] = str(args.runtime_receipt.resolve())
    docker = [args.docker, '--host', endpoint]
    env = dict(os.environ)
    for name in ('DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH'):
        env.pop(name, None)
    try:
        runtime = IMAGE
        if args.runtime_receipt is not None:
            runtime, report['runtime_binding'] = capture_runtime(args.runtime_receipt, out, docker[2])
            report['runtime'] = runtime
            report['dependency_scope'] = 'Verified cached kernel and kernel fixture; receipt-qualified fresh runtime; guest and unchanged specialized application rebuilt locally.'
        image = json.loads(subprocess.check_output(docker+['image', 'inspect', runtime], env=env))[0]
        need(image['Id'] == runtime and image['Architecture'] == 'arm64' and image['Os'] == 'linux',
             'local runtime differs')
        save(out/'image-inspect.json', image)
        report['image_inspect_sha256'] = sha(out/'image-inspect.json')
        paths = set(RTL) | {'tools/protocol_program.py', 'tools/hardware_profile.py', 'tools/uart_program.py',
                           'tools/reply_sequence.py', 'demo/asic-bringup/clock_profiles.py',
                           'experiments/identity_regression/run.py', 'LICENSE', 'NOTICE'}
        paths.update(RUNTIME_SOURCES)
        for folder in ('experiments/reply_sequence_acquisition', 'experiments/reply_sequence',
                       'experiments/reply_sequence/linux', 'experiments/max31855', 'experiments/max31855_linux',
                       'experiments/application_sensor_paths', 'experiments/max31855_clock40',
                       'experiments/max31855_fault_display', 'experiments/linux_integration'):
            paths.update(str(x.relative_to(ROOT)) for x in (ROOT/folder).iterdir() if x.is_file())
        for name in sorted(paths):
            target = snapshot/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/name, target)
        report['source_hashes'] = {n: sha(snapshot/n) for n in sorted(paths)}
        need(all(report['source_hashes'][n] == h for n, h in RTL.items()), 'qualified production RTL differs')
        if args.runtime_receipt is not None:
            need(all(report['source_hashes'][n] == h for n, h in report['runtime_binding']['verifier_sources'].items()),
                 'runtime verifier changed during capture')
        report['plan_sha256'] = sha(snapshot/'experiments/reply_sequence_acquisition/PLAN.md')
        deps = out/'dependencies'
        (deps/'binaries').mkdir(parents=True)
        for name, digest in BINARIES.items():
            need(sha(cached/'binaries'/name) == digest, 'cached kernel dependency differs: '+name)
            shutil.copyfile(cached/'binaries'/name, deps/'binaries'/name)
        shutil.copytree(cached/'utility', deps/'utility')
        receipt = json.loads((deps/'utility/build.json').read_text())
        need(receipt['source_hashes'] == UTILITY_SOURCES, 'qualified application source manifest differs')
        need(all(sha(deps/'utility'/n) == h for n, h in UTILITY_SOURCES.items()), 'cached application source differs')
        report['dependency_hashes'] = {str(x.relative_to(deps)): sha(x) for x in deps.rglob('*') if x.is_file()}
        command = container_command(docker, snapshot, out, runtime)
        report['command'] = command
        save(out/'launch.json', report)
        with (out/'container.log').open('x') as log:
            result = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=1200)
        report['exit_code'] = result.returncode
        need(result.returncode == 0, 'acquisition container failed; raw attempt retained')
        need(all(sha(snapshot/n) == h for n, h in report['source_hashes'].items()), 'source snapshot changed')
        report['status'] = 'passed'
    except Exception as error:
        report.update(status='failed', error=repr(error))
        raise
    finally:
        save(out/'launch.json', report)
    from experiments.reply_sequence_acquisition.verify import verify
    verify(out)
    print(json.dumps(dict(status=report['status'], output=str(out))))


if __name__ == '__main__':
    main()
