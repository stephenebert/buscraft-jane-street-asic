# SPDX-License-Identifier: Apache-2.0
"""Bounded three-byte ACK target; new firmware, unchanged flex-v3 hardware."""
from tools.protocol_program import (Assembler, out, direction, wait_pin, count,
    in_bit, limit, pause, wait, halt)


def firmware(clock_hz=20_000_000):
    """Keep the 16 ms deadline and 156250-baud peer at either declared clock.

    Selecting 40 MHz is an operator declaration for the experimental candidate,
    not a hardware-capability readback. The default image is unchanged.
    """
    if type(clock_hz) is not int or clock_hz not in (20_000_000, 40_000_000):
        raise ValueError('clock_hz must be 20000000 or 40000000')
    factor = clock_hz // 20_000_000
    p=Assembler('flex-v3')
    p.emit(out(0), direction(0), wait_pin(0,1), wait_pin(1,1), wait_pin(0,0), wait_pin(1,0))
    for stage in range(3):
        p.emit(count(8))
        p.label('bits'+str(stage))
        p.emit(wait_pin(1,1), in_bit(0), wait_pin(1,0))
        p.branch('loop','bits'+str(stage))
        # Hold before ACK; expiration leaves SDA high so controller sees NACK.
        p.emit(direction(2))
        if stage==0: p.emit(limit(1250 * factor))  # one 16ms budget, after physical hold
        p.label('decision'+str(stage))
        p.emit(pause(), direction(3), wait(5 * factor - 1), direction(1),
               wait_pin(1,1), wait_pin(1,0), wait(5 * factor - 1), direction(0))
    p.emit(halt())
    transaction=p.finish()
    # Preserve wall-clock bit time, including loop/setup at the stop boundary.
    bit_clocks = 128 * factor
    uart=[0xB001,0x4055,0x6008,0x1000,wait(bit_clocks-2),0x5000,wait(bit_clocks-3),0x7005,
          0x1001,wait(bit_clocks-5),0x3001]
    return dict(engines=[dict(words=uart),dict(words=transaction.words,labels=transaction.labels)],
                clock_hz=clock_hz,deadline_ps=16_000_000_000,
                routes=[0x520b,0x20ce],word_bits=16,capacity=128,
                host_approval='one public RESUME command',extra_loopback=False)
