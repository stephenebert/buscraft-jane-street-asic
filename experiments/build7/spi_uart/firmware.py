# SPDX-License-Identifier: Apache-2.0
"""Controller and duplex fixtures for Build 7. The peer bytes are never assembled."""
from tools import protocol_program as p
from tools.hardware_profile import WIDE
from tools.uart_program import uart_program


def report(a, size):
    # Keep all loader traffic outside the transfer. Each RESUME advances
    # to the next saved byte, then one final RESUME halts.
    for i in range(size):
        a.emit(p.data_load(i), p.pause())
    a.emit(p.halt())
    return a.finish().words


def aligned_spi(data, half):
    a = p.Assembler(WIDE, instruction_set=p.SHARED_INSTRUCTION_SET)
    a.emit(p.out(8), p.direction(13), p.limit(256))
    for i, byte in enumerate(data):
        a.emit(p.load(p.reverse_byte(byte)), p.count(8))
        if i == 0:
            a.emit(p.set_pin(3, 0))
        a.label(str(i))
        # IN sees the synchronized pad from two clocks ago. Place it
        # two clocks after SCK rises, then spend the remaining high time.
        a.emit(p.shift(0), p.wait(half - 4), p.set_pin(2, 1),
               p.wait(0), p.in_bit(1), p.wait(half - 4), p.set_pin(2, 0))
        a.branch("loop", str(i))
        if i == len(data) - 1:
            a.emit(p.wait(half - 2), p.set_pin(3, 1))
        if len(data) == 1:
            a.emit(p.pause(), p.halt())
            return a.finish().words
        a.emit(p.data_store(i))
    return report(a, len(data))


def receiver(size, period):
    a = p.Assembler(WIDE, instruction_set=p.SHARED_INSTRUCTION_SET)
    a.emit(p.direction(0), p.limit(256))
    for i in range(size):
        start, bits, stop = [f'{name}{i}' for name in ('start', 'bits', 'stop')]
        a.emit(p.wait_pin(0, 1), p.wait_pin(0, 0), p.wait(period // 2 - 2))
        a.branch('jpin', start, 0, 0)
        a.emit(p.trap())
        a.label(start)
        a.emit(p.count(8), p.wait(period - 3))
        a.label(bits)
        a.emit(p.in_bit(0, right=True), p.wait(period - 3))
        a.branch('loop', bits)
        a.branch('jpin', stop, 0, 1)
        a.emit(p.trap())
        a.label(stop)
        a.emit(p.data_store(i))
    return report(a, size)


def images(role, data):
    if role == 'spi':
        return [p.spi_master_program(data[0], half_period=10, profile=WIDE)]
    if role in ('aligned', 'burst'):
        return [aligned_spi(data, 10)]
    if role == 'uart':
        return [uart_program(data, 50, WIDE), receiver(len(data), 50)]
    raise ValueError(role)
