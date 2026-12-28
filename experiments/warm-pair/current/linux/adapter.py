# SPDX-License-Identifier: Apache-2.0
"""Offline host transport for a fresh, stock Linux w1 search and one w1_ds2438 read per discovered ID."""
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
        r'W1 slave_count ([12])\nW1 slaves begin\n((?:26-[0-9a-f]{12}\n)+)W1 slaves end\n',
        report)
    if not match or int(match[1]) <= 1:
        raise RuntimeError('Expected one search and one or two family 26 devices\n' + report)
    names = sorted(match[3].splitlines())
    if len(names) != int(match[2]) or len(names) != len(set(names)):
        raise RuntimeError('Inconsistent Linux inventory')
    return names


def _reply(guest, data):
    if guest.stdin.write(data) != 1:
        raise RuntimeError('Short reply to Linux')


def _read(report, slave):
    result = re.fullmatch(
        r'W1 read /sys/bus/w1/devices/' + slave + r'/temperature\n'
        r'W1 bytes (-?\d+) errno (\d+)\nW1 temperature begin\n(.*)W1 temperature end\n',
        report, re.DOTALL)
    # Linux arm64 EIO is 5. It carries no data and is distinct from zero.
    if result and result.groups() == ('-1', '5', ''):
        return None
    if not result or result[2] != '0' or int(result[1]) != len(result[3]):
        raise RuntimeError('Unsuccessful or truncated temperature read\n' + report)
    return result[3]


def scan(exchange, outdir, version, before, after):
    """Boot mainline Linux, search once, then read every discovered family
    26 device once. Return raw responses keyed by sorted sysfs ID.
    A temperature read that returns EIO maps to None. A valid zero maps to
    the exact string '0' followed by its newline.

    exchange(op, connected) returns the sampled bit, 0 for presence on reset
    ('R'). The other ops are '0' and '1'. The mask is before through probe,
    then after for all temperature reads. Use 1 for A, 2 for B or 3 for both.
    """
    if before not in (1, 2, 3) or after not in (1, 2, 3):
        raise ValueError('Expected masks 1, 2 or 3')
    release = {'mainline': '7.4.0-mainline-a79543c10b20'}[version]
    boot = BOOT / version
    if (boot / 'release').read_text().strip() != release:
        raise RuntimeError('Boot image release mismatch')
    out = Path(outdir).resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    console = out / 'linux-console.log'
    console.write_bytes(b'')
    name = 'ds2438-' + uuid.uuid4().hex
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
                                       f'Before temperature after slot {seq}\n' + snapshot)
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
                    if value is None:
                        (out / (slave + '-temperature.errno')).write_text('5 EIO\n')
                    else:
                        (out / (slave + '-temperature.txt')).write_bytes(value.encode('ascii'))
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
