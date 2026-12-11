"""RC-6 mode 0 receiver for the accelerated digital envelope."""
from report import report_tx
from tools import protocol_program as p


HALF = 1111
IR = 0
UART = 3


def assemble():
    asm = p.Assembler(profile="flex-quad-wide-v1", instruction_set="word16-v1")
    asm.emit(p.set_pin(UART, 1), p.direction(1 << UART))
    asm.label("seek_leader")
    asm.emit(p.wait_pin(IR, 1), p.wait_pin(IR, 0))

    # The falling-edge match is cycle zero. All later samples have fixed
    # offsets, so merged runs do not change the Manchester phase.
    cycle = 1

    def wait_cycles(clocks):
        while clocks:
            span = min(clocks, 4096)
            asm.emit(p.wait(span - 1))
            clocks -= span

    def wait_until(target):
        nonlocal cycle
        wait_cycles(target - cycle)
        cycle = target

    def require_level(target, level):
        nonlocal cycle
        wait_until(target)
        matched = f"matched_{target}"
        asm.branch("jpin", matched, pin=IR, level=level)
        asm.branch("jmp", "seek_leader")
        asm.label(matched)
        cycle += 1

    # Bracket the end of the leader low and confirm its high space.
    require_level(6 * HALF - 128, 0)
    require_level(6 * HALF + 128, 1)
    require_level(8 * HALF - 128, 1)

    half_index = 8
    header = [(1, 1), (0, 1), (0, 1), (0, 1), (0, 2)]
    header.extend(((0x12 >> bit) & 1, 1) for bit in range(7, -1, -1))
    for value, width in header:
        first_center = half_index * HALF + width * HALF // 2
        require_level(first_center, 1 - value)
        require_level(first_center + width * HALF, value)
        half_index += 2 * width

    for bit in range(8):
        first_center = half_index * HALF + HALF // 2
        wait_until(first_center)
        first_low = f"command_first_low_{bit}"
        second_valid = f"command_second_valid_{bit}"
        asm.branch("jpin", first_low, pin=IR, level=0)
        wait_cycles(HALF - 1)
        asm.branch("jpin", second_valid, pin=IR, level=0)
        asm.branch("jmp", "seek_leader")
        asm.label(first_low)
        wait_cycles(HALF - 1)
        asm.branch("jpin", second_valid, pin=IR, level=1)
        asm.branch("jmp", "seek_leader")
        asm.label(second_valid)
        # The second half is high for a one. Eight shifts replace all of RX.
        asm.emit(p.in_bit(IR))
        cycle = first_center + HALF + 2
        half_index += 2

    require_level(half_index * HALF + 16, 1)
    asm.emit(p.copy_rx())
    report_tx(asm)
    asm.branch("jmp", "seek_leader")
    return asm.finish().words
