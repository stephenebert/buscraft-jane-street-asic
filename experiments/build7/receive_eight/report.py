"""Optional public routine. TX already holds the data byte, logical pin 3 is idle high."""
from tools import protocol_program as p


def report_tx(asm):
    # At 50 MHz each UART cell spans 50 rising edges. Unrolling avoids loop timing.
    asm.emit(p.set_pin(3, 0), p.wait(48))
    for _ in range(8):
        asm.emit(p.shift(3), p.wait(48))
    asm.emit(p.set_pin(3, 1), p.wait(48))
