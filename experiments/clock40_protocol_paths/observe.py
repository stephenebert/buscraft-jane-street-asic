# SPDX-License-Identifier: Apache-2.0
"""Independent clock coverage and peer-pin comparison for protocol migration."""
import csv
import hashlib
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def clock_coverage(path, period_ps, start_ps, end_ps):
    require(type(period_ps) is int and period_ps in (25000, 50000), 'invalid project clock')
    require(type(start_ps) is int and type(end_ps) is int and end_ps > start_ps, 'invalid capture bounds')
    first = last = None
    count = 0
    with Path(path).open() as stream:
        require(stream.readline().strip() == 'time_ps', 'clock CSV header differs')
        for line in stream:
            require(line.strip().isdigit(), 'clock timestamp is not an integer')
            value = int(line)
            if first is None:
                first = value
            else:
                require(value - last == period_ps, 'clock cadence differs')
            last = value
            count += 1
    require(count >= 100, 'clock observation too short')
    require(start_ps <= first <= last <= end_ps, 'clock observation outside capture')
    require(first - start_ps <= period_ps and end_ps - last <= period_ps,
            'clock observation omits capture prefix or tail')
    require(last - first == (count-1) * period_ps, 'clock interval differs')
    return dict(first_ps=first, last_ps=last, rises=count, period_ps=period_ps,
                capture_start_ps=start_ps, capture_end_ps=end_ps,
                sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest())


def pin_rows(path):
    with Path(path).open() as stream:
        rows = [{k:int(v, 10 if k=='time_ns' else 16) for k,v in row.items()}
                for row in csv.DictReader(stream)]
    require(len(rows)>2, 'missing public pin trace')
    require(all(b['time_ns'] >= a['time_ns'] for a,b in zip(rows,rows[1:])), 'pin time goes backwards')
    return rows


def uart_projection(rows, pin):
    result = []
    for row in rows:
        state = (row['pins'] >> pin & 1, row['oe'] >> pin & 1)
        if not result or state != tuple(result[-1][1:]):
            result.append([row['time_ns'], *state])
    return result


def compare_peer(busy, isolated, pin):
    a, b = pin_rows(busy), pin_rows(isolated)
    require((a[0]['time_ns'], a[-1]['time_ns']) == (b[0]['time_ns'], b[-1]['time_ns']),
            'peer comparison covers different full intervals')
    pa, pb = uart_projection(a,pin), uart_projection(b,pin)
    require(pa == pb, 'peer output or enable trace differs')
    require(len(pa)>20, 'peer trace has no sustained activity')
    return dict(start_ns=a[0]['time_ns'], end_ns=a[-1]['time_ns'], transitions=len(pa),
                exact_output_and_enable_timing=True)
