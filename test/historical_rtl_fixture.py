# SPDX-License-Identifier: Apache-2.0
"""Exact committed RTL copies for historical tests, including source ZIP users.

These paths preserve previously qualified circuits. They never substitute for
the current src/ implementation or authorize it to inherit historical results.
"""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BYTEOPS40 = {
    'flex_core.v': ('experiments/hardware_extension/rtl/flex_core.v',
        'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'),
    'flex_loader.v': ('experiments/pin_routing/rtl/flex_loader.v',
        '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325'),
    'flex_top.v': ('experiments/pin_routing/rtl/flex_top.v',
        '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46'),
}
ROUTING20 = dict(BYTEOPS40, **{'flex_core.v': (
    'experiments/flexibility/rtl/flex_core.v',
    '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4')})


def _source(name, files):
    if name.startswith('src/'):
        name = name[4:]
    path, expected = files[name]
    source = ROOT / path
    if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
        raise ValueError('Historical RTL fixture changed: ' + path)
    return source


def byteops40_source(name):
    return _source(name, BYTEOPS40)


def routing20_source(name):
    return _source(name, ROUTING20)
