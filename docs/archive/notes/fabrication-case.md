# Why fabricate this programmable protocol engine?

> Historical **`legacy-v1`** fabrication argument and same-circuit firmware
> repair evidence. The selected Buscraft design has two independent
> 128-word engines and configurable pin routing, with its own physical
> qualification and routed replay.
> Read [the current judge’s brief](../../judges-brief.md) for that circuit’s case.
> Use the [current build and bring-up guide](../../build-and-bringup.md) for Buscraft
> wiring and startup; the silicon plan linked below belongs to this historical design.
> The 64-word capacity and routed-repair results below
> describe the original single-engine design; they are preserved as such.

**Fabricate a reusable wire-level instrument whose protocol behavior can be
changed, checked and repaired through its public loader.** The evidence already
shows one concrete payoff: a downloaded firmware repair corrects a transaction
lifetime defect on the same routed circuit. First silicon would let us test
that reusable instrument at real pins and against real peripherals.

This is the fabrication case for the implementation tested at
`2a3556117704655c5472d18a4cb1066dbda9884a`. This document is a later narrative
addition; it introduces no new simulation, physical-flow result or silicon
measurement. See the [evidence identity](#evidence-identity) below.

## The practical job

A driver regression can depend on an input arriving during a particular byte
of an I2C read. A useful instrument must recognize that transaction, ignore
distracting traffic, abandon an incomplete read and produce the input at the
chosen boundary. Once armed, our downloaded trigger does this without another
host command. The timing-sensitive recognition and pin action execute locally.

The related breakpoint application answers a different question: what happens
when a register read returns the expected byte but consumes an interrupt?
The host compares two peripheral interpretations; the chip preserves a bus
boundary, then emits the selected response and pin effect. Historical Linux
excerpts and the published repair give that question a concrete debugging use.
The two applications use different programs. Neither runs Linux or a complete
MCP23017 model on the chip.

| Mode | Host responsibility | Chip responsibility |
| --- | --- | --- |
| Autonomous input stimulus | Choose, check, load and arm the program; collect results | Observe the configured transaction and generate the input without another command after arming |
| Held-response experiment | Maintain and compare models, authorize a response and request continuation | Retain the programmed output state during PAUSE; execute the staged response and timed pin effect |

The [recipe checker](recipe-reviewer-integration.md) makes new supported
configurations reviewable: it tests the downloaded image against 120 declared
histories before exporting it. The [MCP23017 example](../reviews/destructive-read-breakpoint-review.md)
shows the consequence for driver behavior. Developer productivity remains
unmeasured.

## The strongest evidence: repair the program, keep the circuit

The original trigger incorrectly carried a pending event beyond a legally
terminated short read. Its repair changes the downloaded program from 61 to
64 words. In the [current routed replay](repair-routed-review.md), both images
are loaded using the public request/ACK interface into the exact same netlist.

| Loaded image | Histories qualifying on RTL | Histories qualifying on routed circuit |
| --- | ---: | ---: |
| Original, known defective control | 96 / 120 | 96 / 120 |
| Repaired image | 120 / 120 | 120 / 120 |

All 240 corresponding RTL/routed trace pairs match byte for byte, including
the failing controls. These 480 executions demonstrate a firmware repair within
existing circuit resources. That is direct pre-silicon evidence for the value
of post-fabrication programmability. The replay uses functional cell models
without SDF; it does not measure electrical timing or prove all future programs.

## Why this limited design is worth a shuttle slot

The proposed deliverable is an inspectable programmable circuit, supported
protocol programs, an explicit loader/startup contract, and regression evidence
that another developer can rerun. It implements UART, mode-0 SPI and bounded
I2C workloads through firmware. A fabricated part could serve as a reusable
stimulus/response endpoint, while providing a concrete platform for studying
which declared digital behavior survives real pad and peripheral conditions.

Our engineering judgment is that this combination makes a worthwhile small
ASIC experiment: its local execution has a demonstrated application, its
writable storage has already accommodated a consequential repair, and its
physical implementation has evidence tied to the actual design inputs.
The [competition brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
asks for a programmable protocol chip and values distinctive functionality;
it does not require custom silicon to be the only possible implementation.

The resource choice has real costs:

| Choice | Benefit in the demonstrated use | Limit that travels with it |
| --- | --- | --- |
| One engine, four protocol pins, 64×16 writable instruction store | Reuse the same circuit for different loaded behaviors | The headline repaired trigger uses **all 64 words**; more elaborate traffic may require a different program or larger design |
| Pin sampling and instruction execution at a 20 MHz target | Local, clock-defined sequencing after arming | Synchronizers and polling add latency; this is not an edge queue or a general 20 MHz protocol-rate claim |
| PAUSE retains outputs and state | Preserve a selected boundary while the host stages a continuation | The peer must tolerate the hold; a host decision can exceed its deadline |
| An armed watchdog counts through execution, waits and PAUSE | A missing host response can end in drive release | Firmware must arm it and the core clock must keep running; the current trigger's total arming window is 52.416 ms. Drive release does not prove bus or target recovery |

### Scope of the fabrication argument

The case rests on the supported programs, their observed behavior and the
same-circuit firmware repair. It does not establish developer productivity,
measured power, physical cost or general hardware superiority. The current
64-word repair has the routed evidence above; its full instruction store is
a limit of this historical single-engine design.

## What fabrication would settle

The implementation requests **6×4 CMOS5L tiles at 20 MHz**. Its inputs match
the passed October physical build: 28 physical checks and nine official
prechecks passed. Recorded timing at three library corners has positive setup
and hold slack under the flow's constraints. The
physical audit (`experiments/repair_routed/physical_inputs/physical-audit.json`, not included)
and [timing limitations](../../presilicon-validation.md) retain the scope: nominal
extracted interconnect, block constraints, no measured pads or silicon. This
narrative revision does not rerun that flow.

These are **proposed first-silicon questions**, not completed experiments or a
request to buy a prototype. The final shuttle interface and electrical limits
must be confirmed before defining a physical fixture and tolerances.
The [silicon validation plan](silicon-validation-plan.md) also identifies a
remaining board-side loader/adapter: the existing startup helper initializes
the interface, but the laptop reviewer command is not a ready-to-run silicon
test runner. The saved programs and wire checks provide inputs for that work.

| Question | Proposed observation | Result that would weaken the case |
| --- | --- | --- |
| Can another user reliably initialize and reprogram it? | Exercise the documented stopped-clock reset, keep REQ=0 through the two release edges, check idle/ACK, and load both archived images through the public interface | Unexplained startup state, loader errors or inability to run the second image without undocumented intervention |
| Does the repaired trigger preserve the saved distinction at physical pins? | Replay the same 120 declared histories at their saved rates/phases; independently decode event counts and transaction boundaries for both images | Any repaired image false trigger, missing required event, or lost original/repair distinction within the declared physical operating envelope |
| Does an interrupted host interaction stop driving as specified? | Use a separate hold program that arms LIMIT before PAUSE; with the clock running, omit RESUME and measure expiry/drive release; separately test reset while the clock is stopped | The chip keeps driving beyond its specified deadline/reset behavior. Record actual line rise and target recovery separately |

Analog traces will require declared voltage/load conditions, acquisition
uncertainty and timing tolerances. Byte-identical simulator CSV files are not a
physical pass criterion. Retain unfavorable measurements and narrow the claimed
operating envelope if the data require it.

## Evidence identity

The accepted reviewer source is `2a3556117704655c5472d18a4cb1066dbda9884a`.
Its completed `protocol-reviewer-v7` report contains nine experiment chapters;
`demos.repair_routed` records the 480 executions, and
`current_physical_binding` matches ten inputs to hosted build
`2e23f1196f7674fc398c9fd864e2e290b8e9252c` with `physical_flow_rerun=false`.
The [reviewer instructions](../../../demo/reviewer/README.md) explain reproduction.

The existing private release remains unchanged:
`protocol-emulator-final-release-2a3556117704.zip`, SHA-256
`7ec836e54b78cee4f2bf7f552949a63a9098d7993da8268e946fcfb5451ac960`.
New prose should accompany that release with its own revision identity, rather
than relabeling old test results. Public release and final submission are still
pending. This case supports consideration for fabrication; it makes no claim
of universal uniqueness or a predicted award.
