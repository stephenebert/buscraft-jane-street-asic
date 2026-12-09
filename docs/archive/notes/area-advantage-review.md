# A measured area tradeoff against Tempo

> **Historical single-engine experiment.** The 72.6% saving below belongs to
> the retired 64-word design, not the submitted two-engine Buscraft chip. Its
> sources and observations remain unchanged. For the current chip's area and
> qualification, use the [Buscraft physical review](../reviews/pin-routing-physical-review.md).

The complete programmable implementation has **72.6% lower summed
Liberty-reported cell area** than the pinned complete Tempo implementation
under the same declared standard-cell mapping flow. Both source designs have
demonstrated the bounded MCP23017 trigger task. This establishes a specific
resource advantage with capability tradeoffs; the previous debugging-outcome
comparison remains a tie.

This is useful evidence for choosing compact hardware for this application.
It does not establish that a developer diagnoses problems faster, that a
smaller single-engine architecture is a new invention, or that this project
is better than other GitHub projects overall.

## Measurement and falsifier

The [frozen plan](../../../experiments/area_advantage/plan.json) required at least
20% lower summed cell area at both declared ABC delay targets. It also required
complete public interfaces, writable instruction memories, unchanged qualified
source, no unsupported cells and an independent cell-area recount. Failure at
either target would prevent the declared resource claim.

| Complete implementation | Mapped cells | Summed Liberty-reported cell area |
| --- | ---: | ---: |
| Ours | 4,430 | 104,964.7032 |
| Tempo | 17,090 | 383,070.8322 |

The reduction is `1 - 104964.7032 / 383070.8322 = 72.5991%`. The same
Yosys and ABC executables, IHP CMOS5L typical library, driving cell, output load
and mapping sequence were used for both. Both complete Tiny Tapeout tops retain
their public host interfaces and writable instruction storage. Neither program
nor test traffic is built into the hardware. Both RTL memories are implemented
with standard cells; neither receives a new SRAM macro.

The 50,000 ps and 20,000 ps mapper requests produce byte-identical netlists
within each implementation. This is one result unchanged by those two settings,
not two different timing achievements. Neither request establishes an operating
frequency, static timing closure or routed footprint. The generic mapping flow
does not establish either design's minimum achievable area.

The comparator is
[Tempo revision 65e0a742](https://github.com/satyaammu93/jane-street-asic-2026/tree/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator).
Its fixed top contains two engines; no exposed parameter or preprocessor setting
selects a smaller supported configuration in this revision. This comparison
does not describe all later versions or all public projects.

## Tradeoffs that belong beside the saving

| Property | Ours | Pinned Tempo |
| --- | ---: | ---: |
| Engines | 1 | 2 |
| Protocol I/O | 4 | 8 |
| Writable instruction capacity | 1,024 bits | 3,072 bits |
| Loaded trigger instructions | 61 × 16 bits | (12 + 57) × 24 bits |
| Simulated clock in existing task qualification | 20 MHz | 50 MHz |
| Recognition-stage event latency | 225–250 ns | 125–130 ns |

Tempo's additional area provides additional capabilities: concurrent engines,
FIFO streaming, arithmetic, timestamps, program-memory readback, richer
diagnostics, independent dividers and timeouts, shared events, pin-ownership
protection and configurable open-drain behavior. Our trigger also uses almost
all of its instruction memory and is a one-shot with a 52.416 ms watchdog. The
tested Tempo firmware has no corresponding deadline.

The existing [robust-trigger comparison](robust-trigger-review.md) remains
unchanged: both pass 112 recognition conditions and 84 corrected native driver
conditions with matching driver outcomes; Tempo responds faster. Those tests
cover declared recipes, traffic prefixes, cadences and phases, not arbitrary
traffic or generally equivalent continuous analyzers. The new area metric
does not reverse that outcome comparison.

## Audit discovered a library discrepancy

Independent review found that two Liberty area entries disagree with the
matching LEF cell dimensions. One of these types, `sg13cmos5l_a22oi_1`, is used:
its Liberty area is 10.8486, while its LEF dimensions are 2.88 × 3.78, giving
10.8864 square micrometres. There are 52 such cells in ours and 427 in Tempo.
The other inconsistent type, `sg13cmos5l_sdfrbpq_2`, is absent from both mapped
designs.

The predeclared metric is the sum of Liberty entries, so the discrepancy does
not change that measured result. However, the table deliberately reports
**Liberty area units**, not geometry-verified square micrometres. The frozen
mapping runner's original `_um2` field names are retained as historical labels;
they must be read with this correction. The independent audit retains the
failed geometry crosscheck and separately reports the LEF-derived diagnostic.
No library, netlist or threshold was edited to make the checks pass.

For completeness, that later diagnostic sums cell rectangles to 104,966.6688
versus 383,086.9728 square micrometres, a 72.5998% reduction. This leaves the
threshold conclusion unchanged. It is neither the selected acceptance metric
nor a routed-area measurement.

The separate area auditor verifies every mapped instance against the library
and synthesis statistics, checks full ports and writable storage, and binds
the RTL to the previous task evidence. It rejects ten deliberately altered
records, including omitted cells, a false area total, a constant write enable,
initialized firmware, a missing host port and changed qualified source.

## New mapped-circuit functional check

Each of the four mapping outputs was compiled with the pinned IHP functional
cell models and the unchanged original qualification bench. Firmware was
loaded through the public host interface. No behavioral ASIC implementation
was compiled. Every newly emitted raw CSV matches its implementation's
previously audited RTL reference byte for byte:

| Mapped implementation | 50,000 ps mapper target | 20,000 ps mapper target |
| --- | ---: | ---: |
| Ours | 112 / 112 | 112 / 112 |
| Tempo | 112 / 112 | 112 / 112 |

These are 448 executions of the existing 112-condition matrix across four
outputs, not 448 distinct scenarios. The two outputs for each implementation
are byte-identical. A separate replay checker recounts the CSVs, checks the
compiled sources, netlist, firmware, original bench and runtime identities, and
rejects eight deliberately corrupted records. These are bounded zero-delay
functional results. The previous 84-case coupled native-driver results belong
to their earlier runs; they were not rerun on these new mapped netlists.

The [result receipt](../../../results/area_advantage.json) binds the
independent area report (`build/area-advantage-independent-02/audit.json`, not included),
independent replay report (`build/area-replay-independent-01/audit.json`, not included),
source identities and all four successful runs. The original mapping report
still says independent audit was pending; the later separate reports provide
that evidence without rewriting the original artifact.

Earlier attempts remain available: one mapping-reader preflight failure, one
independent-reader schema failure, the failed library/geometry crosscheck and
two container-launcher failures before DUT compilation. The receipt identifies
these separately from successful simulations. No failed attempt is counted
as a passing test.

## Reproduction and claim boundary

The [experiment instructions](../../../experiments/area_advantage/README.md) describe
the mapping, separate audit and mapped-netlist replay. This is an additive
experiment: production RTL, prior raw traces, existing reports and the frozen
reviewer release are preserved. The area evidence is a supplement to that
release, not evidence already contained in its archive.
The preservation check confirms that all 785 preexisting recorded files, Git
HEAD, Git index and the previous reviewer archive are unchanged.

Do not infer lower fabricated cost, a smaller Tiny Tapeout allocation, lower
power or energy, a physical timing margin, manufactured-silicon success, faster
human debugging or a competition award from these cell counts. The supported
comparison is compact implementation of the demonstrated bounded task, with
the broader and faster comparator's strengths kept visible.
