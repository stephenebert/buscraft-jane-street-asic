# Selected implementation and earlier research decisions

> Historical record. Some paths below refer to files in the original engineering workspace. For the selected design, see the [reviewer guide](../../reviewer-start.md).

## Current decision

September 27, 2026, source-review follow-up. The
[pinned comparison](../../semantic-breakpoint-distinction.md) identifies Mx as a
strong predecessor for generic compare-before-effects, selection and continuation.
Claim the demonstrated time-aware peripheral application, with exact baseline
and failure-control evidence. Do not claim a new general method or exclusive
hardware capability. Advancing device time can invalidate a held response;
the existing EEPROM experiment demonstrates refusal of that stale choice.
This strengthens the explanation and attribution without adding hardware or
rerunning unchanged experiments.

September 27, 2026. Add the bounded [EEPROM driver case](../../eeprom-breakpoint-review.md)
as practical evidence for the first-disagreement breakpoint. Its 18 cases use
authentic old/fixed driver functions and expose a published retry defect that
an instant-ready mock hides. Ordinary fixed-model emulation finds the same
defect; the contribution is locating the affected response and continuing with
the selected behavior. Keep the existing core, prior evidence and negative
originality findings. This closes the requested application experiment in
simulation; full Zephyr and physical hardware remain outside its scope.

September 27, 2026. Retain the existing signature and add the
[first-disagreement peripheral breakpoint](semantic-breakpoint-review.md) as a
separate experimental feature. Two device interpretations share actual observed
requests and the host selects between their first conflicting replies before
the held transaction continues. All 28 frozen cases pass on unchanged RTL.
The possible originality lies in this complete debugging interaction;
[known ingredients and unresolved overlap](../../semantic-breakpoint-prior-art.md)
remain explicit. Its scripted choice and constructed workload do not establish
human interaction, measured hardware or a real-device bug. Stop this bounded
experiment here; no larger architecture is needed for the demonstrated feature.

September 26, 2026. Lead with **firmware fix or chip limit?** The completed
[SPI demonstration](spi-g6-capability-review.md) connects a supplied firmware
repair, a conditional all-program exclusion and explicit unknown results.
The [FT232R UART case](uart-ft232r-review.md) supplies a manufacturer-derived
task with a one-word repair and independent checks. Keep the same core and
make these results straightforward for a reviewer to reproduce.

The contribution is this concrete engineering integration. Program synthesis,
timing analysis and no-program reasoning have prior art; neither manual repair
is a new general method. The [conventional workflow comparison](workflow-comparison-review.md)
matched automatic evidence refresh and portable replay with shared timing
machinery, so those features alone are no longer the originality lead.
Existing negative results remain valid. Do not expand the hardware or restart
an open-ended novelty search merely because selection is uncertain.

## Earlier timing-toolchain direction

September 21, 2026. Focus on timing correctness of our own downloadable protocol
programs. Keep the implemented UART/SPI/I2C core and evaluate a toolchain that
connects executable words, explicit receiver timing requirements, reproducible
counterexamples and independently checked program corrections. The previous
third-party firmware-failure investigation is no longer the active direction.

The first [SPI timing-contract experiment](spi-timing-contract.md) checks all
command bytes across a declared timing domain, then replays selected cases
through the actual host loader and external RTL pins. It compares two programs
against the same setup/hold contract. The tighter workload is outside the
existing SPI generator's documented minimum phase width, so this is a measured
extension of the operating envelope rather than a defect inside that promise.

This milestone uses established timing analysis and instruction scheduling.
It does not establish an original architecture, automatic program repair,
physical correctness or a probability of competition selection. A useful
toolchain should make its assumptions and counterexamples auditable without
requiring a user to trust its compiler or read internal RTL state.

The [reusable toolchain](program-timing-toolchain.md) now addresses two decisions:
whether a faster SPI program remains valid for a peer with a stricter hold
requirement, and whether a UART revision fixes an entire operating range after
repairing one failing input. Inputs contain exact executable words. Analysis
emits portable bundles that can be replayed without executing the analyzer.
The [prior-work comparison](timing-toolchain-prior-art.md) supports a practical
integration contribution, while ruling out broad claims that timing contracts,
instruction models or generated counterexamples are new.

The predeclared UART comparison (`docs/timing-comparison.md`) adds measured evidence
for the integration: all 5,264 cases agree with a direct RTL baseline, while
analysis plus selected replay is 33.392 times faster by the median of three
local runs. This is one passing revision and eight selected byte values. It
supports a practical verification-efficiency claim within that workload; it
does not establish new theory, general superiority or competition selection.

The [current core contract](programmable-io.md) and
validation record (`docs/programmable-io-validation.md`) remain authoritative.
The September 24 physical validation (`docs/physical-closure-review.md`) now passes
all 28 physical checks, 15 functional gate tests and nine unmodified official
Tiny Tapeout prechecks at source `83f1680`. Its official netlist matches the
one used for all 438 timing witnesses. These simulations have no SDF. FPGA or
MCU testing is optional for entry and needed before claiming physical operation.

## Earlier implementation direction

September 21, 2026. Build a programmable peripheral debugger around the complete
UART/SPI/I2C core. The signature objective is to reproduce and explain a real
firmware failure, then replay the same test against a correction. The existing
transaction breakpoint remains a working integration fixture. We are no longer
requiring proof of an unprecedented mechanism before building.

The design adds input sampling, independent pin enables, byte readback and
bounded pauses to the existing writable sequencer. The demonstration holds
an I2C transaction, uses SWD to inspect its controller, then releases the bus.
The shared pin engine must implement both interfaces in downloadable firmware.
Independent wire-level tests and the physical flow must support the claims.

This decision does not reverse the prior-art findings below. Ordinary PIO can
perform the hold, conventional SWD supplies the inspection, and their integration
has not established an architectural advantage. A well-executed, useful entry
can still be distinctive. We cannot estimate its probability of selection.

The [current contract](programmable-io.md) and
validation record (`docs/programmable-io-validation.md`) supersede the older
output-only baseline as the active implementation. Official submission checks
remain required. Physical MCU testing is optional for entry and necessary before
claiming demonstrated operation on real hardware.

The first distinction-focused experiment is the
[silent firmware failure reproducer](firmware-failure-reproducer.md). It tests
whether our existing core can turn a reported Zephyr interrupt-storm failure
into a reproducible and explanatory original/fixed regression. Its
[200-check source experiment](zephyr-i2c-regression.md) passes, but does not
establish a reachable pin-level trigger or a physical freeze. The target and
practical advantage remain unverified. Keep the core and evaluate the
demonstration without another speculative architecture expansion.

## Earlier research decision

September 20, 2026. No replacement central contribution has cleared the
originality and usefulness gates. This is a research status, not a selected
architecture or a prediction of competition results.

The [three-candidate review](../../three-candidate-originality-review.md) completes
a bounded search beyond I2C. CANHack already implements the proposed CAN
duplicate-delivery operation. Programmable JTAG chain fixtures and paired
cross-interface race tests have close precedents but no verified exact full
fixture match in this search. Neither currently has a sufficiently clear
remaining benefit to select. These are separate judgments, not proof that
all three fields lack original opportunities. No new prototype follows.

The [transaction-breakpoint experiment](transaction-breakpoint-experiment.md)
completes the latest bounded research gate. A 30-word ordinary PIO program holds
an I2C transfer while a modeled conventional SWD sequence halts, reads and
resumes its controller. The clean debug sequence takes 658 wire-clock periods;
230 bus cases, 127 address rejects and 14 directed debug scenarios pass their
checks. These are digital models, not a physical MCU demonstration. No
architectural, area or usability advantage is established, and the remaining
integration claim is modest. Keep the function as an optional feature rather
than the central contribution. This does not prove the exact combination is
already commercially available.

The [focused search](focused-novelty-search.md) also rejects a proposed
timing-observation reduction as conventional symbolic projection and finds no
storage advantage for encoded payload/CRC state over direct parity computation.
Continue the originality search before starting another hardware prototype.

The [latest architecture review](architecture-search.md) found no stronger
replacement. Its [concrete retained proposal](receiver-population-proposal.md)
narrows the causal frontier's claim to its threshold-region representation,
cancellation and aggregate-output construction. A hypothetical lazy indexed
comparator substantially imports that mechanism, so it is not independent
evidence against originality. The measured area and callback-cache negatives
remain valid. The [byte-population hardware experiment](byte-population-comparison.md)
now finds a real tradeoff: at 64 receivers the frontier uses 12.39–12.65% less
estimated cell power than context interning, but 34.60% more mapped area. All
designs meet the common 20 MHz response schedule in the unrouted setup model.
The power benefit is restricted evidence, not measured silicon energy. The
[subsequent application gate](receiver-population-application-gate.md) screened
eight failure families without finding a compelling fit. Set the frontier aside
as the active main-submission direction and retain it as research. The main
chip architecture is still undecided.

That application review also corrects an invalid criterion: a faithful ordinary
multi-target emulator must reproduce the same digital failures as the frontier.
The potential benefit is cost or coverage under a resource budget, not behavior
that an equally accurate baseline misses. A new exact-C MLXBF address regression
provides another useful driver test, but does not justify the restricted
receiver-population hardware.

The [automatic-regression experiment](generated-driver-regressions.md) now
generates witnesses for the ADC shared-pin bug and an MCP23x17 destructive
debugfs read using one ordinary product-state BFS. It uses pinned Linux C
decisions, supplied finite device models and explicit host actions. Both
witnesses replay successfully in those models, but random legal-action tests
also find them quickly. MoMuT, Shadow, SymDrive and test-refinement work are
close precedents. Retain the source adapters and regressions; reject the broad
automatic-generation idea as an established novel contribution. Physical
controllability and replay are not demonstrated, and no ASIC change follows.

The earlier [problem-discovery follow-up](problem-discovery.md) checked six
real failures or documented tool limitations. Its
[shared-pin interrupt experiment](shared-pin-irq-experiment.md) executes the
actual Linux handlers before and after an AD7124 fix in 9,324 bounded cases.
An inaccurate separate-ready model hides a premature-completion bug that the
shared pin exposes. Keep this as a concrete regression benchmark. Ordinary
pin serialization can express the required behavior; the experiment does not
justify a new ASIC feature or establish a novel verification technique.

The earlier [constraint-defined population experiment](affine-population-experiment.md)
is a narrow software candidate. It produces exact interactive discovery
responses for correlated, CRC-valid ID sets, but an ordinary generator uses
less storage than the proposed residual engine. RFID blocker tags already
establish implicit populations in live discovery. The exact affine 1-Wire
specialization remains distinguishable in the bounded search; extra testing
value and any custom-hardware benefit remain unproven. Do not expand the ASIC
for this candidate yet.

The [programmable UART baseline](uart-baseline.md) now supplies a concrete
platform for further experiments. It is ordinary infrastructure, not the
selected contribution. Its physical validation (`docs/uart-baseline-validation.md`)
keeps functional, timing and submission-check evidence separate.

The [SPI firmware comparison](spi-response-experiment.md) also rejected an
apparent hardware opportunity. An 11-word program meets every tested response
value and setup requirement at the three selected clock widths. The earlier
near-boundary miss came from explicitly waiting for synchronized SCLK low.
A stricter after-fall response window remains a separate chosen requirement;
that experiment does not establish a need for new hardware. The workload needs
only WAITPIN and INBIT additions to the current output ISA, not JBIT.

The precheck investigation (`docs/precheck-connectivity-investigation.md`) found
reproducible connectivity and hierarchical net-identity problems in the pinned
checking stack. Its candidate repair now passes all nine full-chip prechecks
on the revised UART layout, as well as 14 small regressions. These strengthen
the verification evidence, but do not establish a novel emulator architecture
or a winning submission. Unmodified official acceptance remains outstanding.

## Decisions supported by experiments

The frontier remains an exact restricted algorithm with useful tests. Its best
four-state hardware is only 2.78% smaller than indexed at 64 receivers while
retaining a four-region limit. A two-entry indexed transition cache then matches
or beats its callback count in all 18 behavioral fixtures. Frontier sharing remains
unselected as the main submission thesis. The later byte-state experiment
supports a limited energy advantage at N=64, so the earlier negative results
must not be described as eliminating every possible benefit. See the
[hardware](frontier-hardware.md), [cache](transition-cache-comparison.md) and
[stronger storage baseline](frontier-stronger-baseline.md) records.

The General Call example does demonstrate peer-induced received-byte corruption
and a masked NACK. It does not demonstrate fault-free singletons or execution of
a wrong command. The [event timeline](causal-frontier.md) identifies the exact
sample and driver. It must retain those qualifications in any presentation.

A [bounded follow-up search](complete-general-call-search.md) asked whether
participants that each complete the transaction correctly alone could jointly
turn `06` into `04`. It found no such case in 107,406 eligible pair/triple runs
from 11,540 sampled glitch/configuration descriptions. This is a negative result
within the declared search, not an impossibility proof.

## The simpler population engine is useful, but not established as novel

Its restricted dispatch result is exact: with one context per distinct integer
threshold and the same threshold on both input wires, each wire age identifies
at most one receiver per tick. Two transitions suffice regardless of population
size; ties batch both pin changes. State storage and physical memory decoding
still grow with population size. Autonomous timers and repeated thresholds fall
outside that guarantee.

Multi-target emulation is established. [Corelis CAS-1000](https://www.corelis.com/products/serial-bus-analyzers/i2c-bus-analyzer-exerciser-products/cas-1000-i2ce-bus-analyzer/)
supports concurrent virtual targets and glitch testing.
[SmartDV's synthesizable transactor](https://www.smart-dv.com/simxl/i2c.html)
supports multiple targets and General Call. Those descriptions do not establish
the same independently filtered family, but they rule out claiming multi-target
emulation itself as the invention.

Direct age-based addressing is a useful specialization of shared timing and
indexed dispatch. No direct matching description was found in the bounded
search. That absence does not establish originality. An optimized shared-age
bank may synthesize into substantially the same circuit.

## Further ideas checked

| Candidate | Closest known work or obstacle | Decision |
| --- | --- | --- |
| Prove a thread's pin timing cannot be disturbed by sibling threads or host traffic. | [IODINE](https://www.usenix.org/conference/usenixsecurity19/presentation/von-gleissenthall) already verifies clock-precise hardware timing properties. A whole-engine pin-isolation result could be useful, but applying a product construction alone is not a new method. Intended shared inputs, data and communication must be specified correctly. | Keep as a possible verification obligation, not an originality claim. |
| Run a programmable serial datapath directly from both external clock edges. | [Intersil US6664833B1](https://patents.google.com/patent/US6664833B1/en) describes a closely matching programmable serial-interface architecture. | Reject the broad mechanism as a new invention. |
| Place incoming bits directly into selected registers while accumulating comparisons. | [Programmable bitstream processors](https://homepage.ntu.edu.tw/~lgchen/publication/paper/%5BC%5D%5B2003%5D%5BVLSI-TSA%5D%5BYung-Chi.Chang%5D.pdf) and programmable PSoC datapaths already provide closely related bit operations. | An instruction fusion alone is insufficient. |
| Run a line-coding relation table in either direction, with empty-symbol rows for inserted or discarded framing bits. | Finite-state transducer inversion is established; two compact indexed encoder/decoder tables are a stronger baseline than two large general processors. | No measured storage or latency advantage; do not select it. |
| Briefly release our own open-drain low to detect a hidden peer pull-down. | The probe can change receiver state. [TCA9803](https://www.ti.com/lit/ds/symlink/tca9803.pdf) already uses current sensing for related drive discrimination. | No guaranteed digital observation window established; reject for now. |
| Buffer timestamped inputs and verify execution before committing outputs. | Timestamps cannot restore a physical response deadline already missed. A one-cycle ACK deadline defeats adding a verification cycle unless there is slack or speculation. | No distinct trace-preserving transformation or measured benefit established. |

## What would change this decision

A new candidate must name the exact operation, the closest practical alternative,
and the smallest experiment that could reject it. A useful new specialization
can have predecessors, but it needs a demonstrable residual contribution.
Increasing state width, counting only expensive operations, ignoring input/output
latency, or choosing a weak baseline cannot substitute for that evidence.
