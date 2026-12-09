# Controlled ASIC startup and reset

> Historical record. Some paths below refer to files in the original engineering workspace. For the selected design, see the [reviewer guide](../../reviewer-start.md).

> Scope: this is the preserved **`legacy-v1`** reset qualification and wiring
> contract. The two-engine revisions keep the reset-capture/two-edge-release
> structure but change the loader pins and release all eight UIO pins from
> the controller.
> Use [the current datasheet](../../info.md) and the
> [explicit startup helper](../../../demo/asic-startup/README.md) with the
> [current Buscraft profile and routes](../../pin-routing-migration.md) for the
> selected design. The three UIO loader drivers in step 3 below apply only
> to the historical circuit.

This supplement specifies the qualified-reset ASIC interface and its controlled
board-startup sequence. It does not certify a manufactured shuttle, arbitrary
reset phase, analog power-up behavior or a metastability failure rate. The
[pre-hardware plan](prehardware-readiness-plan.md) and
readiness review (`docs/prehardware-readiness-review.md`) preserve the earlier
synchronous-reset baseline and its original limitations.

The subsequent [organizer clarification](organizer-reset-clarification.md)
accepts this documented controller-managed sequence and recommends default-SDK
compatibility when practical. The October 9 FAQ (`docs/organizer-faq-2026-10-09.md`)
also confirms the ETR board family and warns that deselection powers a design
down. Exact delivered hardware and CMOS5L electrical limits still need
verification. The
[reset compatibility experiment](../../../experiments/reset_compat/README.md)
preserves the baseline comparison and the exact qualified-reset design.

## What the circuit requires

The [top-level ASIC](../../../src/project.v) captures asserted `rst_n` asynchronously
in a two-stage release qualifier. Status, pin data and output enables are masked
while raw reset is low, while that qualifier has not released, or while `ena=0`.
A captured reset remains effective if it is released while the clock is stopped:
outputs stay masked until clocks resume. The core and loader reset synchronously
on the first two rising edges after raw reset release. After the second edge,
ACK becomes enabled at zero and the protocol pins remain undriven. Begin normal
loader traffic only after those two edges, keeping REQ=0 throughout startup.
This does not automatically load a program or issue START.

The digital two-edge sequence does not specify arbitrary physical pulse widths
or certify reset release at every analog phase. Library pulse-width and
recovery/removal constraints, board propagation and actual control ownership
still apply. The controlled sequence below parks the clock LOW during release.

Reset clears program validity. While the circuit remains powered, a sampled
`ena=0` stops execution and resets the loader but retains program validity.
This is the RTL enable contract, **not retention across shuttle deselection**:
the organizers say deselection removes power, so all on-chip state must be
treated as lost. After reselection, repeat controlled startup, reload the
complete program and issue START. Do not resume an old execution or reuse an
old loader session. Enable remains separate from the reset
qualifier: an enable pulse missing every clock edge only masks outputs during
the pulse and can reveal retained state when released.
Neither operation is a substitute for
checked loading and an explicit START after startup. Keep REQ at zero during
initialization, because reset establishes ACK and both request pipeline stages
at zero. Keep command and data stable before toggling REQ and through matching
ACK, as specified in the [loader contract](programmable-io.md).

## Source-grounded integration issue

The reviewed Tiny Tapeout board SDK's default first-selection path can stop
the clock, pulse reset for 2 ms, release it, and only then start the clock.
`reset_project()` itself supplies no clock edges. That sequence failed to
initialize the earlier synchronous-reset baseline. The qualified-reset design
captures the pulse and initializes the core/loader when clocks resume, provided
startup ownership and REQ=0 are maintained. This addresses the specific
stopped-clock reset behavior; it does not establish automatic board setup or
correct initialization from arbitrary floating loader inputs.
See the pinned [SDK sequence](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/demoboard.py#L499-L541).

That automatic pulse is recorded per design in the current `DemoBoard`
instance, so subsequent selections need not supply it. Reset release changes
the controller's reset pin to an input, leaving the board's pull-up and physical
button relevant. The helper cannot prevent someone pressing that button during
use; actual control ownership, including avoiding uncontrolled button activity,
is a prerequisite. Do not rely on selection alone to initialize this ASIC.

The current CMOS5L multiplexer source routes reset and clock through
combinational selection masking and supplies selection-derived enable. It does
not establish automatic alignment of reset release or selection to our clock.
The [source record](../../../demo/asic-startup/sources.json) pins the exact CMOS5L
branches and board API files. Other IHP branches using SG13G2, and generic
Sky130 board documentation, cannot certify the future CMOS5L shuttle.

## Controlled sequence

1. Establish compatible voltage, actual board/shuttle identity and exclusive
   ownership of clock, reset, selection and loader signals. Isolate attached
   equipment until controlled initialization is established. Board creation
   and arbitrary power-up/selection transients are outside this contract.
2. Suppress automatic project configuration and software clock-button
   monitoring. Assert reset; stop automatic clocking, retake clock output
   ownership and actively drive the clock LOW. Stop alone relinquishes the
   clock pin in the reviewed SDK.
3. Hold data, command and REQ at zero; let the controller drive only the three
   loader input bits on the bidirectional port. Select the intended design
   with clock LOW and reset asserted, then restore those bidirectional input
   drivers: the SDK selection operation releases them. Explicitly establish
   all eight data-pin output directions and check their zero readback; SDK
   mode alone does not establish their direction. Allow settling.
4. Deliver ten explicit clock cycles while reset stays low. Leave the clock
   LOW, release reset, allow settling, then supply three idle clock cycles.
   The first two release the qualifier and reset internal state; the third is
   an additional idle edge. Keep REQ=0 and check zero status and ACK before host
   traffic. The helper leaves the clock
   actively LOW for the caller's subsequent controlled clock start.
5. Keep selection/enable fixed during use. CLEAR, load and check the transport,
   then issue START explicitly. Keep the running clock present whenever an
   armed watchdog is relied upon. After any deselection, power interruption,
   project change or uncontrolled reset/clock event, repeat initialization and
   reload the complete program before START. The SDK may skip its automatic
   reset pulse when a previously selected project is selected again.

The [explicit-call helper](../../../demo/asic-startup/README.md) implements this
sequence against the pinned SDK API. Importing it accesses no hardware. Its
1 ms half-cycles and settling waits are scheduling choices, not measured pad
delay bounds. Its compatibility and ownership flags are caller declarations;
they do not discover or attest the board. Physical buttons, external clocks
and other controllers must actually be excluded. API failures produce an
error with best-effort reset/clock/drive cleanup, not a safety guarantee.

## Evidence and historical scope

The reset compatibility test uses the actual host loader and observes only
status, ACK, output enables and resolved pull-up pads. It covers running and
paused holds, stopped-clock reset, the two-edge release interval, repeated
pulses, program invalidation/reload, enable retention and interrupted loader
state. Its baseline and synchronous-only qualifier controls must fail the same
named stopped-clock obligation. Replaying the candidate's mapped netlist adds
a structural check; it does not model analog metastability or pad behavior.

The earlier `test/prehardware_reset` replay and helper fake's sampled-reset
control remain historical baseline evidence. Their assumption that internal
reset requires a raw reset-low clock edge does not describe the qualified
ASIC. The helper fake verifies API sequencing; it is not an RTL model.

The EEPROM FPGA profile is separate. Its wrapper already qualifies reset
release after external reset and PLL lock. Digital qualification shows wrapper
ready at edge three, core reset complete at edge five, and the first probe
transition at edge thirteen. The existing host waits remain sufficient under
the tested clock assumptions; wrapper ready is not an external host pin.
See the [reset qualification review](reset-qualification-review.md) for the
evidence and its physical limits. The Tiny Tapeout helper does not replace
the FPGA/Pico startup path.

Before final silicon-interface sign-off, review the actual shuttle's selected
sources, clock/reset ownership, voltage and propagation constraints. If it
cannot support this contract, change the interface or RTL and repeat the
affected verification and physical flow. Neither digital qualification nor
fixed-phase static timing certifies arbitrary asynchronous release, physical
button bounce, a metastability failure rate or measured silicon behavior.
