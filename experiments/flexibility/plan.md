# Flexibility prototype: two independent engines

Decision recorded before implementation and testing, October 9, 2026.
Baseline: `c23ef8aecb6926b8cb5cf50fa44df7f374e9a855`.
The existing production RTL, physical evidence and reviewer release are kept
unchanged. This experiment is not a qualified replacement or a new originality
claim. Independent engines and larger instruction memories are established
techniques; the purpose is to remove concrete limits in our implementation.

## Architecture selected

* Two independent engines, each with 128 writable 16-bit instructions.
* Fixed pin ownership: engine 0 owns uio[3:0]; engine 1 owns uio[7:4].
  Each engine retains the existing four-pin ISA. There is no shared-pin arbiter.
* Both engines execute every clock at the existing 20 MHz target. Each has its
  own loader state, PC, registers, input synchronizers, watchdog and status.
  A pause, fault, STOP or program load on one engine must not stall the other.
* Preserve all previously valid instruction encodings and cycle semantics.
  JMP/LOOP use a seven-bit target; JPIN adds target bit 6 at instruction bit 9.
  Sequential fetch beyond word 127 faults instead of wrapping. Reserved bits
  still fault. No instruction memory write while the addressed engine runs or
  pauses. Reset invalidates both programs.
* Keep the baseline async reset capture/two-edge release and immediate output
  masking. Physical reselection still requires reset, complete reload and START.

## Dedicated host interface

The new pin assignment is intentionally a new host interface, not pin-compatible
with the released chip. Legacy program words can be loaded without rewriting.
ui[0] is the request toggle, ui[2:1] the transport command, ui[3] the engine,
and ui[7:4] a nibble. These fields remain stable for a full clock before REQ
and through matching ACK. uo[0] is the global ACK; uo[4:1] is readback;
uo[5] is selected-engine RUNNING, uo[6] DONE|PAUSED, and uo[7] the OR of its
execution fault and loader error. All eight uio pins belong to protocols.

Each engine has independent transport byte staging. Transport commands:

| Command | Nibble meaning | Effect |
| --- | --- | --- |
| 0 | low four bits | Begin a byte; discard any previous high nibble |
| 1 | high four bits | Require a low nibble; complete byte |
| 2 | original loader command 0..3 | Require a complete byte; consume it once and execute the original loader operation |
| 3 | readback selector 0 or 1 | 0 selects the normal snapshot nibble; 1 selects status bits {loader_error,fault,paused,done} |

Malformed frames are acknowledged, set only the selected engine's loader
error, and must not write memory. STOP clears that error, as in the baseline.
The original loader commands remain address / stage instruction low byte /
commit instruction high byte / control, with the address and paused PC range
extended to 0..127. No transport frame resumes an engine implicitly.

## Gates and ways this proposal can fail

1. Compatibility: execute existing firmware through the public loader and
   compare observable behavior; do not infer it just from unchanged opcodes.
2. Memory: load and execute useful program logic across word 63, exercise
   branch/loop/conditional targets above 63, and reject invalid/overflow fetches.
3. Concurrency: compare one engine's UART pin edges alone versus while its peer
   waits, pauses, is programmed, resumes and faults. Any unintended change fails.
4. Application: demonstrate a useful program over 64 words and a separate
   simultaneous protocol. Padding alone is not a flexibility demonstration.
5. Isolation/reset: malformed loader commands cannot corrupt the peer; reset
   and disable mask all protocol outputs, and reset requires complete reload.
6. Resource feasibility: map complete baseline and candidate tops using the
   same installed Yosys/ABC and CMOS5L library. Require candidate summed cell
   area below 60% of the recorded 902,417.242 square-micrometre core as a
   preliminary routing-budget screen. Retain results even if this fails.
   This is not timing closure, physical fit, power or silicon proof.

Only full Tiny Tapeout placement/routing, timing, precheck, gate replay and
updated application/board adapters can qualify a new submission. No paid
service, public release, or replacement of the accepted chip is part of this
prototype gate.
