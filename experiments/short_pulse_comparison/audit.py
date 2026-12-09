# SPDX-License-Identifier: Apache-2.0
"""Arm-neutral observer of a pulse trigger and concurrent UART public pins.

No compiler, stimulus generator, peripheral model, internal DUT signal, or arm
identity supplies a decoded result.  A caller should pass the separately frozen
contract: trace metadata alone is not an independent statement of user intent.
The raw source/binary/loaded-program bindings are the runner's separate duty.
"""
import argparse
import bisect
import hashlib
import json
from pathlib import Path


ALLOWANCE_PS = 2_000_000
UART_PERIOD_PS = 6_400_000
PAYLOAD = b'IRQ READY\r\n'
EVENT_MASK = 1 << 1
UART_MASK = 1 << 3
REQUIRED_ROW_FIELDS = ('t_ps', 'sda', 'scl', 'event', 'uart', 'uio_out', 'uio_in', 'external',
                       'uio_oe', 'ui_in', 'rst_n', 'ena', 'uo_out')


def require(value, message):
    if not value:
        raise ValueError(message)


def read(value):
    return json.loads(Path(value).read_text()) if isinstance(value, (str, Path)) else value


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


def integer(value, name, minimum=0):
    require(type(value) is int and value >= minimum, 'invalid '+name)
    return value


def validate_trace(trace):
    require(type(trace) is dict and type(trace.get('metadata')) is dict and
            type(trace.get('rows')) is list, 'trace requires metadata and rows')
    meta, rows = trace['metadata'], trace['rows']
    for field in ('armed_ps', 'end_ps', 'period_ps', 'delay_ps', 'width_ps', 'bit_period_ps'):
        integer(meta.get(field), field, 1 if field in
                ('period_ps', 'delay_ps', 'width_ps', 'bit_period_ps') else 0)
    require(meta['bit_period_ps'] == UART_PERIOD_PS and
            meta.get('payload_hex') == PAYLOAD.hex(), 'unsupported UART contract')
    require(meta['bit_period_ps'] % meta['period_ps'] == 0,
            'UART bit is not an integral number of project clocks')
    require(type(meta.get('expect_target')) is bool, 'expect_target must be Boolean')
    require(len(rows) >= 3, 'insufficient pin rows')
    for row in rows:
        require(type(row) is dict and all(field in row for field in REQUIRED_ROW_FIELDS),
                'missing public pin field')
        integer(row['t_ps'], 'pin timestamp')
        for field in ('sda', 'scl', 'event', 'uart', 'rst_n', 'ena'):
            require(type(row[field]) is int and row[field] in (0, 1), 'invalid bit: '+field)
        for field in ('uio_out', 'uio_in', 'external', 'uio_oe', 'ui_in', 'uo_out'):
            require(type(row[field]) is int and 0 <= row[field] <= 255,
                    'invalid public byte: '+field)
        require(row['external'] & ~0xd8 == 0 and row['external'] & UART_MASK,
                'external stimulus drives outside SDA/SCL/IRQ and UART idle pull-up')
        require(row['uio_in'] == ((row['uio_out'] & row['uio_oe']) |
                                 (row['external'] & ~row['uio_oe'])) & 255,
                'resolved public input differs from external/latch/enable')
        require(row['sda'] == (row['uio_in'] >> 6) & 1 and
                row['scl'] == (row['uio_in'] >> 4) & 1 and
                row['event'] == (row['uio_in'] >> 1) & 1 and
                row['uart'] == (row['uio_in'] >> 3) & 1,
                'normalized pin alias differs from raw public input')
        require(row['uart'] == ((row['uio_out'] >> 3) & 1
                               if row['uio_oe'] & UART_MASK else 1),
                'resolved UART differs from public latch/enable')
        require(row['event'] == ((row['uio_out'] >> 1) & 1
                                if row['uio_oe'] & EVENT_MASK else 0),
                'resolved event differs from public latch/enable')
    require(all(b['t_ps'] > a['t_ps'] for a, b in zip(rows, rows[1:])),
            'nonmonotonic pin timestamps')
    require(rows[0]['t_ps'] <= meta['armed_ps'] < meta['end_ps'] == rows[-1]['t_ps'],
            'arm/end outside complete captured interval')
    return meta, rows


def clipped_rows(rows, origin, end):
    times = [row['t_ps'] for row in rows]
    index = bisect.bisect_right(times, origin) - 1
    require(index >= 0, 'capture begins after arm')
    first = dict(rows[index], t_ps=origin)
    return [first] + [row for row in rows[index+1:] if row['t_ps'] <= end]


def check_host_and_ownership(rows, origin, end):
    selected = clipped_rows(rows, origin, end)
    host = selected[0]['ui_in']
    require(all(row['ui_in'] == host for row in selected), 'host changed after arm')
    require(all(row['rst_n'] == row['ena'] == 1 for row in selected),
            'reset or disable after arm')
    require(all(row['uo_out'] & 128 == 0 for row in selected), 'public fault asserted after arm')
    require(all(row['uio_oe'] & ~(EVENT_MASK | UART_MASK) == 0 for row in selected),
            'output enabled outside event/UART ownership')
    # A disabled low event cannot masquerade as a valid driven pulse.  Once
    # event ownership begins, retain it throughout the recorded interval.
    enabling = next((row['t_ps'] for row in selected if row['uio_oe'] & EVENT_MASK), None)
    if enabling is not None:
        require(all(row['uio_oe'] & EVENT_MASK for row in selected if row['t_ps'] >= enabling),
                'event output enable dropped')
    return selected


def decode_i2c(rows):
    """Decode bytes/ACKs and actual ACK falling edges, including repeated START.

    The final rising edge used to form STOP or repeated START is a bus trailer,
    not a data bit.  A trailer may be removed only if it has no falling edge.
    """
    frames = []
    current = None
    for previous, row in zip(rows, rows[1:]):
        start = previous['scl'] == row['scl'] == 1 and previous['sda'] == 1 and row['sda'] == 0
        stop = previous['scl'] == row['scl'] == 1 and previous['sda'] == 0 and row['sda'] == 1
        if start or stop:
            if current is not None:
                pulses = current['pulses']
                if len(pulses) % 9 == 1:
                    require('fall_ps' not in pulses[-1], 'incomplete byte at bus boundary')
                    pulses.pop()
                require(pulses and len(pulses) % 9 == 0, 'incomplete I2C frame')
                require(all('fall_ps' in pulse for pulse in pulses), 'missing I2C falling edge')
                values, acks, ack_falls = [], [], []
                for index in range(0, len(pulses), 9):
                    values.append(sum(pulses[index+bit]['sda'] << (7-bit) for bit in range(8)))
                    acks.append(pulses[index+8]['sda'])
                    ack_falls.append(pulses[index+8]['fall_ps'])
                current.update(end_ps=row['t_ps'], bytes=values, acks=acks,
                               ack_falls_ps=ack_falls, end_kind='restart' if start else 'stop')
                frames.append(current)
            else:
                require(start, 'STOP without START')
            current = dict(start_ps=row['t_ps'], pulses=[]) if start else None
        elif current is not None and previous['scl'] == 0 and row['scl'] == 1:
            require(previous['sda'] == row['sda'], 'SDA changed on I2C sampling edge')
            current['pulses'].append(dict(rise_ps=row['t_ps'], sda=row['sda']))
        elif current is not None and previous['scl'] == 1 and row['scl'] == 0 and current['pulses']:
            require('fall_ps' not in current['pulses'][-1], 'duplicate I2C falling edge')
            current['pulses'][-1]['fall_ps'] = row['t_ps']
    require(current is None, 'unfinished I2C transfer')
    return frames


def find_anchors(frames):
    anchors = []
    for write, read_frame in zip(frames, frames[1:]):
        if (write['bytes'] == [0x40, 0x0e] and write['acks'] == [0, 0] and
                write['end_kind'] == 'restart' and
                write['end_ps'] == read_frame['start_ps'] and
                read_frame['bytes'][0] == 0x41 and read_frame['acks'][0] == 0):
            anchors.append(read_frame['ack_falls_ps'][0])
    return anchors


def event_edges(rows):
    return [(row['t_ps'], row['event']) for previous, row in zip(rows, rows[1:])
            if row['event'] != previous['event']]


def projection(rows, origin, end):
    selected = clipped_rows(rows, origin, end)
    def value(row):
        return ((row['uio_out'] >> 3) & 1, (row['uio_oe'] >> 3) & 1, row['uart'])
    previous = value(selected[0])
    result = [(0, *previous)]
    for row in selected[1:]:
        current = value(row)
        if current != previous:
            result.append((row['t_ps']-origin, *current))
            previous = current
    result.append((end-origin, *previous))
    return result


def input_projection(rows, origin, end):
    """Canonical full SDA/SCL trace; endpoint retains the observation duration."""
    selected = clipped_rows(rows, origin, end)
    previous = (selected[0]['sda'], selected[0]['scl'])
    result = [(0, *previous)]
    for row in selected[1:]:
        current = (row['sda'], row['scl'])
        if current != previous:
            result.append((row['t_ps']-origin, *current))
            previous = current
    result.append((end-origin, *previous))
    return result


def external_projection(rows, origin, end):
    """All externally supplied input changes, including IRQ, without outputs."""
    selected = clipped_rows(rows, origin, end)
    previous = selected[0]['external']
    result = [(0, previous)]
    for row in selected[1:]:
        if row['external'] != previous:
            previous = row['external']
            result.append((row['t_ps']-origin, previous))
    result.append((end-origin, previous))
    return result


def decode_uart(projected):
    """Decode mid-bit samples and independently verify every bit interval.

    UART is 8N1, LSB first.  The explicit inter-frame allowance is one bit;
    longer idle tails therefore cannot count as an ongoing concurrent UART.
    An incomplete final frame is checked but is not counted as complete.
    """
    times = [item[0] for item in projected]
    end = times[-1]
    def at(when):
        return projected[bisect.bisect_right(times, when)-1][1:]
    enabled = next((item[0] for item in projected if item[2]), None)
    require(enabled is not None and enabled <= ALLOWANCE_PS, 'UART enable missed startup bound')
    require(all(item[2] == 1 for item in projected if item[0] >= enabled), 'UART output enable dropped')
    edges = [(item[0], item[3]) for previous, item in zip(projected, projected[1:])
             if item[3] != previous[3]]
    falling = [when for when, level in edges if level == 0]
    require(falling, 'UART has no start bit')
    start = falling[0]
    require(0 < start and start-enabled <= UART_PERIOD_PS and at(enabled)[2] == 1,
            'UART did not start from enabled idle within one bit of enable')
    require(all(item[3] == 1 for item in projected if item[0] < start),
            'UART was not idle before first start')
    decoded = []
    partial = None
    maximum_idle = 0
    while start < end:
        expected = PAYLOAD[len(decoded) % len(PAYLOAD)]
        bits = [0] + [(expected >> index) & 1 for index in range(8)] + [1]
        observed_bits = []
        for index, expected_bit in enumerate(bits):
            lo = start + index*UART_PERIOD_PS
            hi = min(lo+UART_PERIOD_PS, end)
            if lo >= end:
                break
            actual = at(lo)
            require(actual[1:] == (1, expected_bit), 'UART bit boundary differs')
            require(all(item[2:] == (1, expected_bit) for item in projected if lo < item[0] < hi),
                    'UART glitch, edge displacement or output-enable change within bit')
            if lo + UART_PERIOD_PS//2 < end:
                observed_bits.append(at(lo + UART_PERIOD_PS//2)[2])
        frame_end = start + 10*UART_PERIOD_PS
        if frame_end > end:
            partial = dict(start_ps=start, observed_bit_count=len(observed_bits),
                           expected_byte=expected)
            break
        require(len(observed_bits) == 10 and observed_bits[0] == 0 and observed_bits[9] == 1,
                'UART framing error')
        byte = sum(observed_bits[index+1] << index for index in range(8))
        require(byte == expected, 'UART payload mismatch')
        decoded.append(byte)
        next_start = next((when for when in falling if when >= frame_end), None)
        idle_end = end if next_start is None else next_start
        require(idle_end-frame_end <= UART_PERIOD_PS, 'UART stopped or inter-frame gap exceeds one bit')
        require(all(item[2:] == (1, 1) for item in projected if frame_end <= item[0] < idle_end),
                'UART inter-frame idle changed')
        maximum_idle = max(maximum_idle, idle_end-frame_end)
        if next_start is None:
            break
        start = next_start
    require(len(decoded) >= len(PAYLOAD), 'UART capture does not contain one complete payload')
    return dict(complete_frames=len(decoded), complete_payloads=len(decoded)//len(PAYLOAD),
                decoded_hex=bytes(decoded).hex(), first_start_ps=falling[0], enabled_ps=enabled,
                partial_final_frame=partial, maximum_interframe_idle_ps=maximum_idle)


def audit(trace, isolated, contract=None):
    trace, isolated = read(trace), read(isolated)
    meta, rows = validate_trace(trace)
    reference_meta, reference_rows = validate_trace(isolated)
    contract = read(contract) if contract is not None else meta
    for field in ('delay_ps', 'width_ps', 'bit_period_ps', 'payload_hex', 'expect_target'):
        require(field in contract and meta[field] == contract[field], 'trace differs from contract: '+field)
    for field in ('delay_ps', 'width_ps', 'bit_period_ps', 'payload_hex', 'period_ps'):
        require(meta[field] == reference_meta[field], 'reference metadata differs: '+field)
    duration = meta['end_ps']-meta['armed_ps']
    require(duration == reference_meta['end_ps']-reference_meta['armed_ps'], 'UART reference duration differs')
    selected = check_host_and_ownership(rows, meta['armed_ps'], meta['end_ps'])
    reference = check_host_and_ownership(reference_rows, reference_meta['armed_ps'], reference_meta['end_ps'])
    require(selected[0]['sda'] == selected[0]['scl'] == 1 and selected[0]['event'] == 0,
            'arm requires idle bus and inactive event')
    require(all(row['sda'] == row['scl'] == 1 and row['event'] == 0 for row in reference),
            'isolated reference contains bus traffic or trigger event')
    inputs = input_projection(rows, meta['armed_ps'], meta['end_ps'])
    if 'input_sha256' in contract:
        require(digest(inputs) == contract['input_sha256'],
                'actual SDA/SCL transitions differ from frozen stimulus')
    external_inputs = external_projection(rows, meta['armed_ps'], meta['end_ps'])
    if 'external_sha256' in contract:
        require(digest(external_inputs) == contract['external_sha256'],
                'actual external inputs differ from frozen stimulus')
    frames = decode_i2c(selected)
    anchors = find_anchors(frames)
    changes = event_edges(selected)
    if meta['expect_target']:
        require(anchors, 'target register read absent from public I2C wires')
        anchor = anchors[0]
        require(len(changes) == 2 and [level for _, level in changes] == [1, 0],
                'missing, additional or incomplete event pulse')
        rise, fall = (item[0] for item in changes)
        require(anchor+meta['delay_ps'] <= rise <= anchor+meta['delay_ps']+ALLOWANCE_PS,
                'event onset outside target ACK-relative window')
        require(fall-rise == meta['width_ps'], 'event high duration differs from request')
        require(all(row['uio_oe'] & EVENT_MASK for row in selected if rise <= row['t_ps'] <= fall),
                'event edge was not actively driven')
    else:
        require(not anchors, 'no-target control contains a qualifying read')
        require(not changes and all(row['event'] == 0 for row in selected), 'false event in no-target control')
        anchor = rise = fall = None
    busy_uart = projection(rows, meta['armed_ps'], meta['end_ps'])
    idle_uart = projection(reference_rows, reference_meta['armed_ps'], reference_meta['end_ps'])
    require(busy_uart == idle_uart, 'busy/isolated UART latch, enable, edge time or duration differs')
    uart = decode_uart(busy_uart)
    if meta.get('uart_start_ps') is not None:
        require(meta['uart_start_ps'] == meta['armed_ps']+uart['first_start_ps'],
                'declared UART start differs from first public start edge')
    return dict(schema='short-pulse-comparison-wire-audit-v1', status='passed',
                scope='public-pin pulse/UART qualification; no Linux, binary, loader-image, silicon or productivity claim',
                trace_sha256=digest(trace), isolated_sha256=digest(isolated), contract_sha256=digest(contract),
                input_sha256=digest(inputs), input_contract_checked='input_sha256' in contract,
                external_sha256=digest(external_inputs),
                external_contract_checked='external_sha256' in contract,
                target_reads=len(anchors), i2c_frames=len(frames), anchor_ps=anchor,
                event_rise_ps=rise, event_fall_ps=fall,
                actual_width_ps=None if rise is None else fall-rise,
                actual_delay_ps=None if rise is None else rise-anchor,
                uart=dict(status='passed', exact_reference_match=True, duration_ps=duration,
                          normalized_rows=len(busy_uart), **uart))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('isolated', type=Path)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), 'refusing existing audit result')
    try:
        result = audit(args.trace, args.isolated, args.contract)
    except Exception as error:
        result = dict(schema='short-pulse-comparison-wire-audit-v1', status='failed', error=str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))
    if result['status'] != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
