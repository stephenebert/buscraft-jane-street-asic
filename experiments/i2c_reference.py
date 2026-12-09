"""Independent sampled-digital I2C receiver with causal inertial filters.

The wire order is (SCL, SDA), initially stable at (1, 1). Both wires use the
same positive integer filter threshold. Filter deadlines run before raw
changes at the same tick, so a pulse exactly as wide as the threshold passes.
Accepted simultaneous pin changes are decoded together. In particular, SDA
changes denote START or STOP only if SCL is high both before and after the
update. This is a digital interpretation convention, not an analog I2C model.

No code or transition function is shared with the grouped receiver model.
"""


def _tick(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("%s must be a nonnegative integer" % name)
    return value


def reference(changes, threshold, observe=()):
    """Return ``state``, normalized ``events``, and requested ``snapshots``.

    ``changes`` contains strictly increasing ``(tick, (scl, sda))`` entries.
    Levels after the last entry persist indefinitely. ``observe`` contains
    nonnegative normalized ticks, whose actual observation times are shifted
    by ``threshold``. Duplicate observation ticks collapse to one snapshot.

    State is ``((scl, sda), active, bit_count, partial_value)``. Counts 0..7
    collect data; count 8 waits for ACK/NACK after a completed byte. Events are
    ``(normalized_tick, kind, value)`` with kinds start, restart, stop, byte,
    and ack. The ack value is the bus bit: zero for ACK and one for NACK.
    A snapshot is ``(state, (kind, value) or None)`` immediately after filter
    deadlines at that time. Event-free observation ticks still get snapshots.

    The result is a receiver interpretation, not a protocol compliance check.
    It does not model analog effects, independent wire thresholds, clock
    stretching policy, address meaning, or device-specific behavior.
    """
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, int)
        or threshold <= 0
    ):
        raise ValueError("threshold must be a positive integer")

    raw_changes = []
    previous_tick = -1
    for entry in changes:
        try:
            when, levels = entry
            scl, sda = levels
        except (TypeError, ValueError):
            raise ValueError("each change must be (tick, (scl, sda))") from None
        _tick(when, "change tick")
        if when <= previous_tick:
            raise ValueError("change ticks must be strictly increasing")
        if any(
            isinstance(level, bool)
            or not isinstance(level, int)
            or level not in (0, 1)
            for level in (scl, sda)
        ):
            raise ValueError("pin levels must be integer zero or one")
        raw_changes.append((when, (scl, sda)))
        previous_tick = when
    observations = sorted({_tick(when, "observation tick") for when in observe})

    raw = [1, 1]
    filtered = [1, 1]
    # Each independent wire either has no timer or (expiry, proposed level).
    pending = [None, None]
    active = False
    count = 0
    partial = 0
    raw_index = 0
    observation_index = 0
    events = []
    snapshots = {}

    while True:
        times = [timer[0] for timer in pending if timer is not None]
        if raw_index < len(raw_changes):
            times.append(raw_changes[raw_index][0])
        if observation_index < len(observations):
            times.append(observations[observation_index] + threshold)
        if not times:
            break
        now = min(times)
        old_scl, old_sda = filtered
        emitted = None

        # Apply all expiring filters before interpreting either wire.
        for wire in (0, 1):
            timer = pending[wire]
            if timer is not None and timer[0] == now:
                filtered[wire] = timer[1]
                pending[wire] = None
        scl, sda = filtered

        if old_scl == 1 and scl == 1 and old_sda != sda:
            if sda == 0:
                emitted = ("restart" if active else "start", None)
                active = True
            else:
                emitted = ("stop", None)
                active = False
            count = 0
            partial = 0
        elif old_scl == 0 and scl == 1 and active:
            if count == 8:
                emitted = ("ack", sda)
                count = 0
                partial = 0
            else:
                partial = (partial << 1) | sda
                count += 1
                if count == 8:
                    emitted = ("byte", partial)
                    partial = 0

        if emitted is not None:
            events.append((now - threshold, emitted[0], emitted[1]))

        if (
            observation_index < len(observations)
            and observations[observation_index] + threshold == now
        ):
            state = (tuple(filtered), active, count, partial)
            snapshots[observations[observation_index]] = (state, emitted)
            observation_index += 1

        # A raw transition cancels its old timer. Returning to the filtered
        # level needs no timer; otherwise the new level gets a fresh expiry.
        if raw_index < len(raw_changes) and raw_changes[raw_index][0] == now:
            _, levels = raw_changes[raw_index]
            for wire in (0, 1):
                if levels[wire] != raw[wire]:
                    raw[wire] = levels[wire]
                    pending[wire] = (
                        None
                        if raw[wire] == filtered[wire]
                        else (now + threshold, raw[wire])
                    )
            raw_index += 1

    return {
        "state": (tuple(filtered), active, count, partial),
        "events": events,
        "snapshots": snapshots,
    }


def _smoke():
    idle = ((1, 1), False, 0, 0)
    assert reference([], 2, [0]) == {
        "state": idle,
        "events": [],
        "snapshots": {0: (idle, None)},
    }

    pulse = [(0, (1, 0)), (2, (1, 1))]
    assert reference(pulse, 2)["events"] == [
        (0, "start", None),
        (2, "stop", None),
    ]
    assert reference(pulse, 3)["events"] == []

    # Data changes while SCL is low, with ample dwell on every level.
    changes = [(0, (1, 0))]
    when = 10
    last_bit = 0
    for bit in [int(bit) for bit in "10100101"] + [0]:
        changes.append((when, (0, last_bit)))
        changes.append((when + 3, (0, bit)))
        changes.append((when + 6, (1, bit)))
        last_bit = bit
        when += 10
    changes.append((when, (1, 1)))
    result = reference(changes, 2, [0, 86, 96, 100])
    assert result["events"] == [
        (0, "start", None),
        (86, "byte", 0xA5),
        (96, "ack", 0),
        (100, "stop", None),
    ]
    assert result["snapshots"][86] == (
        ((1, 1), True, 8, 0), ("byte", 0xA5)
    )
    assert result["state"] == idle

    # A simultaneous SCL rise and SDA change samples the new bit; it is not
    # START/STOP under the explicitly chosen interpretation convention.
    simultaneous = [(0, (1, 0)), (10, (0, 0)), (20, (1, 1))]
    assert reference(simultaneous, 2)["state"] == ((1, 1), True, 1, 1)
    restart = [(0, (1, 0)), (10, (0, 0)), (20, (0, 1)),
               (30, (1, 1)), (40, (1, 0))]
    assert reference(restart, 2)["events"] == [
        (0, "start", None), (40, "restart", None)
    ]

    for invalid in (0, -1, True, 1.5):
        try:
            reference([], invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid threshold was accepted")
    print("Independent I2C reference smoke checks passed.")


if __name__ == "__main__":
    _smoke()
