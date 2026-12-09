# SPDX-License-Identifier: Apache-2.0
"""Clock selection and observation checks shared by the normal build tests."""


def period_ps(value):
    if value not in ('20000', '25000', '50000'):
        raise ValueError('BUSCRAFT_CLOCK_PERIOD_PS must be 20000, 25000 or 50000')
    return int(value)


def check_edges(edges, start, end, period, count=8):
    expected = [start + period // 2 + i * period for i in range(count)]
    if edges != expected or end - start != count * period:
        raise AssertionError('Observed project clock cadence or complete interval differs')
    return dict(period_ps=period, edges=len(edges), start_ps=start, end_ps=end)
