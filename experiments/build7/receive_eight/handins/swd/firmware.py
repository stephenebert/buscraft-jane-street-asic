"""Single-engine target for the trial's established SWD session."""
from tools import protocol_program as p


def assemble():
    asm = p.Assembler(profile="flex-quad-wide-v1", instruction_set="word16-v1")
    emit, label = asm.emit, asm.label
    clock, io = 0, 1
    wait_low, wait_high = p.wait_pin(clock, 0), p.wait_pin(clock, 1)
    sample_bit = p.in_bit(io, right=True)
    staged, tar, posted, reply = 0, 4, 8, 12
    write_is_tar, read_is_ap, ap_unselected = 16, 17, 18

    def jump(name):
        asm.branch("jmp", name)

    def jump_pin(level, name):
        asm.branch("jpin", name, pin=io, level=level)

    def jump_equal(byte, name):
        emit(p.skip_ne(byte))
        jump(name)

    def next_rising():
        emit(wait_low, wait_high)

    def receive_bits(n, name):
        emit(p.count(n))
        label(name)
        next_rising()
        emit(sample_bit)
        asm.branch("loop", name)

    def send_bits(n, name):
        emit(p.count(n))
        label(name)
        emit(p.edge_shift(clock, 0, io))
        asm.branch("loop", name)

    def ack(bits, name):
        next_rising()  # Released through the first turnaround sample.
        emit(wait_low, p.wait(9), p.load(bits), p.shift(io), p.direction(1 << io))
        send_bits(2, name)

    def release_after_sample():
        emit(wait_high, p.wait(7), p.direction(0))

    def parity_fold():
        # Shift each outgoing bit into the next one. Only their XOR survives.
        emit(*(p.crc_lsb(1) for _ in range(7)))

    def store_flag(address, value):
        emit(p.acc_load(value), p.rx_from_acc(), p.data_store(address))

    def copy_value(source, destination):
        for i in range(4):
            emit(p.data_load(source + i), p.data_store(destination + i))

    def header(ap, read, address):
        control = ap | (read << 1) | (address & 0x0C)
        return 0x81 | (control << 1) | ((control.bit_count() & 1) << 5)

    label("scan")
    next_rising()
    jump_pin(0, "scan")
    emit(sample_bit)
    receive_bits(7, "request_bits")
    for ap, read, address, target in (
        (0, 0, 8, "select_write"),
        (1, 0, 4, "tar_write"),
        (1, 1, 4, "tar_read"),
        (0, 1, 12, "rdbuff_read"),
        (0, 1, 0, "dpidr_read"),
    ):
        jump_equal(header(ap, read, address), target)
    jump_equal(0xFF, "reset_already_eight")

    # A bad request gets no ACK and no write. Resynchronize on 50 successive
    # high samples and consume the first low sample after the reset.
    label("reset_hunt")
    emit(p.count(50))
    jump("reset_sample")
    label("reset_already_eight")
    emit(p.count(42))
    label("reset_sample")
    next_rising()
    jump_pin(0, "reset_hunt")
    asm.branch("loop", "reset_sample")
    label("reset_wait_low_data")
    next_rising()
    jump_pin(1, "reset_wait_low_data")
    jump("scan")

    label("select_write")
    store_flag(write_is_tar, 0)
    jump("write")
    label("tar_write")
    emit(p.data_load(ap_unselected))
    jump_equal(1, "ap_fault")
    store_flag(write_is_tar, 1)

    label("write")
    ack(0b001, "write_ack")
    release_after_sample()
    next_rising()  # Second turnaround, before host write data.
    emit(p.acc_load(0))
    for i in range(4):
        receive_bits(8, f"write_byte_{i}")
        emit(p.acc_xor_rx(), p.data_store(staged + i))
    parity_fold()
    emit(p.rx_from_acc())
    next_rising()
    jump_equal(0, "expect_zero_parity")
    jump_pin(0, "scan")
    jump("commit_write")
    label("expect_zero_parity")
    jump_pin(1, "scan")
    label("commit_write")
    emit(p.data_load(write_is_tar))
    jump_equal(0, "commit_select")
    copy_value(staged, tar)
    jump("scan")

    label("commit_select")
    # APSEL is the high byte, and APBANKSEL is the high nibble of byte zero.
    emit(p.data_load(staged + 3))
    jump_equal(0, "check_ap_bank")
    jump("select_unmapped_ap")
    label("check_ap_bank")
    emit(p.data_load(staged), p.acc_load(0), p.acc_xor_rx())
    emit(*(p.crc_lsb(0) for _ in range(4)), p.rx_from_acc())
    jump_equal(0, "select_ap_zero")
    label("select_unmapped_ap")
    store_flag(ap_unselected, 1)
    jump("scan")
    label("select_ap_zero")
    store_flag(ap_unselected, 0)
    jump("scan")

    label("ap_fault")
    ack(0b100, "fault_ack")
    release_after_sample()
    next_rising()
    jump("scan")

    label("tar_read")
    emit(p.data_load(ap_unselected))
    jump_equal(1, "ap_fault")
    store_flag(read_is_ap, 1)
    jump("reply_from_posted")

    label("rdbuff_read")
    store_flag(read_is_ap, 0)
    label("reply_from_posted")
    copy_value(posted, reply)
    jump("read")

    label("dpidr_read")
    store_flag(read_is_ap, 0)
    byte_xor = 0
    for i, byte in enumerate((0x2BA01477).to_bytes(4, "little")):
        # As for a received value, the fourth high byte holds the parity input.
        byte_xor ^= byte
        emit(p.acc_load(byte), p.rx_from_acc(), p.acc_load(byte_xor), p.data_store(reply + i))

    label("read")
    ack(0b001, "read_ack")
    for i in range(4):
        emit(p.data_load(reply + i), p.copy_rx())
        send_bits(8, f"read_byte_{i}")
    parity_fold()
    emit(p.tx_from_acc(), p.edge_shift(clock, 0, io))
    release_after_sample()
    next_rising()
    emit(p.data_load(read_is_ap))
    jump_equal(0, "scan")
    copy_value(tar, posted)
    jump("scan")

    return asm.finish().words
