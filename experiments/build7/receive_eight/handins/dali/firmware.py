"""Single-engine DALI receiver and short-address-zero responder."""
from tools import protocol_program as p


HALF = 20_833
QUARTER = HALF // 4
DTR0 = 0
FORWARD_DATA = 1


def assemble():
    asm = p.Assembler("flex-quad-wide-v1", instruction_set="word16-v1")
    emit = asm.emit

    def delay(clocks):
        """Spend exactly clocks cycles in WAIT instructions."""
        while clocks:
            span = min(clocks, 4096)
            emit(p.wait(span - 1))
            clocks -= span

    def reject_level(level):
        asm.branch("jpin", "recover", pin=0, level=level)

    def byte(label, final_gap):
        """Decode eight bits starting one quarter into the first half."""
        asm.label(label)
        asm.branch("jpin", label + "_high", pin=0, level=1)

        for first in (0, 1):
            if first:
                asm.label(label + "_high")
            delay(2 * QUARTER - 1)
            reject_level(1 - first)
            delay(HALF - 2 * QUARTER - 1)
            reject_level(first)
            delay(2 * QUARTER - 1)
            reject_level(first)
            emit(p.in_bit(0))
            asm.branch("jmp", label + "_advance")

        # The last sample is just before the end of the second half.
        # Exit early on the final bit so stop validation can start sooner.
        asm.label(label + "_advance")
        asm.branch("loop", label + "_repeat")
        delay(final_gap - 5)
        asm.branch("jmp", label + "_end")
        asm.label(label + "_repeat")
        delay(HALF - 2 * QUARTER - 5)
        asm.branch("jmp", label)
        asm.label(label + "_end")

    def high_window(label, samples, spacing, failure):
        """Check high samples separated by spacing clocks."""
        emit(p.count(samples))
        asm.label(label)
        asm.branch("jpin", failure, pin=0, level=0)
        delay(spacing - 2)
        asm.branch("loop", label)

    emit(p.direction(0), p.out(0), p.wait_pin(0, 1))
    asm.label("listen")
    emit(p.wait_pin(0, 0))
    delay(QUARTER - 1)
    reject_level(1)
    delay(2 * QUARTER - 1)
    reject_level(1)
    delay(HALF - 2 * QUARTER - 1)
    reject_level(0)
    delay(2 * QUARTER - 1)
    reject_level(0)
    delay(HALF - 2 * QUARTER - 2)
    emit(p.count(8))
    byte("address", HALF - 2 * QUARTER - 2)
    emit(p.word_load(), p.count(8))
    byte("data", HALF - 3 * QUARTER + 32)

    # Sample from near the start of the four high stop halves through
    # their end before committing a load or allowing a reply.
    high_window("stop", 255, 327, "recover")
    emit(p.data_store(FORWARD_DATA), p.word_read(), p.skip_ne(0xA3))
    asm.branch("jmp", "load_dtr")
    emit(p.skip_ne(0x01))
    asm.branch("jmp", "query_address")
    asm.branch("jmp", "listen")

    asm.label("load_dtr")
    emit(p.data_load(FORWARD_DATA), p.acc_load(1), p.data_store(DTR0))
    asm.branch("jmp", "listen")

    asm.label("query_address")
    emit(p.data_load(FORWARD_DATA), p.skip_ne(0x98))
    asm.branch("jmp", "query_dtr")
    asm.branch("jmp", "listen")

    asm.label("query_dtr")
    emit(p.data_load(DTR0), p.rx_from_acc(), p.skip_ne(1))
    asm.branch("jmp", "reply")
    asm.branch("jmp", "listen")

    asm.label("reply")
    high_window("turnaround", 208, 1000, "recover")
    emit(p.data_load(DTR0), p.acc_load(0), p.acc_xor_rx(), p.count(8))
    reject_level(0)

    # Start bit: pull low, then release. The data latch stays zero.
    emit(p.direction(1))
    delay(HALF - 1)
    emit(p.direction(0))
    delay(HALF - 3)

    asm.label("send_bit")
    # Rotate the next MSB into ACC bit zero. Reload TX for the other half
    # so both directions come from the same bit.
    emit(p.crc_msb(1), p.tx_from_acc(), p.shift(0, enable=True))
    delay(HALF - 2)
    emit(p.tx_from_acc(), p.shift(0, enable=True, invert=True))
    delay(HALF - 4)
    asm.branch("loop", "send_bit")
    delay(2)
    emit(p.direction(0))
    delay(4 * HALF - 1)
    asm.branch("jmp", "listen")

    asm.label("recover")
    high_window("quiet", 245, 256, "recover")
    asm.branch("jmp", "listen")
    return asm.finish().words
