# SPDX-License-Identifier: Apache-2.0
"""One keyed International Morse numeral, x modulo ten, with a 10 us dot.

The two five-element codes are expanded at assembly. Pad 0 is the active-high
keying envelope only. A seven-unit word gap terminates the longest numeral.
"""
from .interface import dual, pulse

UNIT = 500
OPTIONS = {"timeunit": UNIT / 50_000_000}
END_NS = 280_000
DIGITS = ("-----", ".----", "..---", "...--", "....-",
          ".....", "-....", "--...", "---..", "----.")


def emit(p, x, prefix):
    for mark in DIGITS[x % 10]:
        pulse(p, 0, UNIT)
        pulse(p, 1, UNIT if mark == "." else 3 * UNIT)
    pulse(p, 0, 1)


def build(a, b):
    return dual(a, b, 1, 0, emit)
