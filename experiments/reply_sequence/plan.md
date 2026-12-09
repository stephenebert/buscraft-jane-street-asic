# Firmware-only autonomous reply sequence: frozen pre-execution plan

Date: 2026-10-30. Worktree: buscraft-bringup-exploration, starting revision
9c9ca33. This experiment owns only experiments/reply_sequence/. It makes no
production RTL changes and installs no dependencies. No hardware FIFO is proposed.

Expected outcome before execution: three arbitrary 32-bit MAX31855 replies should
fit the existing 128-word instruction RAM using the existing byte ISA, RX as a
sequence index, immediate-byte dispatch, and shared guarded bit loops. A healthy,
open-circuit, recovered-temperature sequence will demonstrate usefulness without
controller commands between reads. The baseline constant-reply program is 53 words.

Commit policy: advance only after exactly 32 sampled rising SCLK edges and CS
rises. An incomplete transaction or one with extra rising clocks retries the
current frame. Completion includes the final falling SCLK edge under the initial
64-clock half-period and 64-clock final-hold contract; explicitly test whether a
32nd rising edge followed by early CS can safely count as complete, and retain the
observed result rather than broadening the claim. Cyclic wrap and hold-last are
separate generated policies. Oversized host input is rejected before download;
this is instruction-image capacity validation, not hardware queue overflow.

Tests planned: public loader/pins only; startup CS low; all 32 interruption
positions; selected-clock stalls with automatic deselection recovery and watchdog
expiry; extra clocks; repeated sequence cycles; finite exhaustion; both engine
mappings and multiple core-clock phases; exact concurrent-versus-isolated peer
UART transitions and decoded bytes; mutation controls for advancement and data;
input size rejection. Reuse the existing MAX public-port fixture and UART observer
where possible. The sequence observer must derive transaction boundaries and bits
from pins, independently of the program generator. Store source snapshots,
commands, hashes, trace evidence, successful and failed attempts locally here.

Watchdog policy: expiry faults and releases outputs; it does not automatically
retry. A public host START is required and resets the sequence to frame zero.
Ordinary partial deselection before expiry rearms automatically at the same index.

Pass criteria: three distinct frames fit at most 128 words, observed sequence and
abort behavior match the specified policy, no host activity during autonomous
traffic, and concurrent UART is exactly unchanged. Report residual timing/scope
limits and every retained failure. No electrical/board/Linux/SDF claim.
