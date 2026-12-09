# SPDX-License-Identifier: Apache-2.0
"""Native SD CMD8 responder on CLK (0) and CMD (1)."""

from tools import protocol_program as p


def assemble():
    a = p.Assembler("flex-quad-wide-v1", instruction_set=p.WORD_INSTRUCTION_SET)
    clk, cmd = 0, 1
    rise = (p.wait_pin(clk, 0), p.wait_pin(clk, 1))
    sample = (*rise, p.in_bit(cmd))
    send = p.edge_shift(clk, 0, cmd)

    # CRC7 is left-aligned in ACC. Its feedback mask is 0x09 << 1.
    advance_byte = (p.crc_msb(0x12),) * 8
    prefix = (0x08, 0x00, 0x00, 0x01)
    # Fold only the invariant R7 prefix into an assembly-time constant.
    seed = 0
    for byte in prefix:
        seed ^= byte
        for _ in range(8):
            seed = ((seed << 1) & 0xff) ^ (0x12 if seed & 0x80 else 0)

    a.label("command")
    a.emit(p.acc_load(0), p.count(5))
    a.label("receive_byte")
    a.emit(*(sample * 8), p.acc_xor_rx(), *advance_byte)
    a.branch("loop", "receive_byte")

    # Preserve the check byte in W. XOR the received trailer against
    # the computed CRC. Only the end bit must differ.
    a.emit(p.word_load(), p.count(8))
    a.label("receive_trailer")
    a.emit(*sample)
    a.branch("loop", "receive_trailer")
    a.emit(p.acc_xor_rx(), p.rx_from_acc(), p.skip_ne(1))
    a.branch("jmp", "reply")
    a.emit(p.count(4 + 48 + 8))
    a.branch("jmp", "released")

    # Wait through four released rising edges. First enable CMD just
    # after shifting out the R7 start bit at the fourth falling edge.
    a.label("reply")
    a.emit(*(rise * 4))
    for index, byte in enumerate(prefix):
        a.emit(p.load(p.reverse_byte(byte)), send)
        if index == 0:
            a.emit(p.direction(1 << cmd))
        a.emit(*((send,) * 7))

    # Echo the actual low argument byte and compute the response CRC
    # independently from it, appending the end bit in position zero.
    a.emit(p.word_read(), p.copy_rx(reverse=True), p.acc_load(seed),
           p.acc_xor_rx(), *advance_byte, *((send,) * 8))
    a.emit(p.rx_from_acc(), p.acc_load(1), p.acc_xor_rx(), p.rx_from_acc(),
           p.copy_rx(reverse=True), *((send,) * 8))
    a.emit(p.wait_pin(clk, 1), p.wait_pin(clk, 0), p.direction(0), p.count(8))

    a.label("released")
    a.emit(*rise)
    a.branch("loop", "released")
    a.branch("jmp", "command")
    return a.finish().words
