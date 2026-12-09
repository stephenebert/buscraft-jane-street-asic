# Recovery application rejected for the current population model

September 22, 2026. **Shelve hidden recovery failure as the reason to revive
the population engine.** The proposed final application test found internal
disagreement after bus release, but no resulting failure of the next complete
transaction. Its ordinary START and eight-bit write already restore agreement.
This fulfills the [predeclared rejection rule](../plans/population-recovery-experiment-plan.md).
Keep the implementation and prior tradeoff measurements as research; this
result supplies no new originality claim or reason to expand the hardware.

## What was tested

The [runner](../../../experiments/population_recovery_gate.py) preserves the existing
custom echo callback, firmware and host waveform. It starts an `A5` frame,
disturbs the clock, interrupts at one of four receive/ACK/transmit/completion
boundaries, then tries release-only, prepared STOP, or nine clocks followed by
prepared STOP. Each ends with both host wires released for 140 ticks.

There are 36 recovery histories: three requested disturbance widths, four
interrupt points and three recovery actions. Each is followed independently by
a complete ordinary frame carrying `00`, `FF`, `69` or `A5`, giving 144 cases.
Requested width63 crosses the original high-phase boundary and can merge with
the following normal clock-low interval; it is not a clean isolated 63-tick
glitch. The clean width0 and mid-phase width32 controls remain distinct.

The population has thresholds1…64, D=2 input delay, L=2 output delay, XOR=0
and 70-tick phases. Here "qualified idle" means both **resolved pads** remain
high for all 140 quiet ticks. The simulator also verifies that sampled and
accepted pins are high and that both commanded and applied drives are released.
It is a signal-settling criterion in this custom protocol, not an I2C bus-free
certification. A single high sample would be inadequate.

The subsequent frame is checked for every receiver's saved byte, the public
ACK and all eight public reply bits. Differing internal registers alone do not
meet the application criterion. A visibly low SDA is an ordinary failed
recovery, not hidden disagreement behind a healthy-looking bus.

## Result

| Recovery action | Cases | Qualified idle before next frame | Wrong public ACK or reply |
| --- | ---: | ---: | ---: |
| Release only | 48 | 28 | 18 |
| Prepared STOP | 48 | 28 | 20 |
| Nine clocks and prepared STOP | 48 | 48 | 0 |

**All 104 qualified-idle cases produced the correct next ACK, reply and saved
byte in every receiver.** These represent 26 distinct recovery histories tested
with four payloads each. Of them, 16 histories retained different complete
contexts and 12 retained different saved bytes before the next frame. The test
therefore exercised hidden disagreement rather than merely avoiding it.

All 40 cases that failed idle qualification still had SDA low at the recovery
boundary. Thirty-eight subsequently failed the public transaction check. The
two that happened to return the expected ACK/reply do not make that recovery
valid. Nine clocks and STOP resolved those visible stuck-line cases in this
finite study. No qualifying hidden failure/correction pair was found.

One concrete example, `w32-cut10-nine_clocks_stop-next00`, shows the distinction:

| Point in the custom transaction | Observation |
| --- | --- |
| Tick2309, after recovery and quiet qualification | Both pads are high. Receivers1–3 retain `A7`, 4–35 retain `AE`, and 36–64 retain `BC`. All are in phase0 with released drives. |
| Tick3569, after the next frame's eight data bits | Every receiver has saved `00`. |
| Tick3709, ACK sample | The population acknowledges. |
| Reply samples3849…4829 | The resolved reply is `00`, as requested. |

The new write **replaces** the divergent bytes; it does not recover their
pre-disturbance contents. Claiming otherwise would misstate the demonstration.

## Why ordinary transaction restart is sufficient here

The unchanged `step_echo` handles START before its phase-specific branches:
every prior phase becomes receive phase1, with count7 and released outputs.
Eight accepted data rises then shift out every old working bit and replace
both the saved and working byte. Prior count, phase and byte disagreement is
therefore irrelevant before the next ACK, provided START reaches all receivers
and the waveform meets the model's settling requirements.

The study uses the existing conservative phase duration `N+D+L+2`. This also
allows target-generated data transitions following a clock fall to reach each
receiver while its accepted clock is low. A too-fast frame could create a
different timing failure; such a failure would not demonstrate persistent
hidden disagreement after a valid restart.

A separate semantic control covers all phase/count pairs with deliberately
varied old bytes for each of the four payloads. START plus eight data rises
converges to one complete context per payload. This supports the inspected
code argument; it is not a universal formal or physical-timing proof.

## Independent checks and implementation limits

The main study uses the unchanged explicit per-receiver deadline model and
direct echo semantics. Four deterministically selected representative cases
were also checked with the existing interval frontier and the separate
executable instruction interpreter. They agree on every complete context,
sampled pin pair, applied drive and physical pad across 16,730 ticks. The
[adapter](../../../experiments/recovery_frontier_adapter.py) uses shifted external
inputs and latency L+D for sampled feedback, then independently reconstructs
physical pads with latency L. It changes neither protocol nor receiver timing.

Evaluator controls detect both a flipped public reply sample and a corrupted
receiver saved byte in copied records. These are evaluator checks, not injected
hardware faults. All 144 cases remain before timestamp wrap; their reference
peaks require at most five materialized regions and six distinct contexts.
This is a software capacity observation, not a new R5/P7 RTL replay.

There are no new gate, FPGA, silicon, area or power results. The
[earlier 1.40% estimated power saving for 64.96% more area](frontier-contribution-decision.md)
remains unchanged. Agreement with a conventional accurate simulator is required;
it is not evidence of originality or a capability unique to the frontier.

## Primary-source boundary

For actual I2C, NXP distinguishes clearing stuck lines from starting a new
transaction. §3.1.16 describes nine clocks for stuck SDA and reset/power cycling
if necessary. §3.1.10 note4 requires START/repeated START to reset bus logic to
expect an address; it does not promise restoration of application data. Note6
also warns that a shared response from identical targets cannot establish that
each target responded. These are existing protocol concerns, not new findings
of our simulator. [UM10204 rev7, pp.13–14 and19](https://www.nxp.com/docs/en/user-guide/UM10204.pdf)

Linux's documented incomplete-write fault injection already warns that recovery
clocks can cause unintended writes, and advises checking SDA or inserting STOPs.
That is a direct predecessor for the broad observation that bus recovery can
change stored data. [Linux I2C fault injection](https://docs.kernel.org/i2c/gpio-fault-injection.html#incomplete-write-byte)

Our echo model lacks addresses and deliberately lets STOP during a partial
receive arm a saved-byte reply. Its `read_saved()` operation without another
START/address is a custom continuation. Neither its failure nor retained-byte
disagreement could be presented as an addressed I2C regression. This study
tests only the existing complete echo transaction and does not prove arbitrary
I2C recovery safe.

## Decision and reproduction

The final application test did not provide the useful hidden failure and fix
we sought. Shelve this application and leave the population engine as preserved
research rather than the active submission direction. This decision concerns
practical evidence, not proof that the representation is unoriginal. Do not
change the target semantics or launch another parameter sweep merely to keep
this hypothesis alive.

Run `.venv/bin/python experiments/population_recovery_gate.py` from the repository
root. The [machine-readable report](../../../results/population_recovery_gate.json)
contains every case, observations, selected independent comparisons, controls,
source/plan hashes and the decision. Existing RTL, earlier reports and the
unrelated I2C work were preserved.
