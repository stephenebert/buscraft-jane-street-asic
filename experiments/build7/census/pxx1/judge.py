# SPDX-License-Identifier: Apache-2.0
"""Read PXX1 pin transitions and optionally run DSView's unchanged decoder."""
import csv
import json
from hashlib import sha256
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

DECODER_SHA = 'f493c5fc291e1e40d0b4075edcd0f3b0623c67fe8224701ec1085c4c31025f47'
TOLERANCE_NS = 100
FRAME_NS = 9_000_000
FLAG = '01111110'


def cases():
    """Two packed channel messages and two synthetic boundary vectors."""
    return {
        'zero': bytes(16),
        'neutral': bytes.fromhex('03000000044000044000044000044000'),
        'upper': bytes.fromhex('1d800001e8ff00ec8758cfa0d01ec727'),
        'ones': bytes([255]) * 16,
    }


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checksum(data):
    """OpenTX's left-shifting byte recurrence with a reflected 0x1021 table.

    Derive each table entry by long division instead of importing a table or
    any of the transmitter's code. Reverse the byte before polynomial division
    and reverse the 16-bit remainder afterwards.
    """
    crc = 0
    for byte in data:
        index = byte ^ (crc >> 8)
        remainder = int(f'{index:08b}'[::-1], 2) << 16
        for bit in range(7, -1, -1):
            if remainder & (0x10000 << bit):
                remainder ^= 0x11021 << bit
        crc = ((crc & 255) << 8) ^ int(f'{remainder:016b}'[::-1], 2)
    return crc


def _edges(rows):
    """Expose only transitions of the driven output, never the scratch line."""
    require(rows and rows[0][0] == 0 and rows[0][3] & 1, 'missing high idle')
    edges = []
    last_ns, level = -1, 1
    for ns, host, drive, pads, oe in rows:
        require(ns >= last_ns, 'capture order')
        require(not (oe & drive) and not (oe & ~9), 'pad contention or unintended driver')
        require(not (drive & 1) and not ((pads ^ host) & ~oe), 'undriven level')
        require(oe & 1 or (not edges and pads & 1), 'PXX1 driver released')
        if pads & 1 != level:
            level = pads & 1
            edges.append((ns, level))
        last_ns = ns
    require(edges and len(edges) % 2 == 0, 'incomplete low pulse')
    require(rows[-1][0] - edges[-1][0] >= 8000 - TOLERANCE_NS, 'short final idle')
    return edges


def _frames(edges):
    """Classify by falling-edge spacing, with a gap after the closing zero."""
    low_widths, periods, bits = [], [], ''
    for i in range(0, len(edges), 2):
        fall = edges[i][0]
        rise = edges[i+1][0]
        if not bits:
            start = fall
        width = rise - fall
        require(abs(width - 8000) <= TOLERANCE_NS, f'low width {width} ns at {fall}')
        low_widths.append(width)
        period = edges[i+2][0] - fall if i+2 < len(edges) else None
        if period is None or period >= 40_000:
            # PXX1 stretches idle high after the last low. There is no edge
            # marking the end of that zero. Its nominal end is not measured.
            bits += '0'
            yield bits, dict(start_ns=start, last_rise_ns=rise, symbols=len(bits),
                             low_range_ns=[min(low_widths), max(low_widths)],
                             max_period_error_ns=max(periods, default=0))
            low_widths, periods, bits = [], [], ''
        else:
            bit = int(period >= 20_000)
            error = abs(period - (16_000 + bit * 8000))
            require(error <= TOLERANCE_NS, f'bit period {period} ns at {fall}')
            periods.append(error)
            bits += str(bit)


def _body(bits):
    require(bits.startswith(FLAG) and bits.endswith(FLAG), 'flag')
    encoded = bits[8:-8]
    data = ''
    ones = 0
    for bit in encoded:
        if ones == 5:
            require(bit == '0', 'missing stuffed zero')
            ones = 0
        else:
            data += bit
            ones = ones + 1 if bit == '1' else 0
    require(ones != 5 and len(data) == 144, 'destuffed length or final stuff bit')
    return int(data, 2).to_bytes(18, 'big')


def _external(edges, bodies, decoder):
    """Implement the four sigrok callbacks used by DSView's PXX1 decoder."""
    source = Path(decoder).read_bytes()
    require(sha256(source).hexdigest() == DECODER_SHA, 'unexpected DSView decoder source')
    api = SimpleNamespace(Decoder=object, OUTPUT_ANN=0, OUTPUT_BINARY=1, SRD_CONF_SAMPLERATE=2)
    namespace = {'__name__': 'dsview_pxx1'}
    with patch.dict(sys.modules, sigrokdecode=api):
        exec(compile(source, 'DSView/pxx1/pd.py', 'exec'), namespace)
    parser = namespace['Decoder']()
    feed = iter(edges)
    annotations = []

    class EndOfCapture(Exception):
        pass

    def wait(condition):
        require(condition in ({0: 'f'}, {0: 'r'}), 'unknown wait mode')
        for ns, level in feed:
            if level == int(condition[0] == 'r'):
                parser.samplenum = ns
                return (level,)
        raise EndOfCapture

    parser.wait = wait
    parser.register = lambda kind: kind
    parser.put = lambda start, end, kind, item: annotations.append((item[0], item[1][0]))
    parser.metadata(api.SRD_CONF_SAMPLERATE, 1_000_000_000)
    parser.start()
    try:
        parser.decode()
    except EndOfCapture:
        pass

    def items(kind):
        return [text for row, text in annotations if row == namespace[kind]]

    # DSView needs the subsequent falling edge even for the final flag bit.
    # Do not append a fake edge. Its last frame ends at the CRC byte.
    observed = bytes(int(x, 16) for x in items('ann_byte'))
    framed = b''.join(b'\x7e' + body + b'\x7e' for body in bodies)
    require(observed == framed[:-1], 'DSView decoded bytes')
    headers = ['Start Header', 'Stop Header'] * len(bodies)
    require(items('ann_desc_header') == headers[:-1], 'DSView start or stop flags')
    require(items('ann_desc_crc') == ['CRC: 0x' + b[-2:].hex().upper() for b in bodies],
            'DSView CRC bytes')
    return dict(sha256=DECODER_SHA, decoded_bytes=len(observed),
                complete_frames=len(bodies)-1, final_frame_through_crc=True)


def _check(rows, payloads):
    edges = _edges(rows)
    frames = list(_frames(edges))
    require(len(frames) == len(payloads), 'frame count')
    bodies, reports = [], []
    for (bits, timing), payload in zip(frames, payloads):
        body = _body(bits)
        require(body[:16] == payload, 'payload')
        require(int.from_bytes(body[16:], 'big') == checksum(body[:16]), 'checksum')
        bodies.append(body)
        if reports:
            delta = timing['start_ns'] - reports[-1]['start_ns']
            require(abs(delta - FRAME_NS) <= TOLERANCE_NS, f'frame period {delta} ns')
            timing['frame_period_ns'] = delta
        reports.append(dict(**timing, payload=payload.hex(), crc=body[16:].hex(),
                            stuffed_bits=len(bits)-160))
    decoder = os.environ.get('B7_PXX1_DECODER')
    upstream = _external(edges, bodies, decoder) if decoder else None
    return dict(frames=reports, capture_end_ns=rows[-1][0], dsview=upstream)


def check(rows, payload):
    return _check(rows, [payload])


def check_series(rows, payloads):
    """Require a closing repeat of the first payload after all probe frames."""
    payloads = list(payloads)
    require(payloads, 'no payloads')
    return _check(rows, payloads + payloads[:1])


def negative_controls(rows):
    """Damage copies of the first zero frame while leaving its payload intact."""
    edges = _edges(rows)
    first = edges[0][0]
    crc_bit = edges[2*(8+128)][0]
    last = edges[2*160-1][0]
    mutations = {
        'width': (first + 8000, first + 15_000, 500, 'low width'),
        'checksum': (crc_bit + 16_000, last, 8000, 'checksum'),
        'cadence': (edges[2*160][0], rows[-1][0], 500, 'frame period'),
    }
    rejected = {}
    for name, (begin, end, shift, reason) in mutations.items():
        changed = [(t + shift if begin <= t <= end else t, h, d, p, o) for t, h, d, p, o in rows]
        try:
            check_series(changed, cases().values())
        except ValueError as exc:
            require(str(exc).startswith(reason), f'{name} rejected for unrelated reason: {exc}')
            rejected[name] = str(exc)
        else:
            raise ValueError(f'accepted {name} mutation')
    return rejected



def sigrok(rows, directory):
    """Decode the same output in libsigrokdecode, with no host directory mount."""
    from ..external.inventory import offline

    pins = ['#0', '1!']
    for ns, level in _edges(rows):
        pins.extend((f'#{ns}', f'{level}!'))
    pins.extend((f'#{rows[-1][0]}', '1!'))
    vcd = ('$timescale 1 ns $end\n$scope module pins $end\n$var wire 1 ! DATA $end\n'
           '$upscope $end\n$enddefinitions $end\n' + '\n'.join(pins) + '\n')
    files = {'tx.vcd': vcd}
    for name, expected in [('pd.py', DECODER_SHA),
                           ('__init__.py', 'c73e8824a122800bc4b983de3bef95ccd819e0a605ddbff852e7d4b413382dd2')]:
        raw = (directory / name).read_bytes()
        require(sha256(raw).hexdigest() == expected, 'unexpected DSView source ' + name)
        files['pxx1/' + name] = raw.decode()
    prepare = """
import json, os, pathlib, sys
os.chdir('/tmp')
os.mkdir('pxx1')
for name, contents in json.load(sys.stdin).items():
    pathlib.Path(name).write_bytes(contents.encode())
os.environ['SIGROKDECODE_DIR'] = '/tmp'
os.execvp('sigrok-cli', ['sigrok-cli', '-i', 'tx.vcd', '-I', 'vcd:downsample=1:skip=0:compress=0',
                         '-P', 'pxx1:data=DATA', '-A', 'pxx1=byte:start_header:CRC'])
"""
    raw = offline('python3', '-c', prepare, payload=json.dumps(files).encode())
    expected = []
    for payload in list(cases().values()) + [cases()['zero']]:
        value = checksum(payload)
        expected.extend(['7E', 'Start Header'])
        expected.extend(f'{b:02X}' for b in payload + value.to_bytes(2, 'big'))
        expected.extend([f'CRC: 0x{value:04X}', '7E', 'Stop Header'])
    require(raw.decode().splitlines() == ['pxx1-1: ' + line for line in expected[:-2]],
            'sigrok-cli annotations')
    return dict(annotations=len(expected)-2, stdout_sha256=sha256(raw).hexdigest(),
                vcd_sha256=sha256(vcd.encode()).hexdigest(), decoder_sha256=DECODER_SHA)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('--sigrok-dir', type=Path, help='directory with both upstream decoder files')
    args = parser.parse_args()
    with args.capture.open() as file:
        data = csv.reader(file)
        require(next(data) == ['ns', 'host', 'drive', 'pads', 'oe'], 'capture header')
        rows = [(int(t), *(int(x, 16) for x in rest)) for t, *rest in data]
    result = check_series(rows, cases().values())
    result['rejected'] = negative_controls(rows)
    if args.sigrok_dir:
        result['sigrok_cli'] = sigrok(rows, args.sigrok_dir)
    print(json.dumps(result, indent=2))
