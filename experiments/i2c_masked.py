"""Host baseline that shares complete receiver states across threshold masks.

Unlike adjacent-interval grouping, equal states share one record even when
their thresholds are nonadjacent. Membership is a Python integer bitset with
bit theta-1 denoting that threshold. This implementation reuses normalized
input classification and decoder semantics, so it is a performance baseline,
not an independent correctness oracle. It is not an RTL or silicon result.
"""

from i2c_agreement import State, advance, mask, semantic, transitions


def _runs(members):
    """Yield adjacent inclusive threshold ranges using bit operations."""
    while members:
        offset = (members & -members).bit_length() - 1
        shifted = members >> offset
        width = (shifted ^ (shifted + 1)).bit_length() - 1
        yield offset + 1, offset + width
        members ^= ((1 << width) - 1) << offset


def _groups(states):
    return sorted(
        (low, high, state)
        for state, members in states.items()
        for low, high in _runs(members)
    )


def _region_count(states):
    # Python 3.9 lacks int.bit_count. Each set bit with an unset predecessor
    # starts a run; count it in C instead of walking individual thresholds.
    return sum(bin(members & ~(members << 1)).count("1") for members in states.values())


def _semantic_regions(observations):
    regions = []
    for (active, bits, value, output), members in observations.items():
        for low, high in _runs(members):
            regions.append({"thresholds": [low, high], "active": active,
                            "bits": bits, "value": value, "output": output})
    regions.sort(key=lambda entry: entry["thresholds"][0])
    return regions


def analyze_masked(changes, maximum, snapshots=False, capacity=None):
    """Analyze all thresholds, sharing equal complete states by membership.

    Complete results have the same observable signature as ``analyze``.
    ``peak_groups`` counts adjacent state regions for direct comparison;
    ``peak_states`` counts the distinct state records actually stored here.
    Capacity bounds distinct state records, not adjacent regions. Exceeding it
    returns an explicit inconclusive result rather than a complete trace.

    The timed path does not enumerate singleton receivers. Each raw batch
    partitions a state's mask into at most four accepted-pin combinations.
    Adjacent ranges are constructed only for final output, a first divergence
    report, or optional snapshots. All observations are recorded before equal
    next states merge, including unequal bytes followed by equal states.
    """
    if capacity is not None and (type(capacity) is not int or capacity < 1):
        raise ValueError("capacity must be a positive integer")
    batches = transitions(changes, maximum)
    states = {State(): mask(1, maximum)}
    receipts, history = [], []
    first_split = None
    peak_groups = peak_states = 1
    visits = 0

    for tick, events in batches:
        next_states, emitted = {}, {}
        observations = {} if first_split is None else None
        updates = [(wire, level, (1 << dwell) - 1) for wire, level, dwell in events]

        for state, members in states.items():
            branches = [(members, state.pins)]
            for wire, level, accepted_mask in updates:
                partitioned = []
                for branch_members, pins in branches:
                    if pins[wire] == level:
                        partitioned.append((branch_members, pins))
                        continue
                    accepted = branch_members & accepted_mask
                    rejected = branch_members & ~accepted_mask
                    if rejected:
                        partitioned.append((rejected, pins))
                    if accepted:
                        new_pins = (level, pins[1]) if wire == 0 else (pins[0], level)
                        partitioned.append((accepted, new_pins))
                branches = partitioned

            for branch_members, pins in branches:
                next_state, output = advance(state, pins)
                visits += 1
                next_states[next_state] = next_states.get(next_state, 0) | branch_members
                if output is not None:
                    emitted[output] = emitted.get(output, 0) | branch_members
                if observations is not None:
                    interpretation = semantic(next_state, output)
                    observations[interpretation] = observations.get(interpretation, 0) | branch_members

        states = next_states
        peak_states = max(peak_states, len(states))
        peak_groups = max(peak_groups, _region_count(states))
        for (kind, value), members in sorted(emitted.items()):
            receipts.append((tick, members, kind, value))
        if observations is not None and len(observations) > 1:
            first_split = {
                "normalized_tick": tick,
                "earliest_observation_tick": tick + maximum,
                "raw_events": events,
                "regions": _semantic_regions(observations),
            }
        if capacity is not None and len(states) > capacity:
            return {"status": "inconclusive", "overflow_tick": tick,
                    "peak_groups": peak_groups, "peak_states": peak_states,
                    "capacity": capacity, "state_visits": visits,
                    "raw_batches": len(batches)}
        if snapshots:
            history.append((tick, _groups(states)))

    return {"status": "complete", "groups": _groups(states), "events": receipts,
            "first_split": first_split, "peak_groups": peak_groups,
            "peak_states": peak_states, "state_visits": visits,
            "raw_batches": len(batches), "snapshots": history}
