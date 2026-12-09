# SPDX-License-Identifier: Apache-2.0
"""PXX1 pulse transport for the frozen 50 MHz, four-engine layout."""
from tools import protocol_program as op
from tools.hardware_profile import WIDE

LINE, DATA, CLOCK, FEEDBACK = range(4)

# Shared SRAM holds the 16 payload bytes followed by the computed CRC.
QUEUE_HEAD, INDEX, HIGH, ONES, SENT = range(18, 23)


def column(bit):
    """Reflected CCITT table contribution of one input bit."""
    value = 1 << bit
    for _ in range(8):
        value = (value >> 1) ^ (0x8408 if value & 1 else 0)
    return value


def assemble():
    program = op.Assembler(WIDE, instruction_set=op.WORD_INSTRUCTION_SET)
    emit, label, branch = program.emit, program.label, program.branch
    low, high = op.set_pin(LINE, 0), op.set_pin(LINE, 1)

    def receive_shifter():
        # Pass TX back to RX via a spare pad while keeping ACC intact.
        for _ in range(8):
            emit(op.shift(FEEDBACK), op.wait(1), op.in_bit(FEEDBACK, right=True))

    def add_columns(offset):
        # RX holds the running XOR, TX shifts out the eight table index bits.
        # Equal branch durations keep the time to the first flag data-independent.
        for bit in range(8):
            suffix = f'{offset}_{bit}'
            emit(op.shift(FEEDBACK), op.acc_load((column(bit) >> offset) & 255), op.wait(0))
            branch('jpin', 'omit_' + suffix, FEEDBACK, 0)
            emit(op.acc_xor_rx(), op.rx_from_acc())
            branch('jmp', 'done_' + suffix)
            label('omit_' + suffix)
            emit(op.wait(2))
            label('done_' + suffix)

    def shift_queue(length):
        # Addresses are immediate. Each LOAD/STORE pair advances one word.
        for address in range(1, length):
            emit(op.data_load(address), op.data_store(address - 1))

    def flag(name):
        # Raw delimiter 01111110. SET costs one clock, WAIT costs 1+operand.
        emit(low, op.wait(398), high, op.count(6), op.wait(397))
        label(name)
        emit(low, op.wait(398), high, op.wait(797))
        branch('loop', name)
        emit(low, op.wait(398), high, op.count(8), op.wait(397))

    emit(op.out(1), op.direction((1 << LINE) | (1 << FEEDBACK)))
    label('receive')
    for byte in range(16):
        emit(op.count(8))
        label(f'byte_{byte}')
        emit(op.wait_pin(CLOCK, 1), op.in_bit(DATA), op.wait_pin(CLOCK, 0))
        branch('loop', f'byte_{byte}')
        emit(op.data_store(byte))

    emit(op.word_clear(), op.count(16))
    label('accumulate')
    emit(op.data_load(0), op.data_store(QUEUE_HEAD), op.copy_rx())
    shift_queue(16)
    emit(op.data_load(QUEUE_HEAD), op.data_store(15), op.word_read())
    receive_shifter()
    # Index = prior CRC high byte XOR data byte. W preserves both prior bytes.
    emit(op.acc_xor_rx(), op.tx_from_acc(), op.data_store(INDEX), op.word_read())
    add_columns(8)  # start with the prior low byte
    emit(op.data_store(HIGH), op.data_load(INDEX), op.tx_from_acc(),
         op.acc_load(0), op.rx_from_acc())
    add_columns(0)
    emit(op.copy_rx(), op.data_load(HIGH), op.acc_load(0), op.acc_xor_rx())
    receive_shifter()
    emit(op.word_load())
    branch('loop', 'accumulate')

    # Sixteen rotations have restored the queue. Append the high byte first.
    emit(op.word_read(), op.data_store(17), op.rx_from_acc(), op.data_store(16))
    emit(op.data_load(0), op.copy_rx(reverse=True), op.acc_load(0), op.rx_from_acc(),
         op.data_store(SENT), op.data_store(ONES))
    # The last STORE anchors the first falling edge one clock past engine 0's
    # SRAM slot. Every subsequent symbol is a multiple of four clocks.
    flag('open')
    label('bit')
    emit(low, op.shift(FEEDBACK), op.wait(1))
    branch('jpin', 'zero', FEEDBACK, 0)
    # Edge at t=0. A slot is available at t=3,7,11,... and LOAD takes two clocks.
    emit(op.data_load(ONES), op.acc_load(1), op.acc_add_rx(), op.rx_from_acc(),
         op.data_store(ONES), op.skip_ne(5))
    branch('jmp', 'fifth')
    emit(op.wait(382), high, op.wait(596))
    branch('jmp', 'advance')
    label('fifth')
    emit(op.wait(381), high, op.wait(798))
    # Insert a zero without consuming a data bit or advancing the loop.
    emit(low, op.wait(3))
    label('zero')
    emit(op.acc_load(0), op.rx_from_acc(), op.data_store(ONES),
         op.wait(391), high, op.wait(196))
    branch('jmp', 'advance')

    # Every path reaches this instruction 201 clocks before the next edge.
    label('advance')
    branch('loop', 'more_bits')
    emit(op.data_load(SENT), op.acc_load(1), op.acc_add_rx(), op.rx_from_acc(),
         op.data_store(SENT), op.skip_ne(18))
    branch('jmp', 'finish')
    shift_queue(18)
    emit(op.data_load(0), op.copy_rx(reverse=True), op.count(8), op.wait(43))
    branch('jmp', 'bit')
    label('more_bits')
    emit(op.wait(198))
    branch('jmp', 'bit')
    label('finish')
    emit(op.wait(185))
    flag('close')
    branch('jmp', 'receive')
    return program.finish().words
