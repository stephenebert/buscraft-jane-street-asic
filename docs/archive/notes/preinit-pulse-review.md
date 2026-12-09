# Arm once, before Linux configures the device

**Both designs passed.** Buscraft can be armed before Linux configures the
peripheral, survive the declared background traffic, place the requested
pulse and keep UART running. Tempo can do the same with the repaired native
program. This strengthens our practical evidence, but does **not** demonstrate
an advantage over Tempo. Following the plan, we retain the tie and stop this
comparison.

## The practical question

Can a developer arm the test before loading a driver, leave unrelated bus
traffic running, and still place a pulse at the first read that matters?
That would remove the need to pause Linux between device setup and the test.
The second engine must keep transmitting UART throughout, without further
loader commands. Linux continues making ordinary I2C transfers.

We tested this with the existing Buscraft hardware and firmware, and with
[Tempo's pinned public design](https://github.com/satyaammu93/jane-street-asic-2026/tree/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator).
We wrote the Tempo test programs using its native assembler; this is our port,
not a benchmark supplied or endorsed by Tempo's author. Both designs retain
their original RTL. The [plan](../plans/preinit-pulse-plan.md) fixes the contract and
requires a tie if both implementations pass.

## Two complementary checks

The wire matrix replays eleven configuration writes captured from the complete
Linux experiment, then adds one of seven backgrounds: no extra traffic,
another address, another register, an address NACK, a pointer NACK, an
address-only STOP, or a repeated START to another address. Each history has
a target-present case and a no-target case. The target suffix includes later
reads too; firing at a later read cannot satisfy the first-read requirement.
The address-only case completes its byte and ACK before STOP; it is not an
arbitrary bit-level abort or an empty START/STOP. This follows the byte and
transfer rules in [NXP UM10204, sections 3.1.5 and 3.1.10](https://www.nxp.com/docs/en/user-guide/UM10204.pdf).
It does not represent a completed MCP register command.

Both chips receive identical external inputs at 100 kHz. The pulse must begin
10–12 us after the first qualifying INTFA read-address ACK and last exactly
1800 us. UART repeats `IRQ READY\r\n` with 6.4 us bits. Each busy trace is
compared with its own isolated UART reference over the entire interval,
including output enables, edge times and a possible partial final frame.
There are 28 busy and 28 isolated simulations.

Separately, four fresh Linux boots connect each simulated chip to the same
digital MCP23017 model, historical repaired driver, real kernel interrupt
handling and application. Both engines start before the first configuration
transfer. The guest's later readiness call cannot load or rearm the chip.
Each design runs a pulse case, expecting one notification, and a no-event
case, expecting zero. These boots test normal startup; the seven generated
backgrounds belong to the wire matrix, not seven live Linux executions.

## Wire results

| Check | Buscraft | Tempo |
|---|---:|---:|
| Startup/background histories passed | 14/14 | 14/14 |
| Correct first-target pulses | 7/7 | 7/7 |
| No-target histories without false pulses | 7/7 | 7/7 |
| Busy UART traces matching their own isolated reference | 14/14 | 14/14 |
| Complete UART frames across busy traces | 3,146 | 3,156 |
| Actual first-ACK-to-pulse delay | 10.175 us | 10.290 us |
| Pulse high time | 1800 us | 1800 us |

The wire comparison is a **qualified tie**. The small delay and frame-count
differences satisfy the same contract and are not a general speed ranking.
The observer rejected all 462 deliberately corrupted copies of evidence;
these are observer checks, not additional chip executions.

## Complete Linux results

| Fresh boot | Notifications, expected / observed | Complete UART frames | Post-read completed; IRQ cleared |
|---|---:|---:|---|
| Buscraft, pulse | 1 / 1 | 217 | Yes |
| Buscraft, no event | 0 / 0 | 166 | Yes |
| Tempo, pulse | 1 / 1 | 217 | Yes |
| Tempo, no event | 0 / 0 | 167 | Yes |

All four boots qualified. Public loader transactions verify that both engines
were armed before the first kernel transfer. Each run completed its 1,000
queries, and every concurrent UART trace matched its isolated reference.
The pulse delays were 10.175 us for Buscraft and 10.280 us for Tempo; both high
times were exactly 1800 us. These timings come from the fresh coupled runs,
separately from the replay measurements above.

The auditor also checks the actual boot archives, guest and module identities,
kernel console, bus transfers and modeled peripheral effects. Its separate
controls change copied evidence, including the claimed arm time, loaded
program and kernel identity: all 24 defects were rejected. Four further
checks confirmed that an unfavorable notification expectation remains
a qualified mismatch rather than being discarded as an apparatus error.

## Keeping the comparison fair

Our first Tempo port missed the first target after an address-only STOP.
A shared byte receiver and recovery path repaired that case. The first full
matrix then found a second defect in the 61-word port: SDA could rise during
ACK release while SCL was low, then fall again before STOP. Sequential waits
mistook this for idle followed by START. The program fired at a later read.

We retained that failure and added three native instructions to check that
SDA remains high after SCL rises. The resulting pulse program uses 64 words;
UART remains byte-identical at 53 words. We reran the complete matrix rather
than discard the failing history. These are defects in our firmware ports,
not evidence that Tempo's hardware cannot perform the task.

The tested occupancy is 101 UART / 64 pulse words on Buscraft and 53 / 64 on
Tempo. Buscraft has 128 16-bit words per engine; Tempo has 64 24-bit words.
These particular programs leave more capacity on Buscraft, but we have not
proved minimum program sizes or a benefit from that spare capacity. The
Tempo program fits the declared timing pair; some other pairs exceed its
capacity and are rejected. That alone does not establish an architectural
limit. Buscraft uses its qualified 20 MHz setting; Tempo uses its established
50 MHz simulation setting, without a new physical timing claim.

We also retained three incomplete Linux attempts: an interrupted slow run,
a guest wall-clock timeout, and a fixture that observed Tempo before its
synchronous reset had received a clock edge. The final fixture clocks reset
before observation on both designs. Both use the same rebuilt guest with a
longer infrastructure timeout; its 1,000 queries and 5 ms of query-driven
model time are unchanged. These apparatus failures do not count as chip
failures or passing comparisons.

## What this evidence covers

This is a finite, one-shot test. Our existing trigger watchdog is 52.416 ms;
the tested wire histories fit within it. We have not demonstrated indefinite
armed operation, arbitrary malformed traffic, every phase or bus rate, or
repeated events without rearming.

Linux and the peripheral are simulated. Model time advances during explicit
I/O and declared idle clocks, not while Linux waits on IPC. There are no SDF
delays, analog effects or silicon measurements. This experiment does not
measure developer preference, time saved, a novel general verification method
or submission odds.

The Buscraft release ZIP, RTL, earlier firmware and prior comparison evidence
remain unchanged. New programs, failed attempts, raw observations, frozen
sources and restoration receipts are retained separately. Both final stages
used source `b9d8c74`; the initial plan was committed at `b8442a9`, with the
disclosed corrections frozen before the final reruns. Both final archives
were restored and re-audited successfully. See the
result record (`results/preinit_pulse.json`, not included) and
[retained attempt history](../../../results/preinit_pulse_history.json), and the
[reproduction instructions](../../../experiments/preinit_pulse/README.md).
