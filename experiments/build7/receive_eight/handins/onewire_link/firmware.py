"""Single-device 1-Wire scratchpad firmware for the 50 MHz engine."""

from tools import protocol_program as p


def assemble():
    asm = p.Assembler("flex-quad-wide-v1", instruction_set="word16-v1")
    dq = 0
    prefix = (0x50, 0x05)
    suffix = (0x00, 0x7F, 0xFF, 0x0C, 0x10)
    power_on_th = 0x4B
    th, crc, pending_th, pending_crc = range(4)

    def sleep(clocks):
        while clocks:
            chunk = min(clocks, 4096)
            asm.emit(p.wait(chunk - 1))
            clocks -= chunk

    def receive_byte(name):
        asm.emit(p.count(8))
        asm.label(name)
        asm.emit(p.wait_pin(dq, 0))
        # Sample at 20 us, then distinguish a reset from a zero at 65 us.
        sleep(1000)
        asm.emit(p.in_bit(dq, right=True))
        sleep(2248)
        asm.branch("jpin", "qualify_reset", dq, 0)
        asm.branch("loop", name)

    def branch_equal(byte, target):
        asm.emit(p.skip_ne(byte))
        asm.branch("jmp", target)

    def crc_steps():
        asm.emit(*(p.crc_lsb(0x8C) for _ in range(8)))

    def crc_fixed_bytes(values):
        for value in values:
            asm.emit(p.rx_from_acc(), p.acc_load(value), p.acc_xor_rx())
            crc_steps()

    def send_byte(name):
        asm.emit(p.count(8))
        asm.label(name)
        asm.emit(p.wait_pin(dq, 0))
        # A read strobe has released by 7 us. Never sink over a long
        # master pulse. The scanner can still recognize a reset here.
        sleep(350)
        asm.branch("jpin", "scan_low", dq, 0)
        asm.emit(p.shift(dq, enable=True, invert=True))
        sleep(1650)
        asm.emit(p.direction(0))
        asm.emit(p.wait_pin(dq, 1))
        asm.branch("loop", name)

    asm.emit(p.out(0), p.direction(0))
    asm.emit(p.acc_load(power_on_th), p.rx_from_acc(), p.data_store(th))
    asm.emit(p.acc_load(0))
    crc_fixed_bytes((*prefix, power_on_th, *suffix))
    asm.emit(p.rx_from_acc(), p.data_store(crc))

    asm.label("scan")
    asm.emit(p.wait_pin(dq, 0))
    asm.label("scan_low")
    sleep(3250)
    asm.branch("jpin", "qualify_reset", dq, 0)
    asm.branch("jmp", "scan")

    asm.label("qualify_reset")
    # Both paths reach here about 65 us into a low, plus 7 us if
    # a read strobe ran long. Check it remains low for another 380 us.
    asm.emit(p.count(5))
    asm.label("reset_filter")
    sleep(3798)
    asm.branch("jpin", "scan", dq, 1)
    asm.branch("loop", "reset_filter")
    asm.emit(p.wait_pin(dq, 1))
    sleep(1500)
    asm.emit(p.direction(1))
    sleep(6000)
    asm.emit(p.direction(0))
    # Let the synchronized input see our release before arming for a slot.
    asm.emit(p.wait_pin(dq, 1))

    receive_byte("rom_command")
    branch_equal(0xCC, "function")
    asm.branch("jmp", "scan")
    asm.label("function")
    receive_byte("function_command")
    branch_equal(0x4E, "write_scratchpad")
    branch_equal(0xBE, "read_scratchpad")
    asm.branch("jmp", "scan")

    asm.label("write_scratchpad")
    # Stage the new TH and its CRC until TL and configuration both validate.
    asm.emit(p.acc_load(0))
    crc_fixed_bytes(prefix)
    receive_byte("receive_th")
    asm.emit(p.data_store(pending_th), p.acc_xor_rx())
    crc_steps()
    crc_fixed_bytes(suffix)
    asm.emit(p.rx_from_acc(), p.data_store(pending_crc))

    receive_byte("receive_tl")
    branch_equal(0x00, "receive_config")
    asm.branch("jmp", "scan")
    asm.label("receive_config")
    receive_byte("config_bits")
    branch_equal(0x7F, "commit_write")
    asm.branch("jmp", "scan")

    asm.label("commit_write")
    asm.emit(p.data_load(pending_th), p.data_store(th))
    asm.emit(p.data_load(pending_crc), p.data_store(crc))
    asm.branch("jmp", "scan")

    asm.label("read_scratchpad")
    for index, value in enumerate((*prefix, None, *suffix, None)):
        if value is None:
            address = th if index == len(prefix) else crc
            asm.emit(p.data_load(address), p.copy_rx())
        else:
            asm.emit(p.load(value))
        send_byte(f"send_byte_{index}")
    asm.branch("jmp", "scan")

    return asm.finish().words
