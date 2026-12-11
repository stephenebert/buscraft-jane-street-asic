"""One-engine AM230x receiver for the trial waveform."""

from report import report_tx
from tools import protocol_program as p


def assemble():
    asm = p.Assembler(profile="flex-quad-wide-v1", instruction_set="word16-v1")
    emit = asm.emit
    label = asm.label
    branch = asm.branch

    def jump_if(level, target):
        branch("jpin", target, pin=0, level=level)

    def poll_edge(name, level, polls, target):
        emit(p.count(polls))
        label(name)
        jump_if(level, target)
        branch("loop", name)

    def expect_edge(name, level, delay, polls):
        # Reject a transition before the window and time out after it.
        emit(p.wait(delay - 1))
        jump_if(level, "sync")
        poll_edge(name + "_poll", level, polls, name)
        branch("jmp", "sync")
        label(name)

    def receive_bit(name):
        expect_edge(name + "_rise", 1, 560, 59)
        emit(p.wait(299))
        jump_if(0, "sync")
        poll_edge(name + "_short_poll", 0, 54, name + "_zero")

        # The short window expired around cycle 411. Sample the one
        # while its high pulse is still active, then find its falling edge.
        jump_if(0, "sync")
        emit(p.in_bit(0))
        expect_edge(name + "_long_fall", 0, 405, 60)
        branch("jmp", name + "_done")

        label(name + "_zero")
        emit(p.in_bit(0))
        label(name + "_done")

    emit(p.set_pin(3, 1), p.direction(8))
    label("sync")
    emit(p.wait_pin(0, 1), p.wait_pin(0, 0))
    # Qualify the host low so that sensor and data pulses do not
    # become candidate starts while recovering from a bad frame.
    for _ in range(3):
        emit(p.wait(3999))
        jump_if(1, "sync")
    expect_edge("host_rise", 1, 2900, 95)
    expect_edge("sensor_start", 0, 315, 65)
    expect_edge("sensor_rise", 1, 935, 70)
    expect_edge("data_start", 0, 935, 70)

    for index, fixed in enumerate((0x01, None, 0x00, 0xE1)):
        name = f"byte_{index}"
        emit(p.acc_load(1))
        label(name)
        receive_bit(name)
        # Shift a sentinel once per bit. W saves the received byte
        # while the sentinel is copied to RX for the loop test.
        emit(p.crc_msb(0), p.word_load(), p.rx_from_acc(), p.skip_ne(0))
        branch("jmp", name + "_complete")
        emit(p.word_read())
        branch("jmp", name)
        label(name + "_complete")
        emit(p.word_read())
        if fixed is not None:
            emit(p.skip_ne(fixed))
            branch("jmp", name + "_valid")
            branch("jmp", "sync")
            label(name + "_valid")
        emit(p.data_store(index))

    # The saved bytes have zero in their upper halves. Sum them in W
    # and place the low half in ACC before shifting in the checksum.
    emit(p.word_clear())
    for index in range(4):
        emit(p.data_load(index), p.word_add())
    emit(p.word_read(), p.acc_load(0), p.acc_add_rx())
    for index in range(8):
        receive_bit(f"checksum_{index}")

    emit(p.acc_xor_rx(), p.rx_from_acc(), p.skip_ne(0))
    branch("jmp", "report")
    branch("jmp", "sync")

    label("report")
    emit(p.data_load(1), p.copy_rx())
    report_tx(asm)
    branch("jmp", "sync")
    return asm.finish().words
