# Configurable pins fit the existing chip

Fresh placement, routing, extracted timing, routed-gate replay and all nine
official Tiny Tapeout prechecks pass for the pin-routing candidate. The
verified `b352ee5` fixed-bank release remains preserved. These qualified
candidate bytes are now the selected Buscraft circuit; the
[migration guide](../../pin-routing-migration.md) separates the retained physical run
from the new adapter and release checks.

The useful result is straightforward: either engine can now select any of the
eight physical protocol pins, with shared input observation and exclusive
output ownership, within the same **6×4 footprint and 20 MHz clock target**.
Both engines retain 128 instruction words and four logical pins. Routing does
not consume firmware words or add physical pins.

![Qualified Buscraft layout with a magnified wiring region](../../figures/layout-detail/qualified-layout-detail.png)

The 1,289.28 × 710.64 µm block and a magnified region of its actual placed
cells and lower-metal wiring. Only selected layers are shown for legibility.
[Source hashes, coordinates and rendering instructions](../../figures/layout-detail/README.md)
bind the view to the qualified GDS and cell library. The
[original flow render](../../../results/pin_routing_evidence/layout.png) is preserved.
This illustration adds no physical qualification; the checks below establish
the recorded results.

## Cost and timing

The candidate was built from fresh synthesis with the same constraints, tool
image, PDK and Tiny Tapeout template as the qualified fixed-bank design. No
earlier placement or routing state was imported, and no acceptance limit was
relaxed. The die remains 1,289.28 × 710.64 µm.

| Routed resource | Fixed-bank baseline | Configurable pins |
| --- | ---: | ---: |
| Standard-cell area | 560,082 µm² | 580,339 µm² |
| Fraction of the 902,417 µm² core occupied | 62.06% | 64.31% |

The routed standard-cell area increases **3.62%**. The earlier same-library
synthesis screen measured 4.46%; these are different measurements, not
interchangeable estimates. Unoccupied core area is not a promise that an
arbitrary new feature will route successfully.

| Extracted timing corner | Worst setup slack | Worst hold slack |
| --- | ---: | ---: |
| Fast, 1.32 V, −40 °C | +28.502121 ns | +0.143417 ns |
| Slow, 1.08 V, 125 °C | +26.681607 ns | +0.690946 ns |
| Typical, 1.20 V, 25 °C | +27.838280 ns | +0.343336 ns |

All three use nominal extracted interconnect RC. Every configured corner has
zero setup, hold, slew, capacitance and fanout violations. The final coverage
reports contain no unconstrained-endpoint or unpropagated-clock warnings.
The 128 raw unannotated drivers are unused clock-load outputs; the flow's
filtered count is zero. These margins establish the recorded 20 MHz target,
not a tested higher operating frequency.

The full flow exits successfully. All 28 checks in
`tools/check_physical_reports.py` pass, including zero router DRC, Magic DRC,
configured LVS and antenna violations. The separate, unmodified official
precheck passes all nine checks with no errors, failures or skips. Its full
CMOS5L KLayout rule deck checks the exact exported GDS, including the contact
and via enclosure rules. The local precheck took about 67 minutes.

The configured LVS check compares a routed DEF/LEF-based extraction with the
powered netlist. Magic DRC reads the final KLayout GDS. Transistor-level LVS
extracted directly from that final GDS was not run.

## The routed circuit still behaves correctly

The final netlist passes 151 routing cases with 1,758 public-port assertions.
All four recorded traces match the RTL traces, covering 13,030 captured
cycles. The same UART programs exchange `0xa5` on physical pin 6 and then pin
2, with a separate decoder checking the observed output.

A second fixture preserves the existing applications: 32 compatibility cases,
11,610 assertions, and two matching 16,000-cycle UART traces. Its decoder
recovers `IRQ READY\r\n`. The only fixture adjustment is moving the old invalid
readback selector from 2 to 6 because selectors 2–5 now have a defined purpose.
The old fixture remains intact.

The first gate-replay attempt failed during compilation because the runner
omitted the PDK's UDP primitive file. That attempt is retained. Adding the
unchanged, pinned library file fixed the test setup; no candidate RTL, netlist
or test expectation changed. The second attempt passes. Replay is functional
simulation without SDF; the extracted timing checks are separate evidence.

The flow also exported SDF delay files for all three corners. A later
[SDF inventory](sdf-review.md) checks the retained local and hosted files
against the qualified netlist. Each has 30,200 matching timed instances and
67,028 interconnect entries whose endpoints resolve to the same net. Local
and hosted files differ only in their DATE headers. Seven deliberately
incorrect inputs are rejected. The audit records omitted physical cells,
disconnected clock-load outputs and empty delay values; it does not establish
simulator annotation coverage or execute SDF timing checks. Hosted hashes
come from the original run receipt; the local SDF hashes are new observations.

## Scope and evidence

This is qualification of a routed block under the recorded models. It does
not establish package or board timing, analog pin behavior, arbitrary reset
release, top-level power integrity or manufactured-silicon operation. The
flow uses generic block I/O constraints: 10 ns external delays, 6 fF output
loads and 0.25 ns clock uncertainty.

A later [20 MHz load and input-transition study](../../io-timing-envelope.md) keeps
the same layout, nominal RC and external timing budgets. All three corners
pass with a 20 fF block output load, a 0.5 ns non-clock input transition, and
both changes together; the original 6 fF control reproduces the table above.
A 500 fF diagnostic load fails capacitance and slew checks. The study retains
the original input model's below-table transition observations and does not
turn block constraints into board electrical ratings.

Tool warnings remain in the logs. The bounded pin-number comparison produces
one width-expansion lint warning. The router's seven unsupported enclosure
syntax warnings match the baseline; the independent official geometry check
passes the corresponding enclosure rules. KLayout DRC within the physical
flow, GDS XOR and EQY are disabled
by the inherited configuration; the separate official precheck supplies the
KLayout checks. Passing the configured flow is not exhaustive equivalence.

The [experiment guide](../../../experiments/pin_routing/README.md#physical-qualification)
gives reproduction commands and the required cached assets. The
[prototype summary](../../../results/pin_routing_prototype.json) binds the receipts
and exact source hashes. The
combined qualification audit (`results/pin_routing_evidence/physical_qualification.json`)
passes: it matches the raw timing reports, final layout and netlist exports,
official check results and replay evidence. Its
postflight check (`results/pin_routing_evidence/physical_postflight_inputs.json`)
re-reads all 36 files named by the resolved physical configuration and confirms
their hashes still match preparation. This covers those resolved inputs, not
every transitive runtime file.

Raw local runs are `build/pin-routing-physical-02`,
`build/pin-routing-precheck-03` and `build/pin-routing-routed-02`; the failed
compile is retained in `build/pin-routing-routed-01`. The combined audit is
`build/pin-routing-qualification-01`.

The original qualification receipts retain their pre-promotion source identities.
The current source and metadata select these exact routing RTL bytes. Use the
[routing release workflow](../../../demo/submission/ROUTING-README.md) for fresh
reviewer execution, RTL/gate checks and exact-package restoration; those steps
do not rerun the physical flow.
