# Receiver-population application gate

September 20, 2026. This bounded follow-up screened eight additional failure
families after the [earlier application search](problem-discovery.md). It did
not find a documented controller regression that establishes a compelling use
for the restricted receiver population. Set the frontier aside as the active
main-submission direction. Retain its implementation, tests and measured energy
tradeoff as research; this decision does not refute its possible originality.

## Correcting the comparison

The proposed question, "what does our design reveal that an ordinary accurate
multi-target emulator misses?", was wrong. Both implementations must produce
the same behavior for the same participant models, shared-pad feedback, fault
history and deadlines. Our equivalence checks require that agreement. A trace
difference before a declared capacity or deadline failure is an implementation
error, not evidence for a new testing capability.

A useful application could still justify the specialization by making an
important test cheaper or allowing more exploration within an explicit resource
budget. The fair sequence is to reproduce a documented failure and its fix in
both implementations, minimize the required participant population, then compare
complete costs at matched behavior and deadlines. A byte-level simulator missing
an edge-sensitive fault establishes an abstraction gap, not an advantage over a
competent ordinary pin-level emulator.

N simultaneous receivers also are not N independent parameter trials. Their
outputs interact. Filling in all intermediate thresholds can create behavior
absent from a real sparse population. The current mechanism requires identical
initial state and callback, consecutive thresholds, the same threshold on both
wires, and no autonomous participant timers. Different addresses, independently
timed controllers and analog hot-plug behavior do not automatically fit.

## Cases inspected

| Candidate and primary evidence | Application assessment |
| --- | --- |
| [TI SCPA069, section 2](https://www.ti.com/lit/pdf/scpa069): a 60 ns pulse passes a 50 ns controller filter but not a 70 ns target filter. Their clock counts diverge and the target holds ACK low. | Relevant filter mechanism, but one target suffices. No pinned controller software fix is supplied. A conventional target and pulse injector can reproduce the digital mechanism. |
| [Linux OMAP fix `903c3859f77f`](https://github.com/torvalds/linux/commit/903c3859f77f9b0aace551da03267ef7a211dbc4): after reset, an invalid bus-busy indication can let a controller interfere with another controller's transaction. | A real multi-participant failure with executable code. It requires an autonomous second controller and internal controller-register behavior, outside this target population. An ordinary second controller is sufficient. |
| [TCA4307 customer report](https://e2e.ti.com/support/interface-group/interface/f/interface-forum/1483267/tca4307-i2c-bus-hang-issue-due-to-clock-stretching-when-adding-multiple-slaves): an ESP32-S3 bus with hot-plugged STM32G0 targets hangs. The reporter says local power-rail capacitors resolved the problem. | Genuine multi-target report, but no isolated digital root cause or public controller fix. A threshold-only reproduction would manufacture an unsupported explanation. The resolution is a customer observation, not our measurement. |
| [TCA9546A customer report](https://e2e.ti.com/support/interface-group/interface/f/interface-forum/1513179/tca9546a-i2c-bus-failure-mode): deployed LED systems occasionally lock the bus. | False clocks are discussed as a possible explanation. The report does not establish that cause or supply executable controller code. It cannot validate our model. |
| [Qualcomm GENI recovery patch and review](https://lists.openwall.net/linux-kernel/2026/09/03/2255): a target holding SDA low prevents later transfers; the patch uses controller bus-clear commands. | One target suffices. Hardware opcode behavior needs a separate model. This source is a patch under review, not evidence of a verified merged fix. |
| [SpacemiT K1 upstream fix](https://github.com/torvalds/linux/commit/11f40684ccd8): an SDA glitch-suppression feature delays repeated START. | Controller hardware behavior is central; a receiver population is unnecessary. |
| [OpenCores issue 24](https://opencores.org/projects/i2c/issues/24): users report a lower clock rate than the prescaler formula predicts and attribute extra cycles to clock synchronization. | Useful controller timing evidence, but neither a population interaction nor a validated reproduction by this project. |
| [Linux MLXBF patch](https://lists.openwall.net/linux-kernel/2026/09/03/2545): multi-bit SMBus flag values spill into adjacent gateway-register fields. | Selected for a small exact-C field-construction regression. Different destination addresses can matter, but this is ordinary register/address behavior, outside the identical-context population. The accompanying hypothetical responder example must not be presented as a reported field incident. |

The TI filter example also exposes a physical-resolution limitation. Our mapped
experiment runs at 20 MHz with 50 ns integer ticks. It does not reproduce the
specific 50/60/70 ns durations exactly. Representing those durations on this
integer time grid would require 10 ns ticks or finer. The current frontier's
19.52 ns unrouted minimum-period estimate does not support that exact 10 ns
configuration. This is a limit of this implementation and timing model, not
a general impossibility for the algorithm or a fabricated device timing claim.

## Conventional alternatives

[Linux's GPIO fault injector](https://docs.kernel.org/i2c/gpio-fault-injection.html)
already covers stuck lines, incomplete transfers and arbitration interference.
Its documentation warns that recovery clocks after an incomplete write can
modify a device. That is a useful test class, but not by itself a pinned failing
controller revision or a need for a large receiver population.

[Linux i2c-stub](https://docs.kernel.org/i2c/i2c-stub.html) supports up to ten
addressed register-backed targets. It operates above individual wire edges, so
it is appropriate context for register tests, not the baseline for a filter
timing claim. Our ordinary indexed and interned implementations already supply
the appropriate exact digital comparison for the frontier's supported model.

The new [MLXBF regression](mlxbf-address-regression.md) runs isolated original
and patched register-construction C. Both versions match independent arithmetic
across 10,241 controls. The original produces the wrong address in 256 read-word
cases in the primary sweep; the patch eliminates those mismatches. A two-operation
control also preserves flags across the original write/read sequence. These are
register-construction checks, not full Linux transactions or a BlueField hardware
model. No pin-level replay or frontier RTL reproduction is claimed.

## Decision and limits

No inspected case establishes an application-driven reason to prefer the
frontier. Stop adding features or building another ASIC around it. Preserve the
[12.39–12.65% estimated power saving at N=64](byte-population-comparison.md),
along with its 34.60% area cost and capacity restrictions. The negative
application result does not erase that tradeoff.

This is a bounded engineering decision. It is not proof that no application
exists, that the algorithm is unoriginal, or that a competition entry must
possess behavior impossible on an FPGA. Reopening this direction would require
a concrete workload within its model and a practical reason to value its cost
tradeoff. Requiring a documented field failure was our chosen application test,
not a Jane Street eligibility rule. A new central contribution remains
unselected.
