"""A valid temperature, an unsupported reply, then 25 C on every further request."""
from tools import protocol_program as op
from tools.hardware_profile import WIDE

THIRD = bytes.fromhex("320019004b")


def target(first, second):
    p = op.Assembler(WIDE)
    p.emit(op.out(0), op.direction(0))

    def hold(sink, ticks):
        p.emit(op.direction(sink), op.wait(ticks - 2))

    for label, data in (("first", first), ("second", second), ("third", THIRD)):
        assert len(data) == 5 and data[1] == 0
        p.label(label)
        p.emit(op.count(8), op.wait_pin(0, 1), op.wait_pin(0, 0), op.wait_pin(0, 1), op.wait(1496))
        hold(1, 4000)
        hold(0, 4000)
        for index, byte in enumerate(data):
            if index == 1:
                # All three humidity fractions are zero. Loop over the eight
                # short bits and allow one clock per high for the loop branch.
                p.label(label + "_zero")
                hold(1, 2500)
                hold(0, 1299)
                p.branch("loop", label + "_zero")
                continue
            for bit in range(7, -1, -1):
                hold(1, 2500)
                hold(0, 3500 if byte & (1 << bit) else 1300)
        hold(1, 2500)
        p.emit(op.direction(0))
    p.branch("jmp", "third")
    return p.finish().words
