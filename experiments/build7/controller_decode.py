# SPDX-License-Identifier: Apache-2.0
"""Check the controller and duplex demonstrations with independent sigrok decoders."""
import argparse
import csv
import json

from .blind.run import ROOT, digest, require, save
from .census.external import inventory, runner

BASE = ROOT / 'results/build7'
RECORD = BASE / 'controller-decode.json'
SPI = {
    'spi-base': ('9F', '62'),
    'spi-changed': ('9F', 'BD'),
    'spi-late': ('9F', '62'),  # nominal rising edges, not the later on-chip sample
    'aligned-base': ('9F', '62'),
    'aligned-changed': ('9F', 'BD'),
    'aligned-late': ('9F', '62'),
    'burst-late': ('03 AC 70 4D', '5C E2 81 36'),
    'burst-base': ('03 AC 70 4D', '5C E2 81 36'),
    'burst-changed': ('03 AC 70 4D', 'A3 1D 7E C9'),
}
UART = {
    'uart-base': ('D3 28 71 A6', '4E 91 C2 5B', False),
    'uart-changed': ('D3 28 71 A6', 'B1 6E 3D A4', False),
    'uart-bad': ('D3 28 71 A6', '4E 91 C2 5B', True),
}
WRITE = ['Start', 'Write', 'Address write: 48', 'ACK', 'Data write: 12', 'ACK']
READ = ['Read', 'Address read: 48']
RESTART = WRITE + ['Start repeat'] + READ


def triple(data):
    a, b, c = data.split()
    return RESTART + ['ACK', 'Data read: '+a, 'ACK', 'Data read: '+b, 'ACK',
                      'Data read: '+c, 'NACK', 'Stop']


I2C = {
    'write': WRITE + ['Stop'],
    'read': ['Start'] + READ + ['ACK', 'Data read: 96', 'NACK', 'Stop'],
    'combined': triple('69 A3 5C'),
    'alternate': triple('00 FF 87'),
    'stretched': triple('69 A3 5C'),
    'nack_address': ['Start'] + READ + ['NACK'],
    'nack_data': WRITE[:-1] + ['NACK'],
    'nack_restart': RESTART + ['NACK', 'Stop'],
}


def read(path):
    with path.open(newline='') as f:
        stream = csv.reader(f)
        require(next(stream)[:5] == ['ns', 'host', 'drive', 'pads', 'oe'], 'columns')
        return [(int(t), int(h, 16), int(d, 16), int(v, 16), int(o, 16))
                for t, h, d, v, o, *_ in stream]


def measure(rows, bus):
    # The VCD contains just the resolved wires at integer nanoseconds.
    def annotations(pins, channel=None, options=None):
        decoded = runner.decode(rows, bus, pins, options, step_ns=1, annotations=channel)
        return [row['text'] for row in decoded if row['text'] not in ('0', '1')]

    if bus == 'spi':
        pins = dict(clk=2, cs=3, mosi=0, miso=1)
        return {line: ' '.join(annotations(pins, line+'-data')) for line in ('mosi', 'miso')}
    if bus == 'uart':
        result = {}
        for key, pin in [('tx', 0), ('rx', 4)]:
            # Use a single line per decode so each stop error has an unambiguous owner.
            words = annotations({key: pin}, options={'baudrate': 1_000_000})
            result[key] = words
        return result
    return {'bus': annotations(dict(scl=1, sda=0))}


def grade(bus, case, values):
    def frames(data, error=False):
        tokens = []
        for byte in data.split():
            tokens.extend(['Start bit', byte, 'Stop bit'])
        if error:
            tokens.insert(-1, 'Frame error')
        return tokens

    if bus == 'spi':
        tx, rx = SPI[case]
        expected = dict(mosi=tx, miso=rx)
    elif bus == 'uart':
        tx, rx, error = UART[case]
        expected = dict(tx=frames(tx), rx=frames(rx, error))
    else:
        expected = dict(bus=I2C[case])
    require(values == expected, f'{case}: {values} != {expected}')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--decode', action='store_true', help='run the pinned sigrok image locally')
    cli.add_argument('--write', action='store_true', help='save a fresh successful decode')
    args = cli.parse_args()
    if args.write and not args.decode:
        cli.error('--write requires --decode')
    saved = {} if args.write else json.loads(RECORD.read_text())
    decoders = inventory.collect() if args.decode else runner.inventory()
    for bus in ('spi', 'uart', 'i2c'):
        require(decoders[bus] == runner.inventory()[bus], bus+' decoder identity')
    result = {}
    for bus, cases in [('spi', SPI), ('i2c', I2C), ('uart', UART)]:
        for case in cases:
            path = (BASE/'i2c_controller'/(case+'.csv') if bus == 'i2c' else
                    BASE/'spi_uart'/case/'pins.csv')
            values = measure(read(path), bus) if args.decode else saved[case]['decoded']
            grade(bus, case, values)
            result[case] = dict(decoder=bus, decoder_sha256=decoders[bus]['sha256'],
                                trace_sha256=digest(path.read_bytes()), decoded=values)
        print(bus, len(cases), 'pin captures checked')
    if args.write:
        save(RECORD, result)
    else:
        require(result == saved, 'saved trace, annotation or decoder changed')
    print('PASS fresh sigrok decode' if args.decode else 'SKIP fresh sigrok decode (use --decode)')


if __name__ == '__main__':
    main()
