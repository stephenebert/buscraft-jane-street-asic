# Causal virtual peripheral experiment

September 19, 2026. This is an architecture experiment, not the selected chip
design and not an established novelty claim.

## Question

Can one small programmable engine emulate a population of active peripherals
with different input-filter settings? Their outputs share one open-drain bus,
so one device's response changes the signal subsequently observed by all of
them. This represents one interacting population, not independent hypothetical
tests against the same controller.

The earlier receiver-agreement experiment was passive and could delay its
answer. This experiment requires causal outputs and includes their feedback.

## Indexed maturity service

For thresholds theta = 1..N, a wire whose latest transition occurred at time a
can mature for only receiver theta = t-a at time t. Two wires therefore produce
at most two candidate context visits per modeled tick. If their receiver
addresses match, their changes are applied together.

One raw transition restarts the whole family by resetting one age counter.
There is no per-receiver filter timer. Receiver states remain separate; this
does not compress their protocol execution.

The model expires existing deadlines before processing a new raw transition
on the same tick. Outputs commit with an explicit fixed latency; the bus then
resolves all pull-low intents atomically. Thresholds are positive integers.
Analog behavior, sub-tick glitches, metastability, arbitrary per-wire threshold
pairs, duplicate thresholds, and independent device timers are outside the model.

## Behavioral evidence

[causal_population.py](../../../experiments/causal_population.py) contains two models:
an independent bank of pending deadlines and the indexed implementation. Tests
compare every participant's state, accepted pins, output commands, applied
drives, and the resulting bus, including feedback.

The checks cover all 1,024 length-five two-wire histories at three output
latencies, 100 randomized 64-participant feedback cases, simultaneous accepted
edges, exact-width pulses, and ordering of delayed drive commands.

A deliberately limited, write-only I2C target callback supports a concrete
example. Sixty-four targets at address 0x50 acknowledge a clean write of 0x0A.
In an eight-target example, a four-tick SCL glitch makes thresholds 1-4 receive
0x05 while thresholds 5-8 receive 0x0A, with different ACK timing. These are
digital simulations with a fixed controller waveform. They do not demonstrate
a physical device, arbitrary controller behavior, recovery, or full I2C support.

The underlying filter-mismatch failure is known; see [TI SCPA069](https://www.ti.com/lit/pdf/scpa069).

## RTL and mapped area

[threshold_dispatch.v](../../../experiments/rtl/threshold_dispatch.v) implements only
the two age counters, candidate addresses, simultaneous-event coalescing, and
registered event outputs. It does not contain context memory, a programmable
execution engine, output aggregation, synchronizers, or a host interface.

An independently written Verilog testbench uses individual receiver deadlines.
It checks all 16,384 length-seven two-wire histories for N=4, plus directed and
seeded random cases for N=1, 8, 32 and 64. Across these runs it checks 268,474
ticks. These are simulation checks, not an unbounded formal proof.

| Receiver capacity | Mapped cells | Cell area, square micrometers |
| --- | ---: | ---: |
| 1 | 31 | 840.0672 |
| 4 | 69 | 1438.8192 |
| 8 | 89 | 1770.8544 |
| 32 | 123 | 2411.3376 |
| 64 | 134 | 2679.6042 |

These figures use the actual `sg13cmos5l` standard cells at the typical 1.20 V,
25 C library corner. They are the sum of mapped cell areas, without placement,
routing, clock-tree overhead, or a frequency target. They do not establish
full-chip fit or speed. `experiments/dispatch_results.json` (engineering checkout only)
records source hashes, versions and cell counts.

## Closest prior art and the unresolved advantage

[Varghese and Lauck, Appendix A](https://www.cs.columbia.edu/~nahum/w6998/papers/ton97-timing-wheels.pdf)
already describe hardware counters walking timer arrays and returning due queue
addresses. Shared filtering with context storage is also established. The
possible specialization here is direct age addressing of live peripheral
contexts with an implicitly restarted filter family. A bounded search has not
established that this specialization is unpublished.

The most important limitation is that **constant peak visits per tick does not
mean constant work per input edge**. A sufficiently long raw level still causes
up to N maturities on each wire. The independent reference's larger operation
count is not a fair performance baseline for a novelty claim: an optimized CPU
can use exactly the same indexing algorithm.

If a serial programmable transition takes K core cycles, servicing two visits
per modeled tick requires at least 2K cycles plus overhead. For example, K=8
at 50 MHz already requires at least 320 ns per tick, too coarse for a 20 ns
threshold spacing. A queue changes the deadline problem; it does not remove it.
Pipelining would need context forwarding and measured memory/logic timing.

The external pad, synchronizer, execution and output delays also affect what
the virtual devices observe about their own outputs. The fixed-latency software
model does not establish those physical delays.

**Current decision:** retain this as a tested baseline and a narrow open
hypothesis. The small dispatcher is not enough to select the architecture.
A useful continuation must reduce actual causal execution work, or demonstrate
an advantage over optimized indexed firmware with the complete I/O path included.

The subsequent [causal frontier experiment](causal-frontier.md) reduces decoder
work by sharing provisional state transitions and projecting their aggregate
outputs. It has a working behavioral model and different hardware risks. Its
results must not be attributed to this small indexed dispatcher.

## Reproduction

Run the Python checks:

```sh
python3 -m unittest discover -s experiments -p 'test_causal_population.py'
```

The RTL runner expects Yosys, Icarus Verilog and vvp in a supplied directory,
and the pinned CMOS5L Liberty file:

```sh
python3 experiments/check_dispatch.py --tool-bin /path/to/bin \
  --liberty /path/to/sg13cmos5l_stdcell_typ_1p20V_25C.lib \
  --output experiments/dispatch_results.json
```

The current local tools are the official YosysHQ OSS CAD Suite darwin-arm64
release dated 2026-09-19, downloaded under ignored `build/tools`. Archive SHA256:
`01577fe50829202f76013a30606193134778f577b7a959618dc4ffe94c9a037e`.
The Liberty source is [IHP revision 2bbec755](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/2bbec755dc67ca3db0261c3d6163e15735d66710/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib),
the revision pinned by Tiny Tapeout's CMOS5L installation script when checked.

## Separate verification groundwork

[timed_io_search.py](../../../experiments/timed_io_search.py) searches a deliberately
small instruction template using complete finite cycle traces and a separate
direct waveform oracle. It excludes 5,437 shorter template candidates and
checks 46,656 finite cases. Its four-instruction loop replacing a ten-instruction
unrolled frame is routine loop compaction, not an original optimization or a
competitive result. Autopull is disabled; it is not a complete PIO model.

This groundwork must not be presented as a new invention of superoptimization
or timing-aware ISA design. [Dittmann and Hurley, 2005](https://dominoweb.draco.res.ibm.com/reports/rz3611.pdf)
already synthesize instruction sets for reactive processors under external
I/O deadlines. A future contribution would need a new checked result beyond
these familiar techniques.
