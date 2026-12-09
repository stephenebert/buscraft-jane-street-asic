"""A received-byte witness for interacting General Call targets.

NXP UM10204 Rev. 7, sections 3.1.13-14:
https://www.nxp.com/docs/en/user-guide/UM10204.pdf
General Call permits multiple targets to acknowledge address zero. Targets must
not acknowledge data they cannot process; a peer's ACK can mask their NACK.
This bounded model supports second
bytes 0x04 and 0x06, and ignores everything else, including hardware General
Calls. It records bytes and ACKs only: no reset, address programming, or device
application behavior is implemented.

The fixture uses integer inertial thresholds 1..8, identical on both pins,
and a common three-tick output transport delay. It claims no physical time,
analog fidelity, or real-device behavior. The controller follows a fixed trace.
In the fault case, slow targets complete an unexpected 0x04 using the STOP
preamble's SCL rise. They never assert its ACK before STOP. Therefore this is a
received-byte divergence, not an acknowledged or executed wrong command.
Theta7 alone eventually decodes 0x06 but NACKs at the controller's command ACK
sample. Thus the singleton is already faulty as a complete transaction. The
witness adds peer-induced byte corruption and a masked NACK; it does not show
that single-target sweeps miss every fault, or a new NACK-masking mechanism.
"""

from dataclasses import replace
import json

from causal_frontier import frontier
from causal_population import Target, indexed, reference, target_step, write_waveform


MAXIMUM = 8
OUTPUT_LATENCY = 3
GLITCHES = ((741, 4), (783, 6))


def general_call_step(state, old, new):
    """Pure command-aware callback; None denotes a disabled participant."""
    if state is None:
        return None, (0, 0)
    successor, drive = target_step(state, old, new)
    if successor.kind == "data" and len(successor.received) > len(state.received):
        if successor.received[-1][1] not in (0x04, 0x06):
            successor = replace(successor, phase="ignore", selected=False, low=False)
            drive = (0, 0)
    return successor, drive


def general_call_fixture():
    """Return immutable clean/fault levels plus callback and initial state."""
    clean, ack_ticks = write_waveform(address=0, data=(0x06,), phase=15)
    glitched = list(clean)
    for start, width in GLITCHES:
        for tick in range(start, start + width):
            glitched[tick] = (0, glitched[tick][1])
    return dict(clean=tuple(clean), glitched=tuple(glitched), maximum=MAXIMUM,
                output_latency=OUTPUT_LATENCY, glitches=GLITCHES,
                ack_ticks=ack_ticks, step=general_call_step, initial=Target(address=0))


def run_selected(levels, thresholds, engine=indexed, capture=True):
    """Use audited bank filtering; unselected contexts never drive or decode.

    Context indices retain their real theta even for a singleton. Work counts
    from this helper include disabled filter contexts, so they are not a measure
    of the cost of a dedicated single-target implementation.
    """
    active = frozenset(thresholds)
    if not active or any(type(t) is not int or not 1 <= t <= MAXIMUM for t in active):
        raise ValueError("thresholds must be a nonempty subset of 1..8")
    return engine(levels, MAXIMUM, general_call_step,
                  lambda theta: Target(address=0) if theta in active else None,
                  output_latency=OUTPUT_LATENCY, capture=capture)


def data_bytes(state):
    return tuple(value for kind, value in state.received if kind == "data")


def witness_report():
    """JSON-serializable results, after exact reference/indexed/frontier checks."""
    fixture = general_call_fixture()
    populations, work = {}, {}
    for label in ("clean", "glitched"):
        levels = fixture[label]
        bank = run_selected(levels, range(1, 9), reference)
        direct = run_selected(levels, range(1, 9))
        shared = frontier(levels, MAXIMUM, general_call_step, fixture["initial"],
                          output_latency=OUTPUT_LATENCY)
        assert bank["frames"] == direct["frames"] == shared["frames"]
        assert bank["final"] == direct["final"] == shared["final"]
        populations[label] = direct
        work[label] = dict(reference=bank["stats"], indexed=direct["stats"],
                           frontier=shared["stats"])
    singles = [run_selected(fixture["glitched"], (theta,)) for theta in range(1, 9)]
    population_bytes = [data_bytes(s) for s in populations["glitched"]["final"].states]
    singleton_bytes = [data_bytes(run["final"].states[i]) for i, run in enumerate(singles)]
    pair = run_selected(fixture["glitched"], (5, 7))
    controller_acks = {
        name: tuple("ACK" if run["frames"][tick].raw[1] == 0 else "NACK"
                    for tick in fixture["ack_ticks"])
        for name, run in (("singleton5", singles[4]), ("singleton7", singles[6]),
                          ("pair_5_7", pair), ("population", populations["glitched"]))
    }
    sample_tick = 832
    sample = populations["glitched"]["frames"][sample_tick]
    alone = singles[6]["frames"][sample_tick]
    return dict(maximum=MAXIMUM, output_latency=OUTPUT_LATENCY,
                input_ticks=len(fixture["glitched"]), glitches=GLITCHES,
                ack_ticks=fixture["ack_ticks"], controller_acks=controller_acks,
                clean_population_bytes=[data_bytes(s) for s in populations["clean"]["final"].states],
                glitched_population_bytes=population_bytes,
                glitched_singleton_bytes=singleton_bytes,
                singleton_byte_set=sorted({b for row in singleton_bytes for b in row}),
                population_only_bytes=sorted({b for row in population_bytes for b in row}
                                             - {b for row in singleton_bytes for b in row}),
                two_target_reduction=dict(thresholds=(5, 7),
                                          together=[data_bytes(pair["final"].states[i - 1])
                                                    for i in (5, 7)],
                                          decoded_alone=[singleton_bytes[i - 1] for i in (5, 7)]),
                causal_sample=dict(tick=sample_tick, theta=7,
                                   external=fixture["glitched"][sample_tick],
                                   population_raw=sample.raw, singleton_raw=alone.raw,
                                   low_drivers=[i + 1 for i, d in enumerate(sample.drives) if d[1]],
                                   population_partial_value=sample.states[6].value,
                                   singleton_partial_value=alone.states[6].value),
                unexpected_byte_acknowledged=any(
                    s.ack_assertions > 1 for s in populations["glitched"]["final"].states
                    if data_bytes(s) == (0x04,)),
                qualification="Received bytes only; no reset or address programming. "
                              "The unexpected byte completes during the STOP preamble "
                              "and is not acknowledged before STOP. Theta7 alone NACKs "
                              "at the controller's command ACK sample despite later "
                              "decoding 0x06. A peer masks that NACK. This does not "
                              "show fault-free singletons or that sweeps miss every fault.",
                exact_frames_match=True, work=work)


if __name__ == "__main__":
    print(json.dumps(witness_report(), indent=2))
