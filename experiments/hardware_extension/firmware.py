"""Fixed-length serial checksum receiver using the opt-in production assembler.

The program consumes payload bytes from pins; its image contains no payload
data. Selecting byte-ops-v1 requires the experimental candidate hardware.
"""

from tools.protocol_program import (
    Assembler, BYTE_INSTRUCTION_SET, acc_load, acc_xor_rx, acc_add_rx,
    crc_msb, crc_lsb, tx_from_acc, rx_from_acc, copy_rx, count, direction,
    halt, in_bit, jump, limit, load, loop, out, shift, wait, wait_pin,
    validate_words,
)


def checksum_program(length, algorithm):
    """Receive MSB-first bytes on MOSI, return an MSB-first checksum on MISO.

    Logical pins: MOSI=0, MISO=1, SCLK=2, CS=3. CS only marks the start;
    the expected byte count is configured before execution. SCLK is slow
    enough for eight CRC steps between bytes. This is a controlled mode-0
    transfer, not a complete SPI target with arbitrary abort recovery.
    """
    if isinstance(length, bool) or not isinstance(length, int) or not 1 <= length <= 255:
        raise ValueError("payload length must be 1 through 255")
    if algorithm not in ("sum8", "crc8_smbus", "crc8_maxim"):
        raise ValueError("unknown checksum algorithm")
    code = Assembler("flex-v3", instruction_set=BYTE_INSTRUCTION_SET)
    code.emit(limit(1024), acc_load(0), direction(2), wait_pin(3, 0), count(length))
    code.label("receive")
    # The receive loop uses no inner COUNT, preserving the byte counter.
    for _ in range(8):
        code.emit(wait_pin(2, 1), in_bit(0), wait_pin(2, 0))
    if algorithm == "sum8":
        code.emit(acc_add_rx())
    else:
        code.emit(acc_xor_rx())
        code.emit(*([crc_msb(0x07) if algorithm == "crc8_smbus" else crc_lsb(0x8C)] * 8))
    code.branch("loop", "receive")
    code.emit(rx_from_acc(), copy_rx(reverse=True), count(8))
    code.label("transmit")
    code.emit(shift(1), wait_pin(2, 1), wait_pin(2, 0))
    code.branch("loop", "transmit")
    code.emit(halt())
    return code.finish().words


def uart_peer(period=128):
    """Repeat A5 using only unchanged legacy instructions, LSB-first 8N1."""
    if isinstance(period, bool) or not isinstance(period, int) or not 3 <= period <= 4097:
        raise ValueError("invalid UART period")
    return validate_words([direction(1), load(0xA5), count(8), out(0), wait(period - 2),
                           shift(0), wait(period - 3), loop(5, "flex-v3"), out(1),
                           wait(period - 2), jump(1, "flex-v3")], "flex-v3")
