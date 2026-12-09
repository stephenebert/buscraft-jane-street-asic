# Causal frontier hardware experiment

September 19, 2026. Three implementations pass their digital checks. The compact
frontier reduces the original frontier's area by about 43%, but beats the
optimized indexed baseline by only 2.78% at N=64 while retaining a four-region
capacity limit. It does not establish an overall ASIC advantage. This is a small
kernel experiment, not a complete protocol emulator.

## Comparable programmable behavior

Both kernels implement the same writable 64-entry transition table. Each entry
maps a two-bit FSM state and the old/new two-bit accepted pins to a new state and
two pull-low intents. Both use thresholds 1..N, expiry before same-tick raw input,
and a common positive output transport latency. The table is programmed while
disabled, so behavior can change without changing RTL.

The [frontier kernel](../../../experiments/rtl/frontier_kernel.v) stores up to four
regions and performs parallel splitting, merging and provisional transitions.
It faults explicitly when its capacity is exceeded. The
[indexed kernel](../../../experiments/rtl/indexed_kernel.v) stores all N contexts,
uses two shared ages, and has exactly two execution LUT read ports. It updates
aggregate drive counts only for the selected contexts. It has no region-capacity
failure. Neither design replicates N independent timers as a weak baseline.

Four callback states cannot implement the I2C examples elsewhere in this
repository. Those software operation counts are not performance measurements
for these kernels.

## Independent verification

The [testbench](../../../experiments/rtl/frontier_kernel_tb.v) was written from the
interface contract before inspecting either implementation. Its oracle has
separate deadlines, accepted pins, states and delayed drives for every receiver.
It compares resolved pins and every accessible context after each tick.

All three implementations pass five recorded configurations: N=4 at L=1 and 3,
N=8 at L=2, and N=64 at L=1 and 7. The N=4/L=1 run enumerates all 1,024
five-tick two-wire histories. Other checks use seeded random runtime tables,
longer traces, equal-time transitions, near-overflow timestamps and expected
capacity failures. Reaching the timestamp limit faults before wrapping. Faults
release outputs and remain sticky until reset or disable.

These are finite simulation checks, not formal equivalence for all programs
and input histories. The bench's clock period does not demonstrate achievable
silicon frequency.

## Initial mapped area

Both measurements use R=4 where applicable, twelve-bit timestamps and L=1.
The wrappers remove diagnostic outputs before mapping. The table storage and
execution circuitry remain present.

| Kernel | N | Mapped cells | Cell area, square micrometers |
| --- | ---: | ---: | ---: |
| Initial frontier | 8 | 7,551 | 106,380.8046 |
| Compact frontier | 8 | 4,251 | 61,229.8008 |
| Indexed | 8 | 1,605 | 33,085.7730 |
| Initial frontier | 64 | 9,260 | 124,457.9742 |
| Compact frontier | 64 | 5,204 | 70,605.1836 |
| Indexed | 64 | 3,889 | 72,626.2362 |

The initial frontier uses about 3.22 times the indexed cell area at N=8 and 1.71 times
at N=64, despite its capacity restriction. Fewer software decoder evaluations
do not imply less hardware. Parallel rebuilding and extra table read paths cost
more than this small bank of contexts saves.

The compact frontier is 85.1% larger than indexed at N=8 and 2.78% smaller at
N=64. It uses more mapped cells at both sizes. Its capacity restriction makes
that small N=64 area difference insufficient evidence of an overall benefit.

`experiments/frontier_kernel_results.json` (engineering checkout only) and
`experiments/frontier_compact_kernel_results.json` (engineering checkout only)
record source hashes, complete simulation summaries, cell types, tool versions
and the pinned CMOS5L library. These are mapped cell-area sums at the typical
1.20 V, 25 C corner. There is no placement, routing, clock tree, pad timing or
maximum-frequency result. The source reset styles also differ: asynchronous in
the frontier and synchronous in the indexed implementation.

## Physical interface qualification

The digital experiment receives an external driver's release intent separately
and resolves it with its own drive. A real open-drain pad cannot reveal that
external intent while this chip holds the line low. Its observed level cannot
simply be connected to this experiment's `ext_release` port.

A physical version must consume observed pin samples with explicit synchronizer
and sampling latency, and its reference model must include that latency. A
common integer input transport delay D shifts sustained-edge response latency
to D+theta; it does not change the inertial pulse-width rejection threshold
theta. A transported sampled pulse keeps its width.

A causal digital wrapper can supply sample[t] = pad[t-D], with D >= 1, obtain
drive[t] = command[t-L], and resolve pad[t] from external intent and the delayed
output enables outside the engine. Both the indexed bank and frontier must
consume the same samples, expiring old deadlines before incorporating a sample
change. This is a proposed interface correction, not implemented here. Actual
synchronizer capture, metastability and pad delay still need characterization.
The digital tests do not establish a pad-ready circuit or nanosecond timing.

## Measured compact implementation

After each raw change, every region's remaining events refer to the two global
latest raw-edge times. Storing those times separately in every region is
redundant. The pending wire mask is derivable from the base accepted pins XOR
the current raw pins. Only two shared maturity boundaries can split the entire
partition, so R regions become at most R+2 before merging.

There are also only two possible new-pin vectors during a rebuild: the final
raw value, and the intermediate value after the older pending wire changes.
Selecting those vectors in shared LUT logic before selecting each region's
state reduces duplicated read logic. The
[compact implementation](../../../experiments/rtl/frontier_compact_kernel.v) also
derives successor pins and removes 120 stored bits at R=4. Its results appear
above. It passes the same independent checker without changing the oracle.

The next meaningful comparison must use protocol state that affects behavior
or a measured callback execution cost. A transition cache is a necessary
comparator for expensive pure callbacks: indexed receivers often execute the
same complete-state/pin transition at successive ticks, so caching could avoid
most callback work without frontier bookkeeping. Dummy state padding and an
uncached interpreter alone would give misleading advantages.

## Reproduce

```sh
python3 experiments/check_frontier_kernel.py --kernel both \
  --tool-bin /path/to/bin --liberty /path/to/sg13cmos5l_stdcell_typ_1p20V_25C.lib \
  --output experiments/frontier_kernel_results.json
python3 experiments/check_frontier_kernel.py --kernel frontier_compact \
  --tool-bin /path/to/bin --liberty /path/to/sg13cmos5l_stdcell_typ_1p20V_25C.lib \
  --output experiments/frontier_compact_kernel_results.json
```

See [the kernel contract](../../../experiments/rtl/frontier_kernel_notes.md) for
programming, tick ordering, valid parameters and fault behavior.
