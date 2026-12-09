"""Compare the existing causal frontier with the independent byte echo oracle.

The byte oracle delays resolved pads by D ticks before filtering, then delays
receiver drive commands by L ticks before applying them to the physical pads.
The existing frontier filters its resolved inputs without that sampling delay.
Its equivalent input-coordinate model therefore uses host[t-D] and an output
latency of L+D: its resolved raw pins equal the oracle's sampled pins at t.
Physical pads are reconstructed separately from host[t] and command[t-L].

This adapter changes neither receiver thresholds nor protocol behavior. It is
an unbounded software comparison, not an RTL, capacity, timing, or power test.
The frontier callback interprets echo_program; the expected records must come
from the independent direct step_echo semantics in byte_population_reference.
"""

from byte_population_reference import INITIAL_CONTEXT, echo_program, step_instruction
from causal_frontier import frontier


def _pins(value):
    """Convert packed (clock bit1, data bit0) into (clock, data)."""
    return ((value >> 1) & 1, value & 1)


def _packed(pins):
    return (pins[0] << 1) | pins[1]


def compare(host, records, n=64, d=2, l=2, xor=0):
    """Assert every context, sampled pin, drive and physical pad; return counts.

    ``host`` contains per-tick two-bit release levels. ``records`` is the full
    direct-oracle result for the same sequence and configuration, before any
    timestamp fault. Both models start with uniform reset state; no internal
    state is injected. Capturing all contexts is deliberate validation work,
    so the returned frontier operation counters are not a runtime comparison.
    """
    host = tuple(host)
    records = tuple(records)
    if not host or len(host) != len(records):
        raise ValueError("host and records must have equal nonzero length")
    if (type(n) is not int or n < 1 or type(d) is not int or d < 1
            or type(l) is not int or l < 0 or type(xor) is not int
            or not 0 <= xor <= 255):
        raise ValueError("invalid population, delay, or XOR configuration")
    if any(type(value) is not int or value not in range(4) for value in host):
        raise ValueError("host releases must be two-bit integers")
    program = echo_program()

    def step(context, old_pins, new_pins):
        assert (context >> 2) & 3 == _packed(old_pins), (
            "callback old pins disagree with packed context", context, old_pins)
        successor = step_instruction(context, _packed(new_pins), program, xor)
        return successor, _pins(successor & 3)

    external = tuple(_pins(host[t - d] if t >= d else 3)
                     for t in range(len(host)))
    actual = frontier(external, n, step, INITIAL_CONTEXT,
                      output_latency=l + d, capture=True)
    commands = []
    for tick, (frame, expected) in enumerate(zip(actual["frames"], records)):
        assert expected["tick"] == tick and not expected["fault_time"], (
            "timestamp fault or nonconsecutive oracle records", tick)
        assert len(expected["contexts"]) == n, ("population differs", tick)
        assert frame.states == expected["contexts"], (
            "context mismatch", tick, frame.states, expected["contexts"])
        for theta, (context, accepted, drive) in enumerate(
                zip(frame.states, frame.filtered, frame.commands), 1):
            assert (context >> 2) & 3 == _packed(accepted), (
                "frontier context/pins mismatch", tick, theta)
            assert context & 3 == _packed(drive), (
                "frontier context/drive mismatch", tick, theta)
        assert _packed(frame.raw) == expected["sample"], (
            "sampled pins mismatch", tick, frame.raw, expected["sample"])
        command = 0
        for drive in frame.commands:
            command |= _packed(drive)
        commands.append(command)
        physical_drive = commands[tick - l] if tick >= l else 0
        physical_pad = host[tick] & (physical_drive ^ 3)
        assert physical_drive == expected["drive"], (
            "physical drive mismatch", tick, physical_drive, expected["drive"])
        assert physical_pad == expected["pad"], (
            "physical pad mismatch", tick, physical_pad, expected["pad"])
    assert len(actual["frames"]) == len(records)
    return {
        "ticks": len(host),
        "context_checks": len(host) * n,
        "sampled_pin_checks": len(host),
        "physical_drive_checks": len(host),
        "physical_pad_checks": len(host),
        "frontier_input_delay_adapter_ticks": d,
        "frontier_output_latency_ticks": l + d,
        "physical_output_latency_ticks": l,
        "frontier_stats": actual["stats"],
    }
