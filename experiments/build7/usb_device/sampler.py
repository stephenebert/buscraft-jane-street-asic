# SPDX-License-Identifier: Apache-2.0
"""Continuous low-speed USB sampler for one frozen 50 MHz engine.

Logical pins 0/1 are D+/D-. Pins 2/3 carry one decoded bit and its active-high
strobe. A listener can also watch the two bus lines to recognize SE0. The
sampler sees both directions, including the device's own replies.
"""

from experiments.build7.census.interface import delay, new, op

DATA, STROBE = 2, 3
K, J = 0, 1  # index of the high pin in each low-speed differential state


def build():
    p = new()
    emit, branch, label = p.emit, p.branch, p.label
    emit(op.out(1 << DATA), op.direction((1 << DATA) | (1 << STROBE)))
    label("idle")
    emit(op.wait_pin(J, 1), op.wait_pin(K, 1))

    # The first K starts the clock. Check both lines in the interior of
    # each SYNC cell. The last K is a one and counts towards stuffing.
    elapsed = 1
    for i, high in enumerate((K, J, K, J, K, J)):
        boundary = (100 * i + 1) // 3
        delay(p, boundary + 12 - elapsed)
        branch("jpin", "discard", high, 0)
        branch("jpin", "discard", high ^ 1, 1)
        elapsed = boundary + 14
    # Re-anchor on the seventh SYNC cell so a long run at the start
    # of PID cannot accumulate the entire SYNC-field frequency error.
    delay(p, 190 - elapsed)
    for _ in range(21):
        branch("jpin", "last_sync", K, 1)
    branch("jmp", "discard")
    label("last_sync")
    for duration in (11, 31):
        delay(p, duration)
        branch("jpin", "discard", K, 0)
        branch("jpin", "discard", J, 1)
    emit(op.count(5))
    delay(p, 11)
    branch("jmp", f"scan{K}")

    for high in (K, J):
        other = high ^ 1
        # Search for a falling high line at clocks 27..41 after the last
        # boundary. A transition restarts the clock. Otherwise advance by
        # 33 clocks, at most six times before a required stuffed transition.
        label(f"scan{high}")
        for _ in range(15):
            branch("jpin", f"zero{other}", high, 0)
        branch("jpin", "discard", other, 1)  # 42, illegal SE1
        emit(op.set_pin(DATA, 1))  # 43, or 10 relative to the new boundary
        branch("loop", f"one{high}")

        # The sixth one still goes to the consumer. Its following zero
        # must be present on the bus but never appears on the strobe.
        emit(op.wait(0), op.set_pin(STROBE, 1), op.wait(10), op.set_pin(STROBE, 0))
        delay(p, 1)
        for _ in range(15):
            branch("jpin", f"stuff{other}", high, 0)
        branch("jmp", "discard")

        label(f"one{high}")
        branch("jmp", f"pulse{high}")

        # A new differential level denotes a zero. Wait six clocks after
        # the falling edge before checking the other wire for SE0.
        label(f"zero{high}")
        delay(p, 5)
        branch("jpin", "end", high, 0)
        branch("jpin", "discard", other, 1)
        emit(op.set_pin(DATA, 0), op.count(6), op.wait(2))
        label(f"pulse{high}")
        emit(op.set_pin(STROBE, 1), op.wait(10), op.set_pin(STROBE, 0))
        branch("jmp", f"scan{high}")

        label(f"stuff{high}")
        delay(p, 5)
        branch("jpin", "end", high, 0)
        branch("jpin", "discard", other, 1)
        emit(op.count(6))
        delay(p, 17)
        branch("jmp", f"scan{high}")

    # Do not try to find another SYNC in a damaged packet. Require a run
    # of low levels on both wires before seeking the next idle J.
    label("discard")
    for _ in range(4):
        branch("jpin", "discard", K, 1)
        branch("jpin", "discard", J, 1)
    label("end")
    emit(op.out(1 << DATA))
    branch("jmp", "idle")
    return p.finish().words
