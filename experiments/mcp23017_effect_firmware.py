"""Bounded, host-framed two-byte MCP23017 effect demonstration firmware.

P0/P1 are open-drain SDA/SCL; P2 is push-pull active-low IRQ; P3 is a
debugger policy input (1=clear IRQ after this byte, 0=preserve). P3 is not an
MCP23017 pin. The host must stage it before launch and keep it stable through
the eighth falling SCL edge. Each transmitted byte streams without target
clock stretching. Host-held framing/byte boundaries are declared debugger
instrumentation: MCP23017 SCL is an input, not a clock-stretching output.

The effect boundary is the eighth falling SCL edge. DS20001952C Figure 1-7
starts delay 51 at that edge ending D0; Table 1-5 bounds it at 600 ns.
"""

from tools.protocol_program import (
    Assembler, count, direction, in_bit, limit, out, pause, set_pin, shift,
    trap, wait, wait_pin,
)


SDA, SCL, IRQ, POLICY = 0, 1, 2, 3
CORE_HZ = 20_000_000
MAX_CLEAR_CYCLES = 12  # Table 1-5: 600 ns at the declared 20 MHz clock.
TERMINAL_EDGE = "falling"


def firmware():
    """Return a <=64-word public-ISA image; host supplies per-byte TX/policy.

    All DIR masks retain the IRQ output. irq_assert changes only its latch;
    stage_irq optionally holds SCL before irq_assert, for standalone tests.
    The original start/receive/ack/nack/boundary/final_stop labels retain the
    existing assisted I2C framing interface. TX must be bit-reversed by host.
    """
    p = Assembler()
    p.emit(out(4), direction(4), limit(1024))
    p.label("park")
    p.emit(pause())
    p.branch("jmp", "park")
    p.label("start")
    p.emit(wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
    p.branch("jpin", "start_low", SCL, 1)
    p.branch("jmp", "start")
    p.label("start_low")
    p.emit(wait_pin(SCL, 0))
    p.label("receive")
    p.emit(count(8), set_pin(SCL, 0, enable=True))
    p.label("receive_bit")
    p.emit(wait_pin(SCL, 1), in_bit(SDA), wait_pin(SCL, 0))
    p.branch("loop", "receive_bit")
    p.emit(direction(6))
    p.branch("jmp", "park")
    p.label("ack")
    p.emit(direction(7))
    p.branch("jmp", "ack_settle")
    p.label("nack")
    p.emit(direction(6))
    p.label("ack_settle")
    p.emit(wait(4), set_pin(SCL, 0, enable=True), wait_pin(SCL, 1),
           wait_pin(SCL, 0), wait(2), direction(6))
    p.branch("jmp", "park")
    p.label("transmit")
    p.emit(count(8))
    p.label("transmit_bit")
    p.emit(shift(SDA, enable=True, invert=True), wait(4),
           set_pin(SCL, 0, enable=True), wait_pin(SCL, 1),
           wait_pin(SCL, 0), wait(2))
    p.branch("loop", "transmit_bit")
    p.branch("jpin", "preserve_irq", POLICY, 0)
    p.emit(set_pin(IRQ, 1))
    p.label("preserve_irq")
    p.emit(direction(4), wait_pin(SCL, 1),
           in_bit(SDA), wait_pin(SCL, 0), direction(6))
    p.branch("jmp", "park")
    p.label("boundary")
    p.emit(direction(4), wait_pin(SDA, 1), wait_pin(SCL, 1), wait_pin(SDA, 0))
    p.branch("jpin", "boundary_low", SCL, 1)
    p.emit(trap())
    p.label("boundary_low")
    p.emit(wait_pin(SCL, 0), direction(6))
    p.branch("jmp", "park")
    p.label("final_stop")
    p.emit(direction(4), wait_pin(SDA, 0), wait_pin(SCL, 1), wait_pin(SDA, 1))
    p.branch("jpin", "park", SCL, 1)
    p.emit(trap())
    p.label("stage_irq")
    p.emit(direction(6))
    p.label("irq_assert")
    p.emit(set_pin(IRQ, 0))
    p.branch("jmp", "park")
    return p.finish()
