"""ATA5577C direct-access receiver and Manchester transmitter."""

from tools import protocol_program as p

FIELD = 0
TAG = 1
FIELD_CLOCKS = 400
HALF_CLOCKS = 16 * FIELD_CLOCKS


def assemble():
    asm = p.Assembler("flex-quad-wide-v1", instruction_set="word16-v1")
    emit = asm.emit
    label = asm.label

    def jump(destination):
        asm.branch("jmp", destination)

    def field_is(level, destination):
        asm.branch("jpin", destination, pin=FIELD, level=level)

    def poll_field(label_name, level, destination):
        # WAIT, pin branch and loop decrement span one field clock.
        label(label_name)
        emit(p.wait(FIELD_CLOCKS - 3))
        field_is(level, destination)
        asm.branch("loop", label_name)

    def hold_half(overhead):
        # Include the surrounding output and control instructions in the cell.
        # Poll every four field clocks so an interruption is seen within eight.
        quarter = HALF_CLOCKS // 4
        for section in range(4):
            trim = overhead if section == 3 else 0
            emit(p.wait(quarter - 2 - trim))
            field_is(0, "start_gap")

    label("idle")
    emit(p.direction(0), p.set_pin(TAG, 0), p.wait_pin(FIELD, 0))
    label("start_gap")
    emit(p.direction(0), p.set_pin(TAG, 0), p.wait(4095), p.wait(3903))
    field_is(1, "idle")

    label("start_rise")
    emit(p.wait_pin(FIELD, 1), p.acc_load(0), p.rx_from_acc())

    for bit in range(6):
        label(f"bit_{bit}")
        emit(p.count(40))
        poll_field(f"short_{bit}", 0, f"zero_{bit}")
        # The field is still high after the zero window. Capture a one
        # while the field is present, then wait for its write gap.
        emit(p.in_bit(FIELD), p.count(24))
        poll_field(f"long_{bit}", 0, f"gap_{bit}")
        jump("short_frame" if bit == 3 else "idle")

        label(f"zero_{bit}")
        emit(p.in_bit(FIELD))
        label(f"gap_{bit}")
        emit(p.count(20))
        next_bit = f"bit_{bit + 1}" if bit < 5 else "direct_access"
        poll_field(f"gap_poll_{bit}", 1, next_bit)
        jump("start_rise")

    label("direct_access")
    for address in range(2, 7):
        emit(p.skip_ne(0b100000 | address))
        jump("select_block")
    jump("idle")

    label("select_block")
    # RX contains 0x20 | address, so XOR 0x85 gives address XOR 0xA5.
    emit(p.acc_load(0x85), p.acc_xor_rx(), p.rx_from_acc(), p.count(88))
    jump("acquire")

    label("short_frame")
    # The fourth bit was tentatively sampled high before its gap timed out.
    # 100 shifted left with that tentative one is 1001.
    emit(p.skip_ne(0b1001))
    jump("regular_read")
    jump("idle")

    label("regular_read")
    emit(p.acc_load(0), p.rx_from_acc(), p.count(24))

    label("acquire")
    emit(p.wait(FIELD_CLOCKS - 3))
    field_is(0, "start_gap")
    asm.branch("loop", "acquire")

    emit(p.count(24), p.direction(1 << TAG))
    label("leading_zero")
    emit(p.set_pin(TAG, 1))
    hold_half(overhead=1)
    emit(p.set_pin(TAG, 0))
    hold_half(overhead=2)
    asm.branch("loop", "leading_zero")

    # The leading zero loop's final low half ends at the first payload
    # bit boundary, apart from the two instructions that prepare TX.
    emit(p.copy_rx(reverse=True), p.count(8))
    label("payload_bit")
    emit(p.shift(TAG, invert=True))
    hold_half(overhead=2)
    # The driven first half has been stable long enough to read it back
    # through the input synchronizer and drive its complement.
    asm.branch("jpin", "second_low", pin=TAG, level=1)
    emit(p.set_pin(TAG, 1))
    jump("hold_second")
    label("second_low")
    emit(p.set_pin(TAG, 0), p.wait(0))
    label("hold_second")
    hold_half(overhead=3)
    asm.branch("loop", "payload_bit")
    jump("idle")

    return asm.finish().words
