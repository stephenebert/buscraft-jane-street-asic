# Programmable device-state experiment: prior art and fair comparison

September 24, 2026. This is an independent source challenge and validation
recommendation for the proposed TMP117/SPI-FIFO comparison. It does not report
an implemented new architecture or an established original contribution.
The existing [lifecycle result](tmp117-lifecycle-review.md) and
[wire contract](tmp117-pin-contract.md) remain the factual starting point.

## What is already established

**Separating serial hardware from a downloaded device program is known.**
The [ADI TMC8100 datasheet, pages 16–20](https://www.analog.com/media/en/technical-documentation/data-sheets/tmc8100-ds.pdf)
describes a programmable serial engine, writable instruction memory, working
registers, data SRAM and hardware serial peripherals. Its
[SSI implementation note, SPI Command Loop](https://www.analog.com/en/resources/app-notes/an-2614.html)
shows a program waiting for a hardware SPI receive buffer, decoding a command,
and running the corresponding operation. These are close precedents for the
broad processor-plus-framing split. They do not demonstrate our selected
TMP117 behavior, chosen collision policy, or a cost result in our process.

**Programmable software and autonomous precisely timed actions also coexist
in established hardware.** NXP's
[AN2933, sections 2.1–2.3 and 5](https://www.nxp.com/docs/en/user-guide/AN2933.pdf)
describes the eTPU processing engine, channel action units, timer matches,
captured events and software-controlled actions. Hardware can act on an event
without waiting for a software service thread. The document also discusses
multiple pending events and the software's captured view at thread entry.
This prevents using a deliberately late interrupt handler as the only ordinary
comparator. The source is an architectural precedent, not an implementation
of our exact register semantics. The inspected
[eTPU SPI application](https://www.nxp.com/docs/en/application-note/AN2847.pdf)
is master-only; it must not be cited as a demonstrated SPI target replacement.

**Descriptions of register side effects and collision policies are known.**
[OpenTitan reggen](https://opentitan.org/book/util/reggen/index.html)
accepts descriptions of read-clear, write-one-clear and related fields and
separates register/bus wiring from peripheral logic. Its
[prim_subreg implementation, `gen_rc`](https://raw.githubusercontent.com/lowRISC/opentitan/master/hw/ip/prim/rtl/prim_subreg.sv)
forwards a simultaneous hardware update into the returned read value; the
[associated arbiter](https://raw.githubusercontent.com/lowRISC/opentitan/master/hw/ip/prim/rtl/prim_subreg_arb.sv)
clears the stored field on that read. This is a particularly close precedent
for the TMP117 experiment's completion-first snapshot followed by consume.
Reggen normally elaborates descriptions into RTL; this does not by itself
establish the proposed runtime-loaded table. It does rule out claiming the
underlying register operation as new.

The [RISC-V Zicsr specification, version 2.0](https://docs.riscv.org/reference/isa/v20260120/unpriv/zicsr.html)
also defines atomic read/modify/write, including read-and-clear, within a
processor instruction interface. It does not prescribe our external-event
collision rule. It is evidence that a fair processor comparator can possess
atomic register operations; there is no reason to require separate vulnerable
read and clear instructions.

These primary sources were inspected on September 24. The OpenTitan links
refer to the moving `master` branch; their claims above describe the inspected
implementation. No missing search result is evidence that a specific compact
representation is original.

## Exact ordinary comparator to freeze

Use a small conventional sequential microengine, not the existing 64-word
pin-level ISA and not a desktop host reacting to bytes. A suitable bounded
starting point is a 16-bit datapath with writable instructions, indexed
register reads/writes, masks, comparisons, conditional branches and event
entrypoints. Determine required capacity from complete programs for both
workloads, then charge that physical capacity. Do not force the old core's
inadequate register set or program size onto this separate comparator.

Both implementations should have the same serial frontends, event inputs,
state widths, FIFO capacity, independent timer and atomic commit adapter.
Ordinary helpers may perform register snapshot/consume, masked updates,
counter/FIFO pointer updates and a prepared action at a timer match or serial
commit. All their storage and selection logic are charged. If the candidate
adds a genuinely different primitive, list it explicitly and let the baseline
implement or use that ordinary operation at its real cost.

The sequential program may prepare a selected action before the commit edge.
An operation prepared early identifies its source and update policy; it must
not prematurely capture a value that the contract snapshots at commit.
For the existing 100 kHz waveform, byte-eight rising edge to ACK rising edge
is 200 core clocks. An ACK driven on the intervening falling edge has a
100-clock decision budget. Capture validation inputs at the contract's
byte-eight edge even if arithmetic using that captured state finishes later.
This preserves the existing rule that a rejected busy retrigger does not
become accepted merely because conversion finishes before its ACK.

The common adapter is not free. Count response latches, pending actions,
timer-action registers, event flags, arbitration and collision forwarding.
Count either the same disabled-only setup transport on both sides or the same
real loader on both sides. Do not compare a descriptor engine's narrow table
with a complete processor chip, or a complete candidate with two duplicated
fixed targets. The measured fixed TMP117 target is a useful lower-cost
reference, not an equivalent programmable baseline.

## Pre-RTL rejection gate

1. **Complete programs first.** One unchanged candidate interpreter and one
   unchanged sequential interpreter must each load a TMP117 program and a
   FIFO program. Device-specific behavior cannot hide in Python callbacks,
   frontend `device_mode` branches, or a model-only extra register. Publish
   executable words/rows and all allocated state.
2. **Freeze two times for each operation:** when information becomes available
   and when its effect is externally committed. Define the clock-edge order
   of validation, timer expiry, snapshot, consume/pop and abort. A timing claim
   is invalid if one model updates at handler retirement and another at the
   public commit edge without accounting for the difference.
3. **Exercise adversarial overlaps.** Retain TMP117 completion/read offsets
   -2 through +2 and completion during the returned word. Add completion at
   configuration validation versus configuration commit, a busy retrigger
   rejected before expiry, shutdown/expiry coincidence, and abort of a
   prepared transaction. For the FIFO, declare and test empty/full behavior,
   push with pop/snapshot, partial-read abort and the chosen dequeue commit.
   A FIFO must not discard an entry before the declared consuming event.
4. **Bound service, not average throughput.** State minimum external phase
   widths, timer-event spacing and simultaneous event combinations. Enumerate
   the bounded event interleavings through the longest handler. Account for
   queue capacity and pending-action lifetime. Missing a deadline, dropping an
   admissible event, reusing a stale action or silently overflowing rejects
   that implementation; faster average execution does not repair it.
5. **Try to reduce the candidate to the ordinary engine.** If a descriptor is
   simply an unrolled sequence of the same conventional atomic operations,
   determine the actual writable-storage and scheduling difference. Reject a
   claimed semantic novelty when both implement the same operation. If the
   baseline meets both contracts with no candidate storage or scheduling
   advantage, stop before mapping. Payload counts are a screening result,
   not a mapped-area result; a surviving tradeoff still needs identical
   synthesis constraints and the complete shared hardware charged once.

One device program may replace another while stopped. Unless the frozen
contract explicitly requires both devices concurrently, neither side should
be charged for running two independent engines simultaneously. Conversely,
no extra implementation may be substituted when changing workloads.

## Residual hypothesis, not a novelty finding

The defensible remaining question is whether one exact runtime representation
of device-state actions provides a useful **measured** storage, area or
scheduling tradeoff over the above processor plus ordinary atomic helpers,
while meeting both complete pin contracts without device-specific RTL.
Descriptors, register effects, timer matches, early preparation and
snapshot-and-consume are established ingredients. Two passing examples are
evidence of exercised reuse; they are not proof of generality or originality.

The strongest reason to reject the route is that these relatively slow serial
contracts may give an ordinary microengine ample time to prepare all actions.
Then the proposed table only changes the encoding of known work and adds
selection logic. If that happens, retain the reproducible benchmark and stop
the proposed hardware expansion. Do not rescue the claim by withholding
ordinary timer/atomic support from the comparator or inventing a faster peer
after seeing the result.
