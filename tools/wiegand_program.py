# SPDX-License-Identifier: Apache-2.0
"""Downloadable 26-bit H10301 Wiegand reader-to-panel output for Buscraft.

P0 is D0 and P1 is D1.  Both output latches remain zero; a zero bit pulls
D0 low and a one bit pulls D1 low.  Lines are otherwise released to digital
pull-ups.  The program samples its own D1 through the ordinary synchronized
input to select the zero-bit path, so external drivers must release both lines.

One credential is sent per image.  The host loads the image through the normal
loader; no host action is required between bits.  The finite counted program
explicitly disables the watchdog because a nominal frame exceeds its maximum
26.208 ms budget at 40 MHz.  Outputs are released before PAUSE; RESUME reaches
HALT.  See docs/postfreeze-protocol-plan.md for the predeclared experiment.
"""

from tools.protocol_program import (
    Assembler,
    Program,
    count,
    direction,
    halt,
    limit,
    load,
    out,
    pause,
    shift,
    wait,
)

D0, D1 = 0, 1
GAP_WAITS = 19
GAP_WAIT_ADDITIONAL = 4095


def wiegand26_program(
    facility: int,
    credential_id: int,
    *,
    pulse_clocks: int = 2000,
    leading_error: bool = False,
    trailing_error: bool = False,
    truncate: bool = False,
    simultaneous: bool = False,
) -> Program:
    """Assemble an MSB-first H10301 frame with even/odd half-frame parity.

    The payload is an eight-bit facility followed by a sixteen-bit credential
    ID.  Leading parity covers its first twelve bits; trailing parity covers
    its final twelve.  ``leading_error`` and ``trailing_error`` invert those
    parity bits.  ``truncate`` omits the trailing parity bit; ``simultaneous``
    drives both lines during every pulse.  These controls use valid firmware
    to generate deliberately malformed Wiegand output.

    At 40 MHz, ``pulse_clocks=2000`` gives approximately 50 us low and the
    nineteen WAIT(4095) instructions add 1,945.6 us between release and the
    next bit's logic.  Self-input branching makes widths differ by a few core
    clocks between D0 and D1; pin captures determine the actual timing.
    ``pulse_clocks=200`` supplies the declared 5 us negative control.
    """
    if type(facility) is not int or not 0 <= facility <= 255:
        raise ValueError("facility must be an integer from 0 through 255")
    if type(credential_id) is not int or not 0 <= credential_id <= 65535:
        raise ValueError("credential_id must be an integer from 0 through 65535")
    if type(pulse_clocks) is not int or not 8 <= pulse_clocks <= 4100:
        raise ValueError("pulse_clocks must be an integer from 8 through 4100")
    controls = (leading_error, trailing_error, truncate, simultaneous)
    if any(type(value) is not bool for value in controls):
        raise ValueError("leading_error, trailing_error, truncate and simultaneous must be boolean")

    payload = (facility << 16) | credential_id
    bits = [(payload >> shift_by) & 1 for shift_by in range(23, -1, -1)]
    leading = (sum(bits[:12]) & 1) ^ leading_error
    trailing = (1 ^ (sum(bits[12:]) & 1)) ^ trailing_error
    frame = [leading] + bits + [trailing]
    if truncate:
        frame.pop()

    p = Assembler("flex-v3")
    p.emit(out(0), direction(0), limit(0))
    for index, first in enumerate(range(0, len(frame), 8)):
        chunk = frame[first:first + 8]
        packed = sum(bit << position for position, bit in enumerate(chunk))
        p.label(f"chunk_{index}")
        p.emit(load(packed), count(len(chunk)))
        p.label(f"bit_{index}")
        p.emit(shift(D1, enable=True), wait(3))
        # A one is already low on D1.  A zero left both lines released,
        # and takes the direction instruction to pull D0 low instead.
        p.branch("jpin", f"pulse_{index}", D1, 0)
        p.emit(direction(1 << D0))
        p.label(f"pulse_{index}")
        if simultaneous:
            p.emit(direction((1 << D0) | (1 << D1)))
        p.emit(wait(pulse_clocks - 5), direction(0))
        p.emit(*(wait(GAP_WAIT_ADDITIONAL) for _ in range(GAP_WAITS)))
        p.branch("loop", f"bit_{index}")
    p.label("release")
    p.emit(direction(0), pause(), halt())
    return p.finish()
