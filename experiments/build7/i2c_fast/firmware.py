# SPDX-License-Identifier: Apache-2.0
"""One-engine Fast-mode register read. Each tick is 20 ns on Build 7."""

from tools import protocol_program as p

LOW = 70
HIGH = 55
SDA, SCL = 0, 1


def delay(cycles):
    return p.wait(cycles - 1)


def combined(guard=0, *, adaptive=False):
    """Set a register pointer and read three bytes with a repeated START."""
    a = p.Assembler("flex-quad-wide-v1", instruction_set=p.WORD_INSTRUCTION_SET)
    pull = p.set_pin(SDA, 1, enable=True)
    release = p.set_pin(SDA, 0, enable=True)
    lower = p.set_pin(SCL, 1, enable=True)
    raise_scl = p.set_pin(SCL, 0, enable=True)

    def rise(trailing):
        # SDA changes 16 clocks after SCL falls. Count the release edge
        # and the three clocks to observe SCL high through the synchronizer.
        a.emit(delay(LOW - 17 + guard), raise_scl)
        if adaptive:
            # On the usual third clock, test the synchronized line. If it
            # is still low, wait for release and add a full clock to absorb
            # uncertainty in the time of the target's edge.
            high = f"high_{len(a.words)}"
            a.emit(delay(2))
            a.branch("jpin", high, SCL, 1)
            a.emit(p.wait_pin(SCL, 1), delay(1))
            a.label(high)
        else:
            a.emit(p.wait_pin(SCL, 1))
        a.emit(delay(HIGH - 4 - trailing))

    def transmit(byte, label):
        # COUNT is preloaded on the preceding high. LOAD and LOOP each
        # take one clock before the common data setup sequence.
        a.emit(p.load(p.reverse_byte(byte)))
        a.label(label)
        a.emit(delay(14), p.shift(SDA, enable=True, invert=True))
        rise(0)
        a.emit(lower)
        a.branch("loop", label)
        a.emit(delay(14), release)
        rise(2)
        a.branch("jpin", "abort", SDA, 1)
        a.emit(p.count(8), lower)

    a.emit(
        p.out(0),
        p.direction(0),
        p.limit(256),
        p.acc_load(0),
        p.wait_pin(SDA, 1),
        p.wait_pin(SCL, 1),
        delay(70),
        pull,
        delay(53),
        p.count(8),
        lower,
    )
    transmit(0x90, "address")
    transmit(0x12, "pointer")
    # SDA was released for ACK. Let the target release it before Sr.
    a.emit(
        delay(68),
        p.wait_pin(SDA, 1),
        raise_scl,
        p.wait_pin(SCL, 1),
        delay(51),
        pull,
        delay(53),
        p.count(8),
        lower,
    )
    transmit(0x91, "read_address")
    for i in range(3):
        label = f"rx{i}"
        a.emit(delay(1))
        a.label(label)
        a.emit(delay(14), release)
        rise(1)
        a.emit(p.in_bit(SDA), lower)
        a.branch("loop", label)
        # The first byte goes into A. After the second, W holds A:RX.
        # Keeping the third in RX avoids a variable SRAM grant during SCL.
        save = (p.acc_xor_rx(), p.word_load(), delay(1))[i]
        a.emit(delay(13), save, release if i == 2 else pull)
        rise(1)
        a.emit(p.count(8), lower)

    def stop():
        a.emit(delay(15), pull)
        rise(0)
        a.emit(release, delay(70))

    stop()
    a.emit(
        p.acc_load(0),
        p.data_store(2),
        p.word_read(),
        p.acc_load(0),
        p.data_store(1),
        p.word_read(),
        p.rx_from_acc(),
        p.acc_load(0),
        p.data_store(0),
    )
    for i in range(3):
        a.emit(p.data_load(i), p.pause())
    a.emit(p.halt())
    a.label("abort")
    a.emit(delay(1), lower)
    stop()
    a.emit(p.trap())
    return a.finish().words
