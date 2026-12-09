# SPDX-License-Identifier: Apache-2.0
"""Replay OpenSTA's separate binary32 accumulations in final netlist order."""

from ctypes import c_float
from hashlib import sha256
import math
import re
import struct

IMAGE = 'ghcr.io/librelane/librelane@sha256:af2405f5d48d8fe14d406ecce913811177a95e365e3b625859677307cace2469'
INSTANCES = 84194
TERMS = ('internal', 'switching', 'leakage')
GROUPS = ('Sequential', 'Clock', 'Combinational', 'Macro', 'Pad')
CODES = {
    ord('K'): 'Clock',
    ord('A'): 'Clock',
    ord('C'): 'Combinational',
    ord('S'): 'Sequential',
    ord('M'): 'Macro',
}
MAP_HASH = 'b9ea6efed51b066ec1542a45fcf442ba9322edb077ef923e8eebefeb48342ebb'
TRIPLE = struct.Struct('<fff')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def f32(x):
    return c_float(x).value


def total(a, b, c):
    return f32(f32(a + b) + c)


def inventory(netlist):
    """The group mapping is specific to this flattened, hash-checked design."""
    names = {}
    for cell, name in re.findall(r'^\s*(sg13cmos5l_\w+|RM_\w+)\s+(\S+)\s*\(', netlist, re.M):
        name = name.removeprefix('\\')
        require(name not in names, 'duplicate netlist instance')
        if cell.startswith('RM_'):
            code = 'M'
        elif cell == 'sg13cmos5l_dfrbpq_1':
            code = 'S'
        elif cell == 'sg13cmos5l_antennanp':
            code = 'A'
        elif name.startswith(('clk', 'delaybuf_')) or cell.startswith(
            ('sg13cmos5l_decap_', 'sg13cmos5l_fill_')
        ):
            # OpenSTA also puts cells without outputs in its clock group.
            code = 'K'
        else:
            code = 'C'
        names[name] = code
    require(len(names) == INSTANCES, 'netlist inventory')
    mapping = ''.join(names.values()).encode()
    require(sha256(mapping).hexdigest() == MAP_HASH, 'group map')
    return names, mapping


def pack(names, rows):
    """Check every printed row, then store its three terms in source order."""
    require(len(rows) == INSTANCES, 'row count')
    values = {}
    for row in rows:
        require(set(row) == {'name', *TERMS, 'total'}, 'instance schema')
        name = row['name']
        require(name in names and name not in values, 'unknown or repeated instance')
        terms = [f32(row[k]) for k in TERMS]
        require(total(*terms) == f32(row['total']), 'instance subtotal')
        values[name] = TRIPLE.pack(*terms)
    return b''.join(values[n] for n in names)


def reconcile(mapping, packed, report):
    """Require exact binary32 agreement. Also report a stable sum for comparison."""
    require(
        len(mapping) == INSTANCES and sha256(mapping).hexdigest() == MAP_HASH,
        'unexpected instance groups',
    )
    require(len(packed) == INSTANCES * TRIPLE.size, 'instance record length')
    sums = {g: [0.0, 0.0, 0.0] for g in (*GROUPS, 'Total')}
    stable = [[], [], []]
    signed = 0
    for code, terms in zip(mapping, TRIPLE.iter_unpack(packed)):
        a, b, c = terms
        require(
            all(map(math.isfinite, terms)) and b >= 0 and c >= 0 and total(a, b, c) >= 0,
            'invalid instance power',
        )
        if a < 0:
            require(code == ord('A'), 'negative internal power outside antenna model')
            signed += 1
        group = sums[CODES[code]]
        whole = sums['Total']
        for i, value in enumerate(terms):
            stable[i].append(value)
            group[i] = f32(group[i] + value)
            whole[i] = f32(whole[i] + value)
    for name, values in sums.items():
        row = report[name]
        require(
            values == [f32(row[k]) for k in TERMS] and total(*values) == f32(row['total']),
            'accumulation mismatch in ' + name,
        )
    reference = [math.fsum(column) for column in stable]
    return dict(
        stable_watts=dict(zip(TERMS, reference), total=math.fsum(reference)),
        signed_antenna_terms=signed,
    )
