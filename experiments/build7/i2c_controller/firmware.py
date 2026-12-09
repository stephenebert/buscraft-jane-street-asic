# SPDX-License-Identifier: Apache-2.0
"""Single-controller images for the frozen four-engine 50 MHz design."""
from tools import protocol_program as p

PROFILE = 'flex-quad-wide-v1'
HALF = 250
ADDRESS = 0x48
POINTER = 0x12


def combined():
    """Set the register pointer, repeat START, read three bytes, then report via RX."""
    a = p.Assembler(PROFILE, instruction_set=p.SHARED_INSTRUCTION_SET)
    # Reuse the production single-byte controller's exact START and TX/ACK primitives.
    p._i2c_start(a, HALF, 256)
    p._i2c_tx(a, ADDRESS << 1, HALF, 'address')
    p._i2c_tx(a, POINTER, HALF, 'pointer')

    delay = p.wait(HALF - 1)
    clock_up = (p.set_pin(1, 0, enable=True), p.wait_pin(1, 1), delay)
    clock_low = p.set_pin(1, 1, enable=True)
    release = p.set_pin(0, 0, enable=True)
    pull_low = p.set_pin(0, 1, enable=True)
    # SDA is released for ACK. Wait for it to return high before raising SCL.
    a.emit(p.wait_pin(0, 1), delay, *clock_up, pull_low, delay, clock_low)
    p._i2c_tx(a, ADDRESS << 1 | 1, HALF, 'read_address')
    for i in range(3):
        label = f'byte{i}'
        a.emit(release, p.count(8))
        a.label(label)
        a.emit(delay, *clock_up, p.in_bit(0), clock_low)
        a.branch('loop', label)
        # ACK, ACK, NACK. A separate SRAM location preserves every received byte.
        a.emit(pull_low if i < 2 else release, p.data_store(i), delay, *clock_up, clock_low)

    a.emit(pull_low, delay, *clock_up, release, delay)  # STOP
    for i in range(3):
        a.emit(p.data_load(i), p.pause())
    a.emit(p.halt())
    a.label('nack')
    # TX branches while SCL is still high. Complete the ninth clock, form
    # a real STOP and report an execution fault to distinguish a target NACK.
    a.emit(clock_low, pull_low, delay, *clock_up, release, delay, p.trap())
    return a.finish().words


def assemble(image):
    if image == 'write':
        return p.i2c_write_program(ADDRESS, POINTER, half_period=HALF, profile=PROFILE)
    if image == 'read':
        return p.i2c_read_program(ADDRESS, half_period=HALF, profile=PROFILE)
    if image == 'combined':
        return combined()
    raise ValueError(image)
