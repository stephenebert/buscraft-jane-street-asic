# SPDX-License-Identifier: Apache-2.0
"""Offline host transport for a fresh, stock Linux w1 search and one w1_therm read."""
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
        r'W1 slave_count 1\nW1 slaves begin\n(28-[0-9a-f]{12})\nW1 slaves end\n',
        report)
    if not match or int(match[1]) <= 1:
        raise RuntimeError('Expected one search and one family 28 device\n' + report)
    return match[2]


def _reply(guest, data):
    if guest.stdin.write(data) != 1:
        raise RuntimeError('Short reply to Linux')


def scan(exchange, outdir, version):
    """Boot a clean guest, require one discovered 28-family device and return
    the raw w1_slave text including newlines, possibly empty on a driver error.

    version is 'old' for Linux 5.6 or 'new' for Linux 7.3.8. Synchronous
    exchange(op, connected) must return the sampled bit (0 for presence).
    op is 'R' for reset or a touch bit '0' or '1'. connected stays 1 through
    probe and becomes 3 at the guest's explicit inventory-complete message.
    """
    release = {'old': '5.6.0', 'new': '7.3.8'}[version]
    boot = BOOT / version
    if (boot / 'release').read_text().strip() != release:
        raise RuntimeError('Boot image release mismatch')
    out = Path(outdir).resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    console = out / 'linux-console.log'
    console.write_bytes(b'')
    name = 'warm-' + uuid.uuid4().hex
    seq = 0
    connected = 1
    before = after = ''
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
                if op == b'@' and connected == 1:
                    before = _received(guest)
                    start = f'Linux {release}\nBefore w1_slave after slot {seq}\n' + before
                    (out / 'sysfs.log').write_text(start)
                    slave = _inventory(before)
                    connected = 3
                    _reply(guest, b'K')
                    continue
                if op == b'!' and connected == 3:
                    after = _received(guest)
                    end = f'After w1_slave after slot {seq}\n' + after
                    (out / 'sysfs.log').write_text(start + end)
                    _reply(guest, b'K')
                    break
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
            or not seq or not after):
        raise RuntimeError('Missing Linux report or dirty exit\n' + log[-1500:])
    if 'will continue next search' in log or not after.startswith(before):
        raise RuntimeError('Linux inventory changed during sysfs read')
    result = re.fullmatch(
        r'W1 read /sys/bus/w1/devices/' + slave + r'/w1_slave\n'
        r'W1 bytes (\d+) errno 0\nW1 w1_slave begin\n(.*)W1 w1_slave end\n',
        after[len(before):], re.DOTALL)
    if not result or int(result[1]) != len(result[2]):
        raise RuntimeError('Unsuccessful or truncated w1_slave read\n' + after)
    (out / 'w1_slave.txt').write_bytes(result[2].encode('ascii'))
    return result[2]
