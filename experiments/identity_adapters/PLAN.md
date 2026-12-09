# Production diagnostic adapter migration

This change connects the qualified diagnostic interface to the actual board Loader,
continuous-clock controller and Linux host. Production RTL is unchanged.

The board constructor accepts `program_verification="identity-readback-v1"` for
`flex-v3`. Its `replace(words)` identifies the circuit before STOP/CLEAR/write,
checks all 128 valid/data slots after upload, and leaves execution stopped. The
explicit `replace_verified(words)`, `identify()`, `read_instruction(address)` and
`verify_program(words)` methods require that mode. START/ARM requires the selected
image's successful verification; replacement, selection, low-level memory writes,
reset/link renewal and failure invalidate the receipt. A peer upload in this mode
also verifies before START. No unsupported-hardware fallback is permitted.

The compatible default is `program_verification="ack-only"`: frozen hardware and
existing callers retain their declared hardware/clock/route contract and legacy
upload behavior. The diagnostic identity reports interface lineage, not actual
clock frequency, wiring, board identity or electrical timing. Receipt fields state
which mode was selected; the Linux host checks the requested mode before ARM.

Validation will exercise the public board adapter methods against actual new RTL,
with old RTL as a mismatch control, and a public loader-byte corruption control.
The same portable board methods will be checked under cached MicroPython where
practical. Focused unit tests cover configuration and receipt validation. Existing
controller/host regressions cover ownership, reset, continuous clock, failures and
interrupt cleanup. No physical-board or SDK-internals execution is claimed by a
facade or protocol simulation.
