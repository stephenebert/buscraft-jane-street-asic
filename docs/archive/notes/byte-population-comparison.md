# Byte-population hardware comparison

September 20, 2026. This experiment evaluates the remaining state-update
hypothesis from [the proposal](receiver-population-proposal.md). It uses real
byte storage, loaded firmware and feedback through observed digital pin samples.
It is a custom two-wire protocol, not an I2C implementation or complete ASIC.

**Result:** the energy hypothesis survives in this mapped-cell model at N=64.
The frontier uses 12.39–12.65% less estimated cell power than the eight-context
interner, but 34.60% more area. At N=8, direct indexing is both smaller and lower
power. All implementations meet the same 20 MHz response contract in these
tests. This is a measured tradeoff, not an overall superiority or novelty proof.

## Mapped area

| Receivers | Indexed, µm² | Interned, µm² | Frontier, µm² | Frontier vs best comparator |
| --- | ---: | ---: | ---: | ---: |
| 8 | 82,028.9 | 115,858.7 | 177,097.3 | 115.9% larger |
| 64 | 237,309.2 | 142,108.8 | 191,271.7 | 34.6% larger |

All six mappings retain exactly 640 reachable instruction bits. Explicitly
selecting the 40 reachable addresses removes unused instruction words equally
from every implementation. The frontier uses fewer flip-flops than the interner
at N=64, 1,064 versus 1,168, but its larger combinational circuit outweighs that
storage saving. These figures are standard-cell areas, not placed core areas.

## Timing, activity and power

| Receivers | Engine | Unrouted minimum period, ns | Clean mask 00, mW | Clean mask A5, mW | Cancellation/recovery, mW |
| --- | --- | ---: | ---: | ---: | ---: |
| 8 | Indexed | 4.27 | 1.0322 | 1.0342 | 1.0296 |
| 8 | Interned | 8.74 | 1.0713 | 1.0737 | 1.0723 |
| 8 | Frontier | 19.47 | 1.1931 | 1.1974 | 1.1955 |
| 64 | Indexed | 5.61 | 3.1481 | 3.1513 | 3.1125 |
| 64 | Interned | 10.31 | 1.3572 | 1.3589 | 1.3517 |
| 64 | Frontier | 19.52 | 1.1855 | 1.1879 | 1.1843 |

Power is estimated at 20 MHz, not at each design's estimated minimum period.
The longer frontier path leaves less setup margin; it does not reduce throughput
at the common clock. Input sampling and the two-tick output transport are the
same. Compare within a population size: host dwell times differ between N=8
and N=64, so those rows are not equal-work comparisons across sizes.

At N=64 the frontier reduces total physical flip-flop Q changes by
77.96–78.64% relative to interning, including all allocation, region, scheduling
and output bookkeeping. On the clean mask-00 trace, that is 55,492 changes versus
258,777 over the same 24,780 ticks. The reduction is much larger than the power
saving because unchanged registers still consume clock-related cell power and
combinational logic also costs energy.

At N=8 the frontier reduces Q changes by about half relative to direct indexing,
yet uses 15.58–16.12% more estimated power. Fewer changed register bits alone do
not establish lower energy. All 18 measured mapped replays and 12 complementary
power-up controls pass. Every measured trace has zero unknown Q values and zero
unannotated OpenSTA pins.

## Decision

Retain the frontier as a research candidate with a demonstrated, restricted
energy tradeoff. Do not claim that the stronger comparator eliminated every
benefit: the N=64 power result is positive in this model. Equally, do not promote
it to the central competition architecture on these measurements alone. The
extra area, finite region capacity and unmeasured physical power remain costs,
and no controller-testing application has yet shown that this tradeoff matters.

The [subsequent application gate](receiver-population-application-gate.md)
examined eight failure families and found no compelling fit. Keep these kernels
and tests as research, leave the main chip unchanged, and set the frontier aside
as the active main-submission direction.
These results neither establish nor disprove the exact algorithm's originality,
and they provide no estimate of competition selection odds.

## Workload and meaningful state

Every receiver has an eight-bit working shift register, an eight-bit saved
byte, a three-bit counter and a three-bit phase. A 26-bit complete context also
includes accepted pins and pull-low commands. Sixty-four writable 16-bit action
slots select shift, save, counter, phase and drive operations. Forty addresses
are reachable; the common datapath explicitly selects those five event codes
so synthesis can remove the other slots consistently.

Loaded firmware receives a byte, acknowledges it, and transmits the saved byte
XOR a configured mask. An interrupted partial write can instead be followed by
read clocks returning the previous completed byte. The host checks that reply
on the resolved data pin. Thus saved and partial working data have independently
observable consequences; their storage is not padding added to favor sharing.

The masks change the payload computation, and additional random programs
exercise the action fields beyond this firmware. All operations use old
context values. There are no autonomous per-receiver timers or external side
effects in the callback. See the [exact contract](../../../experiments/rtl/byte_population_contract.md).

## Three implementations

- **Indexed:** one 26-bit context per receiver. Two shared input ages select at
  most two updates each tick; equal-age edges execute one combined update.
  Incremental counts produce the aggregate drive. There is no decoder or timer
  replicated for every receiver.
- **Interned:** the same age dispatch, but receivers hold IDs into eight shared
  complete contexts. Reference counts, equality searches, allocation and
  same-tick reclamation are included. Both overwritten references are released
  before allocating their replacements. Pool exhaustion is an explicit fault.
- **Frontier:** four threshold regions, shared edge anchors and up to two
  provisional successors per region. Rebuilding, cancellation, merging, output
  aggregation and capacity detection are included. Successor accepted pins
  are derived instead of stored redundantly.

Every design includes the runtime action memory, callback datapath, output
transport, timestamp exhaustion detection and fault outputs. The mapped wrapper
also includes input sampling registers and the disabled-only XOR configuration
register. Debug outputs are removed before mapping. Reset conventions match.

Direct storage can be better than interning for small populations, so the
comparison uses the best appropriate indexed variant at each size. The eight
pool slots and four regions are different capacity limits. The direct indexed
engine covers all N contexts without either limit; that advantage remains part
of the result.

## Sampling and response contract

Logical filter expiry precedes ingestion of a new sample at the same tick.
Targets share both resolved wires. Their pull-low commands enter a common
two-tick output transport pipeline, and the resolved result feeds back into
their input filters. No engine receives a hidden external-driver release
intent as if it were a pad signal.

Direct RTL checks exercise several input/output delay arrangements. In the
mapped closed-loop bench, the host updates after a rising clock edge. A single
wrapper input register plus the engine's registered ingestion gives two ticks
from a post-edge pad value to ingestion. The gate-level reference therefore
uses input delay two and output delay two. This convention was checked
explicitly rather than treating the wrapper's register count as the entire
feedback delay.

All population thresholds remain integer sampling ticks. These digital tests
do not characterize analog filters, metastability, voltage thresholds, board
loading or pad setup/hold behavior.

## Independent verification

[The reference](../../../experiments/byte_population_reference.py) models separate
cancelable deadlines for each receiver and resolves their delayed outputs. Its
echo behavior is written directly as protocol actions. A separate instruction
interpreter checks the generated firmware against that behavior. Neither
depends on the hardware implementations' shared callback function.

The unit suite covers every byte with five XOR masks, arbitrary contexts,
action-field combinations, exact filter boundaries, retained-byte readback,
feedback and timing faults. RTL replay compares every receiver's complete
context and the resolved pins on every valid tick. It includes loaded random
programs, attempted program writes while enabled, same-tick events, canceled
pulses, divergence, recovery and deliberate capacity exhaustion.

All 10 reference unit tests and 148 RTL replays pass. The replays compare
30,966,560 complete receiver contexts across 573,512 valid ticks. Thirty-three
replays deliberately end in a checked capacity or timestamp fault. These finite
tests establish agreement on their inputs, not a proof for arbitrary firmware
and input histories.

A four-region failure ends the valid comparison at its exact fault tick. Tests
then require output release, sticky fault behavior and clearing on disable.
The corrupted-frame scenario is additionally checked with eight frontier
regions to test recovery beyond the smaller implementation's capacity. The
eight-region variant is a functional test, not the mapped four-region design.

## Measurement limits

Mapped area uses the pinned CMOS5L typical-corner library, with identical
mapping constraints. Runtime program contents remain writable. The mapper
checks that all 640 reachable instruction bits survive and that no latches or
unmapped cells remain.

OpenSTA estimates maximum-path setup timing at a 50 ns clock period. It uses
Liberty cell delays, ideal clock distribution, 0.1 ns clock and input slew,
stated port loads and no routed parasitics. This is an unrouted setup estimate,
not hold verification, timing closure or a maximum-frequency claim.

Activity comes from zero-delay simulation of the mapped standard cells in a
closed loop with the same host and independent reference. Every physical
flip-flop's Q output is counted once, including context, allocation, timing and
other metadata. These are changed register bits, not register-write counts.
Stable instruction registers still contribute clock-related cell power.

One factored reset cone in the mapped indexed N=64 design computes
`~(Q | ~Q)` under reset. It resets to zero for either Boolean power-up value,
but remains unknown in four-state simulation starting at X. The gate bench
therefore initializes physical flip-flops only before reset, using zero, one
and a deterministic random pattern. All patterns must converge to the same
complete post-configuration register state and recovery-fixture activity.
No state is forced during execution, and any later unknown register value
fails the measurement. This finite convergence check is not a universal reset
proof or an analog power-up model.

Power uses the mapped VCD and Liberty models, with annotation coverage checked.
It excludes configuration loading, physical glitch power, clock-tree buffers,
wires and analog pads. Comparisons pair the same population size, host trace,
frequency and completed work. They are estimates of these implementations, not
measured silicon energy or a lower bound on every possible frontier design.

## Reproduce

```sh
python3 -m unittest discover -s experiments -p test_byte_population_reference.py -v
python3 experiments/check_byte_population.py
python3 experiments/measure_byte_population.py
python3 experiments/analyze_byte_population.py
```

The JSON reports record source and tool hashes. Mapped netlists, logs and
waveforms are generated under `build/byte-population`; the committed reports
are functional checks (`results/byte_population_checks.json`, not included),
[cell mapping](../../../results/byte_population_mapping.json) and
[timing and activity](../../../results/byte_population_timing.json).
