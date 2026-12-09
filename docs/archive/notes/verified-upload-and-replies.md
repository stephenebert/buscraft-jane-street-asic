# Autonomous replies and verified uploads

Buscraft supports autonomous reply sequences and checked program uploads.
The [current release guide](../../current-release.md) brings this technical report,
source and evidence together in the `buscraft-review-2026-11-04` handoff.
The illustrated write-up covers both features and the complete routed reply matrix;
the refresh receipt (`results/overleaf_review_20261104.json`, not included) binds
the compiled PDF and editable source export.

Qualification used an isolated candidate based on `9c9ca33`; the integration
preserves its exact three RTL files. The earlier 40 MHz package
and frozen 20 MHz engineering baseline
`39baefd6d366a2acd9d109141b951e8599530738` remain unchanged.

The checksum peripheral already recovers from partial SPI transactions while
UART runs. Its existing [routed replay](checksum-routed-replay.md) remains
separate evidence. The sections below describe the completed sequence firmware
and diagnostic circuit, with each experiment's source and limits.

## Changing replies without a hardware queue

Firmware can preload three MAX31855 replies and serve them without any loader
commands between reads. The example produces a healthy temperature, an
open-circuit fault, and a recovered negative temperature. It takes 84 instruction
words to hold the last frame indefinitely, or 86 to repeat the sequence. Three
arbitrary 32-bit replies fit in 92/94 words. The constant-frame program takes 53.

A sequence index advances only after exactly 32 sampled rising clock edges and
CS deselection. Partial reads retry the same frame. Extra-clock selections also
retry, under an explicit strict-length policy. A transaction that exhausts its
watchdog releases the output and requires host START; START returns to frame zero.

That meets this three-frame use case without adding data memory or FIFO logic.
It is a preloaded sequence, not a general producer/consumer queue. The generator
rejects more than three frames before download. That validation is not a test of
hardware queue overflow, and the maximum possible sequence length is not claimed.

Both 20 MHz and 40 MHz full RTL matrices passed against unchanged `9c9ca33`:
89 simulations each, 1,080 observed transactions, all 0..31-bit abort positions,
hold-last exhaustion, cyclic wrap, extra clocks, temporary stalls, 24 explicit
watchdog restarts and 42 exact peer-UART comparisons. Five incorrect firmware
controls were rejected. The 40 MHz program doubles the watchdog count to retain
the same timeout; it keeps the 3.2 microsecond SPI half-period/setup/hold contract.

See the [program, policies, measurements and commands](../../../experiments/reply_sequence/README.md).

A separate Linux run connected the real driver and our buffered application to
the candidate RTL. It displayed healthy, open-circuit fault and recovered
-10.25 degree readings from one preloaded image, with no reloads between reads.
The comparison used identical guest, application, kernel and module bytes, and
needed two reloads to change its constant reply. It avoided reloading the first
frame, which was already loaded. A program deliberately prevented from advancing
produced three healthy readings and failed the same independent check.

This is a buffered-stream-only experiment. Its guest omits five preliminary
test-script reads after normal driver probe and discovery. It retains driver
initialization, application setup and cleanup. Chip time pauses during IPC waits,
and cached kernel dependencies were reused. It measures required reloads, not
wall-clock speed or developer preference. See the [Linux evidence and limits](../../../experiments/reply_sequence/linux/README.md).

The later [full acquisition test](../../../experiments/reply_sequence_acquisition/README.md)
keeps those five diagnostic reads and adds 0, 1 or 7 more. After the application's
buffer-enable barrier, the guest explicitly asks the controller to arm the
sequence. The controller acknowledges only after public STOP/START commands to
the sensor engine. All three runs then display the same healthy, fault and
recovery readings, with no reloads or commands between acquisition reads. The
peer UART retains its exact frame cadence through arming.

This boundary matters: omitting the restart leaves the sequence at its final
frame, so the application sees three recovery readings. A separate firmware
control that never advances produces three healthy readings. Both are rejected.
The initial aggregate audit also rejected an extra, expected failure of the
omitted-arm control. Its failed result is preserved alongside the corrected
independent review of the same five completed boots. This is an explicit
cooperative handshake in a Linux/RTL fixture, not automatic discovery of an
application boundary or physical-board validation.

The [firmware decision checks](../../../experiments/reply_sequence_formal/README.md)
add 21 bounded checks on the actual core with the fixed 84-word image. All pass,
with 62 satisfying witnesses and three deliberately incorrect images rejected.
They cover index-write locations, all 14 CS-abort checkpoints, the final-bit
decisions and START. A separate core-port simulation exercises partial, complete
and overlong reads, hold-last behavior and watchdog restart.

The decision lemmas assume consistent internal checkpoints and specified event
schedules. They do not prove that every external SPI history reaches the correct
checkpoint. The core-port simulation bypasses the serial loader; the Linux
fixture above exercises it separately. These checks add no SDF timing or
physical measurements.

The [independent review](../../../results/acquisition_firmware_review_20261030.json)
checks the raw outcomes, witness traces, controls and the limits of both additions.

## Identify the circuit and verify the stored program

The second addition changes RTL. Read-only commands report a magic value, loader
ABI, instruction-set identity, feature bits, program depth and candidate profile.
Stopped-engine readback reports a 16-bit instruction and its validity. Empty slots
cannot masquerade as valid zero instructions. PAUSE is still running and rejects
instruction readback.

The implementation reuses the existing instruction fetch mux while stopped. It
does not add a second 128-word read port. The optional host identifies the circuit,
uploads the program, checks all 128 slots including the invalid tail, then leaves
execution stopped. It rejects older circuits and incompatible profile declarations
before program writes. No result triggers START automatically.

The source-bound RTL checks passed all 128 addresses in both engines, malformed
commands, reset/CLEAR, snapshot expiration, running/paused refusal and deliberately
corrupted uploads. A peer UART matched for 24,895 cycles. Legacy core comparisons
matched 8,618,937 cycles; this is bounded comparison, not formal equivalence.

The actual Python host passed 15 cases through RTL ports plus an older-circuit
refusal. Its 21 policy and existing upload tests passed. The same portable host
also passed 31 cases in a 128 KiB Unix MicroPython VM against a bounded protocol
double. That VM test does not establish SDK or real-board RAM headroom.

All 11 existing public-port regression cases passed on the candidate at 25 ns,
using unchanged tests: the six default cases and five boundary cases. The same
tests passed on the final routed netlist. Their 112,488 settled public-port
changes matched RTL. The routed identity test also passed all 14 cases and
rejected an intentionally corrupted upload while UART continued.

The original changing-reply gate replay covered eight cyclic and eight hold-last
frames. Its [representative gate evidence](../../../experiments/identity_regression/README.md)
remains unchanged. The later
[full routed matrix](../../../experiments/reply_sequence_routed/RESULTS.md) covers all
89 defined cases on the qualified final netlist: 84 positive/isolation cases
and five deliberately incorrect firmware controls rejected as intended. Both
engines were tested at a modeled 40 MHz with 1, 13 and 24 ns input phases.
Coverage includes every 0..31-bit abort position, the optional final falling
edge, 33 and 40 clocks, temporary stalls, wrap, hold-last exhaustion, arbitrary
reply bytes, watchdog expiry and explicit START recovery.

All 113 complete public traces, including 24 additional restart captures, match
retained, source-matched RTL byte for byte. All 42 peer-UART pairs match. Primary
positive runs cover 1,080 transactions, 27,456 sampled bits and 3,228 decoded
UART frames per arm. The [receipt](../../../results/reply_sequence_routed_20261030.json)
binds source `98374409c511082a9e077c2ec8c9e54bf7eab1be`, the final netlist and
the independently audited observations.

The initial invocation passed 88 cases before its 3,600-second budget interrupted
the final `advance_extra` control. That failed result and its partial trace remain
recorded. Only that unfinished control was completed manually in 646.19 seconds,
using the same compiled circuit, firmware, stimulus and assertions. Its expected
failures matched the RTL control exactly. There were 90 simulator attempts for
89 completed cases. The comparison reuses retained RTL; no fresh RTL run, SDF
annotation, physical flow or board measurement was added.

The inherited ownership properties also pass on the candidate by induction, with
all six witnesses and both paired defect controls. The core abstraction leaves
the new readback outputs unconstrained. This proof covers sampled routing and
ownership invariants, not instruction data correctness or physical timing.

- [Protocol and public-port RTL checks](../../../experiments/identity_readback/README.md)
- [Opt-in host and reproduction command](../../../experiments/identity_host/README.md)
- [MicroPython scope and evidence](../../../experiments/identity_micropython/README.md)
- [Ownership proof and its abstraction](../../../experiments/identity_formal/README.md)

## Physical cost and integration

The fresh full physical-design flow and independent 28-check audit passed at
40 MHz with the same constraints as the qualified baseline. Worst setup slack
was 1.467 ns and worst hold slack was 0.130 ns across the three cell corners.
Final standard-cell area was 594,610, about 0.39% above the accepted baseline's
592,304. These routed values supersede the preliminary synthesis-only area
increase of 0.856831%.

The separate official layout precheck passed all nine cases, without failures,
errors or skips. The final audit rehashed the physical evidence, test inputs,
layout exports and compared traces, and confirmed that every check used the
same candidate and final netlist. This completes the requested local physical
and routed-functional qualification. The [qualification receipt](../../../experiments/identity_physical/qualification_receipt.json),
status and reproduction commands are in the
[physical experiment](../../../experiments/identity_physical/README.md) and
result record (`experiments/identity_physical/RESULTS.md`, not included).

The board Loader, continuous-clock controller and Linux host expose explicit
`program_verification="identity-readback-v1"` mode. It checks the circuit identity
and the complete stored image before START or ARM. An identity mismatch or
corrupted upload cannot silently fall back to unchecked operation. The explicit
`ack-only` mode keeps older hardware usable. One transport owner must serialize
all commands for both engines. See the [adapter guide](../../../demo/asic-bringup/README.md).
The [integrated release checks](identity-integration-results.md) separately bind
the clean software and Linux runs to `acd6a95735a3b5a115737cf8c1afa8eb803df1cc`,
and the 12-case RTL/gate runs to `87581683`. Later document exports do not change
those tested sources. Both repositories remain private.

All observations are digital tests or CAD results. Gate tests are functional
without SDF. There are no manufactured-chip, board or package
measurements for this circuit. The release guide separates the original
qualification, adapter integration and clean-package checks.
