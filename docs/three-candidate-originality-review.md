# Three candidates beyond I2C

September 20, 2026. Bounded source review; no new model, RTL or physical test.

## Decision

Select none of these candidates for another prototype now. The CAN function has
an exact documented predecessor. The JTAG and cross-interface proposals have
close component precedents and possible integration value, but no sufficiently
clear remaining benefit has been identified. This is a selection judgment,
not a proof that every version of these ideas is unoriginal.

| Candidate | Potential contribution | Result |
| --- | --- | --- |
| Programmable JTAG chain fixture | Change an emulated target chain without rebuilding its hardware | Most specific remaining application, but convenience and implementation advantage are unestablished |
| Paired cross-interface race experiments | Produce repeatable physical tests that change one external event ordering | Useful workflow; no distinct method or demonstrated reduction in testing effort |
| CAN duplicate-delivery regression | Show an application accepting one transmitted command twice | Exact disturbance already available in CANHack |

An ordinary PIO implementation does not disqualify useful new functionality.
An implementation advantage is one possible contribution, not a requirement for
every submission. A recorded field bug is also not required. We are withholding
selection because we have not identified a compelling difference, rather than
because these candidates use familiar components.

## 1. Programmable JTAG chain fixture

**Operation and demonstration.** Download four virtual TAP descriptions:
IDCODE, instruction length, instruction-to-data-register mapping and reset
behavior. A router register changes the active chain at an Update-DR boundary.
Use an ordinary adapter and configured OpenOCD to examine the chain, remove a
TAP through the router, and verify subsequent scans. Deliberately mismatching
the declared topology should produce an understandable failed scan. This would
test debugger behavior without assembling several physical target devices.
It would not assume that OpenOCD can infer every instruction length.

**Closest work.** [Nakao et al.](https://inspirehep.net/files/a1acae346c02ba9de04aa0032ec306cf)
implement synthetic FPGA TAPs and instruction-dependent ring-buffer delays to
absorb link latency. They report JTAG operation at 6 MHz over a 20 m cable with
two emulated devices. [XJTAG](https://blog.xjtag.com/2015/03/introducing-dynamic-chains/)
supports multiple chain configurations and scan bridges within one test run.
[OpenOCD](https://openocd.org/doc/html/TAP-Declaration.html) supports
router-controlled TAP enable/disable and documents limits on automatic discovery.
The latter two operate on dynamic chains; they do not establish that those tools
emulate the proposed fixture. The paper does not establish its complete runtime
descriptor interface either. No exact fixture match was verified in this search.

**Remaining claim and comparison.** Changing fixtures by downloading data could
be convenient. The conventional comparator is one shared TAP controller with
writable descriptors and scan storage, not four replicated processors. That
comparator may substantially be the proposal itself, so it cannot independently
disprove originality. We nevertheless have no distinct representation, measured
benefit or demonstrated user need beyond a programmable TAP emulator. Retained
register values and Capture/Shift/Update behavior must all count toward storage.

**Cheapest rejection experiment, if reopened.** Implement only IDCODE, BYPASS
and one router register in the conventional comparator. Run the same OpenOCD
sequence, including reset, pause and topology changes. Compare setup effort,
storage and a declared TCK rate. Stop if no useful difference remains. Do not
begin that implementation on the present evidence.

## 2. Paired cross-interface race experiments

**Operation and demonstration.** After a visible SPI boundary, supply a legal
SPI response, a UART frame and an IRQ. Run a pair of trials that place UART
completion just before versus after IRQ assertion. Preserve payloads and each
interface's logical sequence; record actual pin timing and target responses.
An intentionally vulnerable shared-buffer example could validate the fixture,
followed by a corrected version. This is a proposed demonstration, not a found
bug. Changing external event order does not control internal ISR ordering or
hold every hidden target state constant.

**Closest work.** [CHESS](https://www.microsoft.com/en-us/research/publication/chess-a-systematic-testing-tool-for-concurrent-software/)
already explores and reproduces software interleavings.
[ARTIQ RTIO](https://m-labs.hk/artiq/manual/rtio.html) provides timestamped
outputs, captured input timestamps, conditional reactions and waiting for the
hardware timeline to reach an event. Its documentation distinguishes submission
from execution and describes dropped-event/error conditions. Waiting alone is
not independent pad measurement. [PASAN](https://www.usenix.org/system/files/sec21fall-kim.pdf)
addresses peripheral concurrency and transaction corruption using static
analysis. None of these sources alone implements the exact proposed fixture;
together they establish close precedents for its testing and timing mechanisms.

A [Glasgow user report](https://github.com/GlasgowEmbedded/glasgow/issues/1154)
describes unexpected ordering when combining SPI, GPIO and clock operations.
Its cause is unresolved in the inspected record. It suggests a usability
question, not proof that Glasgow lacks the necessary capability.

**Remaining claim and comparison.** A compact physical counterexample and less
manual scripting could be valuable. Synchronized PIO machines with handshakes,
preloaded delays and capture instrumentation, or an ordinary FPGA fixture, are
the appropriate practical comparators. No new event representation, reduction
method or convincing authoring-effort advantage has emerged.

**Cheapest rejection experiment, if reopened.** Express one paired test and a
41-point relative-phase sweep using both interfaces. Compare valid timing,
measured traces, repeatability and setup effort. First use a labeled seeded
fault. Stop treating this as the central contribution if the only difference
is a wrapper around equivalent scripts. No such experiment was run this round.

## 3. CAN duplicate-delivery regression

**Operation and demonstration.** On a controlled bench, recognize a selected
CAN message and disturb its completion boundary so the receiver accepts it
before the transmitter retries. Show an application counter advancing twice
for one original command, then once with duplicate suppression. The protocol
program would be downloaded after fabrication.

**Closest work.** The [CANHack SDK](https://guide.intrepidcs.com/docs/obd-kill/canhack-micropython-sdk/)
documents `double_receive_attack`, including selected-ID matching and exactly
this sender/receiver completion distinction. The
[Canis Labs repository](https://github.com/kentindell/canhack) supplies generic C
and RP2040 support. The [Canis white paper, section 2.6](https://canislabs.com/downloads/2020-02-14-White-Paper-CAN-Security.pdf)
explains duplicate delivery and sequence-number detection. This is a direct
functional predecessor, not merely generic fault injection.

**Remaining claim and comparison.** Running the regression on a shared
multi-protocol engine might improve portability or cost, but neither has been
established. CANHack is an available conventional baseline. At our working
20 MHz core target, 500 kbit/s leaves 40 core periods per bit; that arithmetic
does not establish a valid schedule, synchronization budget, transceiver timing
or tile fit. A physical CAN demonstration needs an external transceiver.

**Cheapest rejection experiment.** Compare the proposed outcome with the
documented CANHack operation before coding. This source check already rejects
the broad functional novelty claim. Reproducing it in another model would not
resolve the missing contribution, so no implementation follows.

## Competition context and stopping rule

The [brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
values distinctive functionality and design or verification methods while
requiring a reprogrammable, general-purpose emulator. These applications would
still need ordinary UART, SPI and I2C support. They are not standalone fixed
protocol-block proposals.

Two public entries illustrate themes that are already visible:
[BitLoom](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/README.md)
describes deadlines, capture, debug access and independent protocol models;
[GP_PAE](https://github.com/sjrai007/gp_pae/blob/621f4326131681d3d76320b83e9d14375961ce3a/README.md)
describes programmable lanes and independent model checks. These are dated
repository descriptions, not an exhaustive competition survey or independent
validation of their implementations. They do not predict judging outcomes.

The agreed gate was to choose at most one candidate whose remaining benefit
survives source comparison, then prototype it. None clears that gate. Preserve
this review and leave the ASIC unchanged. Reopening a candidate requires a
specific additional capability, credible implementation advantage or measured
workflow benefit. The central originality goal remains unresolved.
