# SPDX-License-Identifier: Apache-2.0
"""Grade from pins alone, including line ownership, time and deliberately damaged replies."""
from bisect import bisect_right
from itertools import groupby

from ..blind.run import require


def check(peer, rows):
    times = [r[0] for r in rows]
    require(times[0] == 0 and times[-1] == peer.t and times == sorted(times), 'coverage')
    for t, h, d, pads, oe in rows:
        require(oe in (0, 2) and not d & oe, 'contention or unrelated drive')
        require(not ((pads ^ h) & ~oe), 'incorrect input')
        require(peer.role != 'i2c' or not pads & oe, 'active high I2C')
    # Every sampled symbol must have a stable drive/value from 100 ns before
    # through 100 ns after its rising edge, or through the entire I2C high phase.
    for t, want in peer.samples:
        a = bisect_right(times, t-100)-1
        b = bisect_right(times, t+(1099 if peer.role == 'i2c' else 100))
        for _, _, _, pads, oe in rows[a:b]:
            actual = str((pads >> 1) & 1) if oe else 'z'
            require(actual == want, f'{t} ns expected {want}, saw {actual}')
    require(rows[0][4] == rows[-1][4] == 0, 'line held at boundary')
    # Reject any superfluous enable pulse outside a legitimate reply.
    starts = [t for t, want in peer.samples if want != 'z']
    for driven, group in groupby(rows, lambda r: bool(r[4])):
        at = [r[0] for r in group]
        if driven:
            end = bisect_right(times, at[-1])
            require(end < len(times) and any(at[0] <= t < times[end] for t in starts),
                    'stray drive pulse')
    return {'samples': len(peer.samples), 'driven_samples': len(starts),
            'events': len(rows), 'duration_ns': peer.t}


def score(peer, rows):
    report = check(peer, rows)
    active = [t for t, want in peer.samples if want != 'z']
    for t in (active[0], active[len(active)//2], active[-1]):
        changed = rows.copy()
        i = bisect_right([r[0] for r in rows], t)-1
        time, h, d, pads, oe = changed[i]
        require(oe == 2, 'mutation site')
        changed[i] = (time, h, d, pads ^ 2, oe)
        try:
            check(peer, changed)
        except ValueError:
            continue
        raise ValueError('accepted corrupted reply')
    report['corruptions_rejected'] = 3
    return report
