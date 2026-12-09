# SPDX-License-Identifier: Apache-2.0
"""Pico MicroPython entry point. Never run this simulated wiring on a board."""
import sys
from machine import Pin, mem32
from time import sleep_ms
from diagnostic_host import WideLink
from flex_host import CommandRejected, HostError
from images import programs

# GP0..7 and GP8..15 carry UI and UO. The fixture pauses the ASIC
# between requests. GP16, GP17 and GP18 are simulation controls only.
for index in range(19):
    if 8 <= index < 16:
        Pin(index, Pin.IN)
    else:
        Pin(index, Pin.OUT, value=0)
SIO_IN = 0xD0000004
SIO_OUT = 0xD0000010
SIO_XOR = 0xD000001C


def write_ui(value):
    mem32[SIO_XOR] = (mem32[SIO_OUT] & 255) ^ value


def read_uo():
    return (mem32[SIO_IN] >> 8) & 255


def advance(n):
    if n not in (1, 2):
        raise ValueError(n)
    mem32[SIO_XOR] = 1 << (15 + n)


def run():
    link = WideLink(write_ui, read_uo, advance)
    engines = [link.engine(n) for n in range(4)]
    first = engines[0]
    print('IDENTITY %04X' % first.identify()['build_profile'])
    # Engine 0 already owns pad 0. Engine 1 must not be able to reserve it.
    try:
        engines[1].configure_pins((0, 1, 2, 3), 1)
    except CommandRejected:
        if not engines[1].status()['loader_error']:
            raise RuntimeError('missing loader error')
        engines[1].stop()
        print('CONFLICT REJECTED')
    else:
        raise RuntimeError('route conflict accepted')

    for i, route in enumerate((0x3290, 0x0c10, 0x65b2, 0x000f)):
        nibbles = tuple((route >> (4*k)) & 15 for k in range(4))
        engine = engines[i]
        engine.configure_pins(tuple(x & 7 for x in nibbles),
                              sum((x >> 3) << k for k, x in enumerate(nibbles)))
        result = engine.replace_verified(programs[i])
        print('ENGINE %d PROFILE %04X WORDS %d SLOTS %d' % (
            i, result['identity']['build_profile'], result['words_loaded'],
            result['slots_verified']))
    # Check a deliberately wrong expected word. No image contents change.
    try:
        first.verify_program((programs[0][0] ^ 1,) + programs[0][1:])
    except HostError as exc:
        if str(exc) != 'instruction readback differs at address 0':
            raise
        print('MISMATCH REJECTED')
    else:
        raise RuntimeError('wrong image passed')
    for i in (3, 2, 1, 0):
        engines[i].start()
    mem32[SIO_XOR] = 1 << 18
    for i, engine in enumerate(engines):
        if engine.status()['raw'] & 0xfe != 0x20:
            raise RuntimeError('engine not running', i)
    for engine in engines:
        engine.stop()
    print('STOPPED 4 FRAMES %d COMMANDS %d' % (link.frames, link.commands))


sleep_ms(500)
print('PICO', sys.implementation.name, sys.version)
try:
    run()
except Exception as exc:
    sys.print_exception(exc)
    print('PICO FAIL')
else:
    print('PICO PASS')
