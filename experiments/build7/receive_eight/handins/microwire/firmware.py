"""Single-byte x8 Microwire device for the trial waveform."""

from tools import protocol_program as p


CS, SK, DI, DO = range(4)
ADDRESS = 0x12


def assemble():
    asm = p.Assembler(profile="flex-quad-wide-v1", instruction_set="word16-v1")

    def wait_clock(label, level, deselected):
        asm.label(label)
        asm.branch("jpin", deselected, CS, 0)
        asm.branch("jpin", label, SK, 1 - level)

    def receive_bits(label, size):
        # Enter with SK high, or before the command's first rising edge.
        asm.emit(p.count(size))
        wait_clock(label, 0, "idle")
        wait_clock(label + "_rise", 1, "idle")
        asm.emit(p.in_bit(DI))
        asm.branch("loop", label)

    asm.emit(p.direction(0), p.word_clear())
    asm.label("idle")
    asm.emit(p.wait_pin(CS, 1), p.acc_load(0), p.rx_from_acc())
    receive_bits("command", 3)
    asm.emit(p.skip_ne(0b101))
    asm.branch("jmp", "write")
    asm.emit(p.skip_ne(0b110))
    asm.branch("jmp", "read")
    asm.branch("jmp", "ignore")

    asm.label("write")
    asm.emit(p.rx_from_acc())
    receive_bits("write_address", 7)
    asm.emit(p.skip_ne(ADDRESS))
    asm.branch("jmp", "write_data")
    asm.branch("jmp", "ignore")

    asm.label("write_data")
    receive_bits("payload", 8)
    # RX holds the candidate. Only the deselect path updates the stored byte.
    wait_clock("write_last_fall", 0, "commit")
    wait_clock("write_end", 1, "commit")
    asm.branch("jmp", "ignore")
    asm.label("commit")
    asm.emit(p.word_load())
    asm.branch("jmp", "idle")

    asm.label("read")
    asm.emit(p.rx_from_acc())
    receive_bits("read_address", 7)
    asm.emit(p.skip_ne(ADDRESS))
    asm.branch("jmp", "read_reply")
    asm.branch("jmp", "ignore")

    asm.label("read_reply")
    asm.emit(p.set_pin(DO, 0), p.direction(1 << DO))
    asm.emit(p.word_read(), p.copy_rx(reverse=True), p.count(8))
    wait_clock("reply_fall", 0, "release")
    wait_clock("reply_rise", 1, "release")
    asm.emit(p.shift(DO))
    asm.branch("loop", "reply_fall")
    # Keep D0 driven across the final SK fall until CS goes low.
    asm.emit(p.wait_pin(CS, 0))
    asm.label("release")
    asm.emit(p.direction(0))
    asm.branch("jmp", "idle")

    asm.label("ignore")
    asm.emit(p.wait_pin(CS, 0))
    asm.branch("jmp", "idle")

    return asm.finish().words
