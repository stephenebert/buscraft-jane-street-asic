# SPDX-License-Identifier: Apache-2.0
"""Offline Mac host transport for a fresh, stock Linux w1 search."""
from pathlib import Path
import os
import re
import select
import subprocess
import uuid

BOOT = Path(__file__).resolve().parent / 'boot'
IMAGE = 'sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02'


def _launch(console, name):
    return [
        'docker', 'run', '--rm', '--init', '-i', '--pull', 'never',
        '--network', 'none', '--platform', 'linux/arm64', '--cpus', '1',
        '--memory', '512m', '--name', name,
        '-v', f'{BOOT}:/boot-files:ro', '-v', f'{console}:/linux-console.log',
        '--entrypoint', 'qemu-system-aarch64', IMAGE,
        '-machine', 'virt', '-cpu', 'cortex-a57', '-smp', '1',
        '-accel', 'tcg,thread=single', '-m', '256M', '-display', 'none',
        '-nodefaults', '-no-reboot', '-serial', 'file:/linux-console.log',
        '-monitor', 'none', '-nic', 'none', '-kernel', '/boot-files/Image',
        '-initrd', '/boot-files/guest.cpio.gz',
        '-append', 'console=ttyAMA0 rdinit=/init panic=1 wire.search_count=1',
        '-device', 'virtio-serial-device', '-chardev', 'stdio,id=wire,signal=off',
        '-device', 'virtserialport,chardev=wire,name=buscraft.w1',
    ]


def _inventory(log):
    """Require a complete search, then use the Linux sysfs names verbatim."""
    match = re.fullmatch(
        r'^W1 search 0\nW1 attempts 1\nW1 max_slave_count (\d+)\n'
        r'W1 slave_count (\d+)\nW1 slaves begin\n'
        r'(not found\.\n|(?:[0-9a-f]{2}-[0-9a-f]{12}\n)+)W1 slaves end\n',
        log, re.MULTILINE)
    if not match or int(match[1]) <= 1:
        raise RuntimeError('Incomplete Linux discovery\n' + log[-1000:])
    names = [] if match[3] == 'not found.\n' else match[3].splitlines()
    if len(names) != int(match[2]) or len(set(names)) != len(names):
        raise RuntimeError('Inconsistent Linux sysfs inventory')
    return names


def scan(exchange, outdir):
    """Boot once, perform one search, return family 28 sysfs names in discovery order.

    exchange(op) is synchronous. 'R' requests reset (0 for presence),
    '0' and '1' request touch_bit. Return the sampled bit as the integer
    0 or 1. The callback is never given the search state or expected IDs.
    """
    out = Path(outdir).resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    console = out / 'linux-console.log'
    console.write_bytes(b'')
    name = 'wire-' + uuid.uuid4().hex
    with (out / 'qemu.log').open('w') as err, (out / 'adapter.csv').open('w') as trace:
        print('sequence,request,sensed', file=trace)
        guest = subprocess.Popen(_launch(console, name), stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=err, bufsize=0)
        try:
            seq = 0
            report = bytearray()
            while True:
                if not select.select([guest.stdout], [], [], 60)[0]:
                    raise TimeoutError('Linux guest stalled, see ' + str(console))
                op = os.read(guest.stdout.fileno(), 1)
                if not op:
                    break
                if op == b'!':
                    while not report.endswith(b'!'):
                        if not select.select([guest.stdout], [], [], 10)[0]:
                            raise TimeoutError('Incomplete sysfs report')
                        chunk = os.read(guest.stdout.fileno(), 8192)
                        if not chunk or len(report) + len(chunk) > 4608:
                            raise RuntimeError('Invalid sysfs report')
                        report.extend(chunk)
                    (out / 'sysfs.log').write_bytes(report[:-1])
                    if guest.stdin.write(b'K') != 1:
                        raise RuntimeError('Short sysfs acknowledgement')
                    break
                if op not in (b'R', b'0', b'1') or (not seq and op != b'R'):
                    raise RuntimeError('Unexpected guest request ' + repr(op))
                seq += 1
                sample = exchange(op.decode('ascii'))
                if not isinstance(sample, int) or sample not in (0, 1):
                    raise ValueError('Expected sampled integer 0 or 1, got ' + repr(sample))
                print(f'{seq},{op.decode("ascii")},{int(sample)}', file=trace, flush=True)
                if guest.stdin.write(b'1' if sample else b'0') != 1:
                    raise RuntimeError('Short reply to Linux')
            if guest.wait(timeout=10):
                raise RuntimeError((out / 'qemu.log').read_text()[-1000:])
            if not seq:
                raise RuntimeError('No Linux reset observed\n' + console.read_text()[-1000:])
        finally:
            if guest.poll() is None:
                subprocess.run(['docker', 'kill', name], stdout=subprocess.DEVNULL,
                               stderr=err, timeout=10, check=False)
                if guest.poll() is None:
                    guest.kill()
                guest.wait()
            guest.stdin.close()
            guest.stdout.close()
    log = console.read_text()
    if 'W1 guest exit 0\n' not in log or not report:
        raise RuntimeError('Linux guest did not exit cleanly\n' + log[-1000:])
    if 'will continue next search' in log:
        raise RuntimeError('Linux search reached its built-in max_slave_count')
    names = _inventory(report[:-1].decode('ascii'))
    return [name for name in names if name.startswith('28-')]
