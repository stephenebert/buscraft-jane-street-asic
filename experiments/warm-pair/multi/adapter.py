# SPDX-License-Identifier: Apache-2.0
"""Offline host transport for a fresh, stock Linux w1 search and one w1_therm read per discovered ID."""
from pathlib import Path
import os
import re
import select
import subprocess
import uuid

BOOT = Path(__file__).resolve().parent / 'boot'
IMAGE = os.environ.get('WARM_IMAGE', 'protocol-linux-integration:20261004')


def _launch(console, name, boot):
    return [
        'docker', 'run', '--rm', '--init', '-i', '--pull', 'never',
        '--network', 'none', '--platform', 'linux/arm64', '--cpus', '1',
        '--memory', '512m', '--name', name,
        '-v', f'{boot}:/boot-files:ro', '-v', f'{console}:/linux-console.log',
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


def _received(guest):
    packet = bytearray()
    while not packet.endswith(b'!'):
        if not select.select([guest.stdout], [], [], 60)[0]:
            raise TimeoutError('Incomplete guest report')
        chunk = os.read(guest.stdout.fileno(), 10000)
        if not chunk or len(packet) + len(chunk) > 10000:
            raise RuntimeError('Invalid guest report')
        packet.extend(chunk)
    return packet[:-1].decode('ascii')


def _inventory(report):
    match = re.fullmatch(
        r'W1 search 0\nW1 attempts 1\nW1 max_slave_count (\d+)\n'
        r'W1 slave_count ([12])\nW1 slaves begin\n((?:28-[0-9a-f]{12}\n)+)W1 slaves end\n',
        report)
    if not match or int(match[1]) <= 1:
        raise RuntimeError('Expected one search and one or two family 28 devices\n' + report)
    names = sorted(match[3].splitlines())
    if len(names) != int(match[2]) or len(names) != len(set(names)):
        raise RuntimeError('Inconsistent Linux inventory')
    return names


def _reply(guest, data):
    if guest.stdin.write(data) != 1:
        raise RuntimeError('Short reply to Linux')


def _read(report, slave):
    result = re.fullmatch(
        r'W1 read /sys/bus/w1/devices/' + slave + r'/w1_slave\n'
        r'W1 bytes (\d+) errno 0\nW1 w1_slave begin\n(.*)W1 w1_slave end\n',
        report, re.DOTALL)
    if not result or int(result[1]) != len(result[2]):
        raise RuntimeError('Unsuccessful or truncated w1_slave read\n' + report)
    return result[2]


def scan(exchange, outdir, version, before, after):
    """Boot old or new Linux, search once, then read every discovered family
    28 device once. Return raw responses keyed by sorted sysfs ID.

    exchange(op, connected) returns the sampled bit, 0 for presence on reset
    ('R'). The other ops are '0' and '1'. The mask is before through probe,
    then after for all w1_slave reads. Use 1 for A, 2 for B or 3 for both.
    """
    if before not in (1, 2, 3) or after not in (1, 2, 3):
        raise ValueError('Expected masks 1, 2 or 3')
    release = {'old': '5.6.0', 'new': '7.3.8'}[version]
    boot = BOOT / version
    if (boot / 'release').read_text().strip() != release:
        raise RuntimeError('Boot image release mismatch')
    out = Path(outdir).resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    console = out / 'linux-console.log'
    console.write_bytes(b'')
    name = 'multi-' + uuid.uuid4().hex
    seq = 0
    connected = before
    snapshot = ''
    readings = {}
    done = False
    logpath = out / 'sysfs.log'
    with (out / 'qemu.log').open('w') as err, (out / 'adapter.csv').open('w') as trace:
        print('sequence,connected,request,sensed', file=trace)
        guest = subprocess.Popen(_launch(console, name, boot), stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=err, bufsize=0)
        try:
            while True:
                if not select.select([guest.stdout], [], [], 180)[0]:
                    raise TimeoutError('Linux guest stalled, see ' + str(console))
                op = os.read(guest.stdout.fileno(), 1)
                if not op:
                    break
                if op == b'@' and not snapshot:
                    snapshot = _received(guest)
                    logpath.write_text(f'Linux {release}\nMasks {before} -> {after}\n'
                                       f'Before w1_slave after slot {seq}\n' + snapshot)
                    names = _inventory(snapshot)
                    connected = after
                    _reply(guest, b'K')
                    continue
                if op in (b'%', b'!') and snapshot:
                    report = _received(guest)
                    title = 'Read complete' if op == b'%' else 'Final inventory'
                    with logpath.open('a') as file:
                        file.write(f'{title} after slot {seq}\n' + report)
                    if not report.startswith(snapshot):
                        raise RuntimeError('Linux inventory changed during sysfs read')
                    if op == b'!':
                        if report != snapshot or list(readings) != names:
                            raise RuntimeError('Incomplete inventory reads')
                        _reply(guest, b'K')
                        done = True
                        break
                    if len(readings) >= len(names):
                        raise RuntimeError('Unexpected additional thermometer read')
                    slave = names[len(readings)]
                    value = _read(report[len(snapshot):], slave)
                    readings[slave] = value
                    (out / (slave + '-w1_slave.txt')).write_bytes(value.encode('ascii'))
                    _reply(guest, b'K')
                    continue
                if op not in (b'R', b'0', b'1') or (not seq and op != b'R'):
                    raise RuntimeError('Unexpected guest request ' + repr(op))
                seq += 1
                sample = exchange(op.decode('ascii'), connected)
                if not isinstance(sample, int) or sample not in (0, 1):
                    raise ValueError('Expected integer 0 or 1, got ' + repr(sample))
                print(f'{seq},{connected},{op.decode("ascii")},{int(sample)}', file=trace, flush=True)
                _reply(guest, b'1' if sample else b'0')
            if guest.wait(timeout=60):
                raise RuntimeError((out / 'qemu.log').read_text()[-1000:])
        finally:
            if guest.poll() is None:
                subprocess.run(['docker', 'kill', name], stdout=subprocess.DEVNULL,
                               stderr=err, timeout=15, check=False)
                if guest.poll() is None:
                    guest.kill()
                guest.wait()
            guest.stdin.close()
            guest.stdout.close()
    log = console.read_text()
    if ('Linux version ' + release + ' ' not in log or 'W1 guest exit 0\n' not in log
            or not seq or not done or 'will continue next search' in log):
        raise RuntimeError('Missing Linux report or dirty exit\n' + log[-1500:])
    return readings
