# SPDX-License-Identifier: Apache-2.0
"""Reconstruct the host requests and check recorded traffic without an emulator."""
import argparse
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.build7.bridge import decode
from examples.build7.bridge.firmware import programs
from examples.build7.bridge.run import REQUESTS
from ..blind.run import FREEZE, ROOT, NET, RTL, RAM, CELLS, require, check_inputs, digest, save
from .run import DEPS, HERE, host_files

RESULTS = ROOT / 'results/build7/rp_host'
ROUTES = (0x3290, 0x0C10, 0x65B2, 0x000F)
IDENTITY = (0xBCF1, 0x0101, 0x0007, 0x03FF, 0x0200, 0x0701)
FILES = ('normal/exchanges.txt', 'normal/pins.csv', 'normal/pico.log',
         'drop/exchanges.txt', 'drop/pico.log')


class Audit:
    """Parse the GPIO records from the pin contract, without importing WideLink."""

    def __init__(self, rows):
        self.rows = iter(rows)
        self.bank = self.toggle = self.frames = self.commands = self.slots = 0

    def transport(self, ui):
        # Check fields on the setup strobe and through all three polling edges.
        n, data, out = next(self.rows)
        require((n, data, out & 1) == (2, ui | self.toggle, self.toggle), 'setup')
        self.toggle ^= 1
        for cycle in range(3):
            n, data, out = next(self.rows)
            require((n, data) == (1, ui | self.toggle), 'changed fields')
            require((out & 1 == self.toggle) == (cycle == 2), 'ACK edge')
        self.frames += 1
        return out & 0xFE

    def frame(self, engine, channel, nibble):
        lane = (engine & 1) << 3
        if engine >> 1 != self.bank:
            self.bank ^= 1
            self.transport(0xE6 | self.bank << 4 | lane)
        return self.transport(nibble << 4 | lane | channel << 1)

    def cmd(self, engine, op, byte, status=0):
        self.frame(engine, 0, byte & 15)
        self.frame(engine, 1, byte >> 4)
        require(self.frame(engine, 2, op) & 0xE0 == status, 'command response')
        self.commands += 1

    def select(self, engine, selector, expected):
        require(self.frame(engine, 3, selector) == expected, f'selector {selector:x}')

    def snapshot(self, engine, value):
        flag = 4 if value is None else 6
        self.select(engine, 10, flag)
        for j in range(4):
            self.select(engine, j + 6, ((value or 0) >> (4*j) & 15) << 1)
        self.select(engine, 10, flag)

    def identity(self, engine):
        for offset, word in enumerate(IDENTITY):
            self.cmd(engine, 3, 0x20 + offset)
            self.snapshot(engine, word)

    def configure(self, engine, desc, conflict=False):
        self.select(engine, 1, 0)
        for j in range(4):
            self.cmd(engine, 1, desc >> (4*j) & 15)
            self.cmd(engine, 3, 0x10 + j)
        self.cmd(engine, 3, 0x14, 128 if conflict else 0)
        if conflict:
            self.select(engine, 1, 0x90)
            self.cmd(engine, 3, 0)
        else:
            for j in range(4):
                self.select(engine, j + 2, (desc >> (4*j) & 15) << 1)

    def read(self, engine, address, expected):
        if address < 256:
            self.cmd(engine, 0, address)
        else:
            self.cmd(engine, 1, address & 255)
            self.cmd(engine, 3, 0x27)
        self.cmd(engine, 3, 0x26)
        self.snapshot(engine, expected)

    def run(self, images):
        self.identity(0)
        self.configure(1, 0x3218, conflict=True)
        for i, words in enumerate(images):
            self.configure(i, ROUTES[i])
            self.identity(i)
            self.identity(i)
            self.cmd(i, 3, 0)
            self.cmd(i, 3, 2)
            self.cmd(i, 0, 0)
            for word in words:
                self.cmd(i, 1, word & 255)
                self.cmd(i, 2, word >> 8)
            self.select(i, 1, 0)
            self.identity(i)
            for address in range(512):
                self.read(i, address, words[address] if address < len(words) else None)
                self.slots += 1
            self.select(i, 1, 0)
        # The deliberate expected-word mismatch stops at engine 0, word 0.
        self.select(0, 1, 0)
        self.identity(0)
        self.read(0, 0, images[0][0])
        for i in (3, 2, 1, 0):
            self.cmd(i, 3, 1, 32)
        require(next(self.rows) == (3, 0x34 | self.toggle, 32 | self.toggle), 'application')
        for i in range(4):
            self.select(i, 1, 32)
        for i in range(4):
            self.cmd(i, 3, 0)
        require(next(self.rows, None) is None, 'unexpected exchanges')


def parse(blob):
    return [tuple(int(x, 16) for x in line.split()) for line in blob.splitlines()]


def application(blob):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'pins.csv'
        path.write_bytes(blob)
        pads, enables = decode.capture(path)
    words, alarms = decode.sensor(pads, stale=True)
    crcs, samples = decode.spi(pads, enables, REQUESTS)
    serial = decode.uart(pads)
    expected = bytes(b for pair in zip(REQUESTS, crcs) for b in pair)
    require(bytes(v for _, v in serial) == expected, 'wrong UART stream')
    # Remove the real alarm, then clamp the UART line idle. A recomputed
    # file digest would not make either altered recording valid.
    for label, altered, check_case in (
            ('HX711 alarm', bytes(p & ~16 for p in pads), lambda a: decode.sensor(a, True)),
            ('UART output', bytes(p | 128 for p in pads), decode.uart)):
        try:
            check_case(altered)
        except ValueError:
            continue
        raise ValueError('accepted missing ' + label)
    on, off = alarms[0]
    overlap = [s for j, group in enumerate(samples) for s in group
               if on <= s < off and serial[2*j][0] <= s < serial[2*j][0] + 500]
    require(overlap, 'missing concurrent replies')
    return dict(cycles=len(pads), hx711=words, alarm_cycles=[on, off],
                spi_in=REQUESTS.hex(' '), spi_out=bytes(crcs).hex(' '),
                uart=expected.hex(' '), simultaneous_reply_samples=overlap)


def check(files):
    rows = parse(files['normal/exchanges.txt'])
    images = programs(stale_once=True)
    audit = Audit(rows)
    audit.run(images)
    status = files['normal/pico.log'].decode().splitlines()
    banner = 'PICO micropython 3.4.0; MicroPython v1.20.0 on 2023-04-26'
    require(status == [banner, 'IDENTITY 0701', 'CONFLICT REJECTED',
            *(f'ENGINE {i} PROFILE 0701 WORDS {len(p)} SLOTS 512' for i, p in enumerate(images)),
            'MISMATCH REJECTED', f'STOPPED 4 FRAMES {audit.frames} COMMANDS {audit.commands}',
            'PICO PASS', f'Exchanges {len(rows)}'], 'Pico console')
    # ACK reached the ASIC output on poll three. The return path clamped it low.
    failed = parse(files['drop/exchanges.txt'])
    require(failed == [(2, 0, 0)] + [(1, 1, 0)] * 2 + [(1, 1, 1)] * 14, 'timeout trace')
    timeout = files['drop/pico.log'].decode().splitlines()
    require(timeout[0] == banner and timeout[-3:] == [
        'AckTimeout: ACK timeout after 16 core clocks', 'PICO FAIL', 'Exchanges 17'], 'timeout')
    # Change returned data independently of the stored digests.
    for label, offset, mask in [('early ACK', 1, 1), ('signature', 19, 2),
                                ('conflict status', 331, 16), ('running status', -61, 32)]:
        changed = rows.copy()
        n, ui, uo = changed[offset]
        changed[offset] = n, ui, uo ^ mask
        try:
            Audit(changed).run(images)
        except ValueError:
            continue
        raise ValueError(f'accepted {label} mutation')
    return dict(application=application(files['normal/pins.csv']),
                commands=audit.commands, frames=audit.frames, exchanges=len(rows),
                image_words=list(map(len, images)), slots_read=audit.slots,
                invalid_tail=audit.slots - sum(map(len, images)),
                identity=[f'{value:04X}' for value in IDENTITY], host_mutations_rejected=4, application_mutations_rejected=2)


def inputs():
    return dict(sources={name: digest((HERE / name).read_bytes()) for name in
                         ('emulator.cjs', 'pico_tb.sv', 'pico_main.py', 'run.py', 'check.py')},
                littlefs_files={k: digest(v) for k, v in host_files().items()},
                dependencies={name: h for name, (_, h) in DEPS.items()},
                models={name: FREEZE['files'][name] for name in (*RTL, *RAM, *CELLS, NET)})


def paths(folder, name):
    path = name.replace('/', '-')
    return folder / (path[:-4] + '.txt' if path.endswith('.log') else path + '.gz')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--fresh', type=Path, help='recheck both independently simulated copies')
    cli.add_argument('--save', type=Path, help='save checks and traces to a new directory')
    cli.add_argument('--results', type=Path, default=RESULTS)
    args = cli.parse_args()
    check_inputs()
    if args.save and not args.fresh:
        cli.error('--save needs --fresh')
    if args.fresh:
        modes = {}
        runtime = json.loads((args.fresh/'identity.json').read_text())
        for name in (*RAM, *CELLS, NET):
            require(digest((args.fresh/name).read_bytes()) == FREEZE['files'][name], name)
        for mode in ('rtl', 'gates'):
            unit = args.fresh / mode
            files = {n: (unit/n).read_bytes() for n in FILES}
            for case in ('normal', 'drop'):
                require(digest((unit/case/'littlefs.img').read_bytes()) ==
                        runtime['littlefs_sha256'], 'flash image')
                require(bytes.fromhex((unit/case/'requests.hex').read_text()) == REQUESTS,
                        'requests')
                require('PASS outputs released' in (unit/case/'bench.log').read_text(), 'drive')
            require(not (unit/'drop'/'pins.csv').exists(), 'activity after timeout')
            modes[mode] = {n: digest(v) for n, v in files.items()}
        require(modes['rtl'] == modes['gates'], 'different traces')
        report = dict(runtime=runtime,
                      recorded_sha256=modes, **inputs(), decoded=check(files))
        if args.save:
            args.save.mkdir(parents=True, exist_ok=False)
            for name, blob in files.items():
                path = paths(args.save, name)
                path.write_bytes(gzip.compress(blob, mtime=0) if path.suffix == '.gz' else blob)
            save(args.save/'result.json', report)
        else:
            saved = json.loads((args.results/'result.json').read_text())
            for key in ('recorded_sha256', 'decoded', *inputs()):
                require(report[key] == saved[key], 'fresh mismatch ' + key)
    else:
        report = json.loads((args.results/'result.json').read_text())
        files = {}
        for name in FILES:
            path = paths(args.results, name)
            blob = path.read_bytes()
            files[name] = gzip.decompress(blob) if path.suffix == '.gz' else blob
        for mode in ('rtl', 'gates'):
            require({n: digest(v) for n, v in files.items()} ==
                    report['recorded_sha256'][mode], mode)
        require(all(report[k] == v for k, v in inputs().items()), 'source hash')
        require(report['decoded'] == check(files), 'saved result')
    print(json.dumps(report['decoded'], indent=2))
    print('PASS fresh simulations and both controls' if args.fresh else
          'PASS recorded results, no new simulation')


if __name__ == '__main__':
    main()
