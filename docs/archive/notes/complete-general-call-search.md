# Bounded General Call search with qualified singletons

The seeded search found no `0x06` to `0x04` witness meeting the singleton
conditions below. It evaluated 11,540 distinct parameter descriptions from
12,000 draws, including 107,406 eligible two-target or three-target runs.
10,217 descriptions had at least two qualified singletons before the group
ratio restriction. This is a bounded negative result, not an impossibility
proof or evidence that physical devices cannot exhibit such a fault.

Run from the repository root with Python 3.9 or newer:

```sh
python3 experiments/search_complete_general_call.py --output experiments/complete_general_call_search_results.json
```

`--trials` defaults to 12,000. Without `--output`, the report goes to
`build/complete_general_call_search_results.json`. The checked-in
[report](../../../experiments/complete_general_call_search_results.json) records
the seed, counts, positive control, Python version, elapsed time, and SHA-256
hashes of the script and model sources. The script verifies that those sources
remain unchanged during the run. Timing is incidental and machine dependent.

## Exact scope

The fixed controller writes General Call address zero followed by `0x06`,
then STOP, using `write_waveform`. The existing command-aware Target callback
recognizes and acknowledges `0x04` and `0x06`; it implements no application
action such as resetting a device or programming its address.

- Clock phase lengths are 12, 15, 18, and 21 integer ticks.
- Common output transport delays are 0, 1, and 3 ticks.
- Each target has the same inertial threshold on SCL and SDA. Thresholds are
  drawn from 4 through 8, with distinct thresholds in a group and a maximum
  group ratio of 1.6. These are model parameters, not measured device timings.
- The seed is 581932. Each description injects one, two, or three SCL low
  pulses, choosing the pulse count from `(1, 2, 2, 3)` and widths from 1 through
  8 ticks. SDA is never modified directly.
- Pulse starts use external SCL rising edges plus an offset from
  `(-2, -1, 0, 1, 2, 3, 4, phase//2, phase-5, phase-3, phase-1)`.
  Three out of four trials restrict anchors to `[24,33]` or `[44,56]` clock
  phases, around the address ACK and later command bits. Other trials use all
  rising edges. The four phases and three latencies cycle deterministically.

A singleton qualifies only if its data-byte history is exactly `(0x06,)`,
both controller ACK samples observe SDA low, it records exactly two ACK
assertions and releases, it records one STOP, its final phase is idle, and the
final bus is high on both wires. Every member must qualify on its own under
the identical external waveform before its group is simulated.

The joint candidate screen accepts any member whose data-byte history is
exactly `(0x04,)`. It does not require successful joint ACKs or STOP before
flagging a candidate, so it is broader than a successful joint transaction.
No candidate passed even this broader screen. Other corrupted bytes are not
the search target.

## Checks and limits

The sparse simulator retains separate pending deadlines and drive state for
each participant. Before the search, 48 seeded random cases are checked
against the independent tick-by-tick reference. Checks compare complete final
Target states, final bus levels, and both ACK samples, not every intermediate
frame. Any candidate also requires reference checks of each singleton and the
joint run before being reported.

The positive control reproduces the earlier threshold-5/7 pair: each alone
eventually receives `0x06`, while the joint pair receives `0x06` and `0x04`.
It explicitly verifies that singleton 7 NACKs the command slot and fails the
stronger qualification. The pair's aggregate ACK does not repair that failed
singleton premise.

This is a sampled search, not exhaustive enumeration. Distinct descriptions
can produce the same waveform; overlapping pulses and pulses wholly within
an existing low interval are retained. There are no SDA glitches, varied
filter thresholds between a target's pins, analog effects, adaptive controller,
clock stretching, device application actions, or thresholds outside the stated
range. A larger or different search could produce a witness.
