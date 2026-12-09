# SPDX-License-Identifier: Apache-2.0
"""SENT fast-channel transmitter with live message and fault selection."""
from tools.hardware_profile import WIDE
from tools.protocol_program import Assembler, direction, limit, out, wait, wait_pin

TICK = 150  # 3 us at 50 MHz
SELECT, FAULT, RUN = 1, 2, 3


def checksum(data):
    # Microchip DS70005145B, Example 4-1. Status is outside this checksum.
    table = (0, 13, 7, 10, 14, 3, 9, 4, 1, 12, 6, 11, 15, 2, 8, 5)
    crc = 5
    for nibble in data:
        crc = table[crc] ^ nibble
    return table[crc]  # trailing zero


def assemble(seed: bytes) -> list:
    p = Assembler(WIDE)
    # UIO0 has a zero latch. Only its direction changes. Wait indefinitely
    # with the pin released until RUN rises, including after the last pulse.
    p.emit(limit(0), out(0), direction(0))
    p.label("idle")
    p.emit(wait_pin(RUN, 1))
    p.label("sync")
    p.emit(direction(1), wait(5 * TICK - 2), direction(0))
    p.branch("jpin", "idle", RUN, 0)
    p.branch("jpin", "B", SELECT, 1)
    a, b = seed[1:3]
    for name, sample in (("A", a), ("B", b if a != b else b ^ 1)):
        data = [n for x in (sample, seed[3], seed[4]) for n in (x >> 4, x & 15)]
        p.label(name)
        p.branch("jpin", name + "_fault", FAULT, 1)
        p.branch("jmp", name + "_clean")
        for fault in (True, False):
            p.label(name + ("_fault" if fault else "_clean"))
            if fault:
                p.emit(wait(0))  # balance the jump on the clean path
            # Sync high includes release, four control clocks and two waits.
            p.emit(wait(4095), wait(51 * TICK - 5 - 4096 - 1))
            for index, value in enumerate([0, *data, checksum(data) ^ int(fault)]):
                p.emit(direction(1), wait(5 * TICK - 2), direction(0))
                # The final high time includes the jump to the next falling edge.
                p.emit(wait((7 + value) * TICK - 2 - int(index == 7)))
            p.branch("jmp", "sync")
    return p.finish().words
