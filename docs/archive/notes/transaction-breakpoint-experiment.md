# Transaction breakpoint experiment

September 20, 2026.

## Decision

Keep transaction breakpoints as an optional debugging feature. Do not select
them as the main originality claim or expand the ASIC for them on this evidence.

The modeled operation works: hold an I2C transfer at a chosen byte boundary,
halt its controller through SWD, read a known RAM word, resume, and release the
same transfer. An ordinary 30-word PIO program provides the trigger and hold;
conventional debugger software supplies the inspection sequence. No advantage
in architecture, silicon area, throughput or setup effort has been demonstrated.

That does not prove the exact integrated feature already exists commercially.
Nor does implementation on ordinary PIO disqualify distinctive functionality.
Our judgment is narrower: the remaining integration claim is modest, its
diagnostic value is not yet demonstrated on a real failure, and it is too weak
to make our central submission thesis. The central contribution remains open.

## Complete modeled operation

The [PIO program](../../../experiments/transaction_breakpoint.pio) watches address
`0x44` and holds SCL after the second data byte's eighth falling edge, before
its ACK. It only drives low or releases; it never drives SCL high. The
controller honors stretching and cannot generate its next rising edge until
release. The controlled fixture excludes NACK, STOP, repeated START and
arbitration before the selected boundary.

Before arming, the [SWD program](../../../experiments/transaction_breakpoint_swd.py)
selects SWD, checks the declared DP identity, requests debug power, configures
AP0 memory access, enables debugging and parks the address register at DHCSR.
It models an STM32F103C8-compatible Cortex-M3 register subset, not MCU execution.

After the PIO event, the executable sequence requests halt, confirms S_HALT,
reads an immutable SRAM word, requests resume and confirms S_HALT clear. AP
reads use posted data followed by RDBUFF. WAIT, FAULT, parity errors, invalid
ACK and unsuccessful halt/resume take bounded failure paths. The executor
then clears the PIO event to release SCL, including when cleanup fails.
Failure is reported separately from CPU recovery.

The [SWD record](transaction-breakpoint-swd.md) gives the exact requests,
bit order, turnaround, retries and cleanup. The [PIO record](transaction-breakpoint-pio.md)
gives configuration, resource accounting, timing assumptions and the proposed
CPU cancellation policy. Both PIO sources assemble with the official assembler.
There is no complete compiled probe firmware, RP2040 RTL simulation or board run.

## Recorded results

Run `python3 experiments/transaction_breakpoint.py` from the repository root.
It writes the [result record](../../../results/transaction_breakpoint.json), including
source hashes and the clean debug-transfer trace.

| Check | Result | Meaning |
| --- | ---: | --- |
| Literal PIO source length | 30 instructions | Trigger and hold only |
| Bus cases at 100 and 400 kHz | 180 pass | Address, byte count and phase variations |
| Minimum-low/high stress cases | 50 pass | Every integer-nanosecond phase of the 50 ns core period; the 1.9 us bus period exceeds 400 kHz |
| Other address values | 127 rejected | No hold for mismatched address |
| Falling edge to asserted hold | 300 to 349 ns | Digital model at a 20 MHz core clock |
| Deliberately premature hold | Detected | Checker rejects creating a falling edge while SCL was high |
| Directed SWD scenarios | 14 pass | Expected successes and expected failures both checked |
| SWD transfers independently decoded | 463 | Requests, ACKs, data, parity and wire ownership across the scenarios |
| Clean prearm sequence | 784 SWCLK periods | Outside the bus hold |
| Clean halt/read/resume sequence | 658 SWCLK periods | 658 us at 1 MHz SWCLK, excluding executor overhead |
| Integrated physical hold in the model | 658.15 us | Includes the modeled event-observation and release pipeline |

The bus generator responds to actual resolved SCL, rather than playing a
fixed waveform. A separate pin observer detects START/STOP and decodes every
byte and ACK. All tested held transactions resume with the original payload.
The SWD target accepts decoded requests directly; independent decoding of the
emitted bits checks serialization but does not replace testing a real MCU.

For the integrated 50 kHz write, address byte `88` precedes payload
`A5 3C 81 7E`. The RAM word `0x7E813CA5` is the fixture's immutable transmit
buffer, not diagnostic evidence about a real bug. The hold occurs after
26 data/ACK rising edges. At modeled halt confirmation 235 us after executor
notification, the held transaction still has 26 edges; without the local hold,
it has advanced to 38. Both eventually complete all 45 data/ACK edges with the
same bytes. The unheld model deliberately keeps its autonomous peripheral
running after CPU halt. Native peripheral debug freeze is not modeled.

Halt-write data finishes after 46 SWCLK periods, the modeled core halts at 127,
halt is confirmed at 235, RAM is sampled at 295, and resume is confirmed at
658. These times depend on declared target latency parameters. They are not
measured bounds or a snapshot of processor state at the I2C trigger instant.

The JSON field `irq_observed_ns` is executor observation time, one 50 ns tick
after the interpreter asserts the flag. Hold duration includes that tick and
100 ns for release execution and output propagation. The SWD budget excludes
real CPU, queue and interrupt overhead. No hard physical hold deadline has
been established.

## Comparison with ordinary implementations

| Question | Finding |
| --- | --- |
| Does the local hold do something useful? | In the declared autonomous-peripheral model it preserves the selected wire position during debug latency. It does not freeze all target activity. |
| Does it require a new timing architecture? | The literal ordinary PIO program meets the modeled low-phase deadline without CPU intervention. The rounded analytical budget is 400 ns before analog effects. |
| Is the complete debug path unusually small? | Raspberry Pi's official SWD shifter is 11 words. Together the two shifters use 41 words across two PIO blocks, two state machines, plus ordinary CPU firmware and RAM. No complete firmware footprint or ASIC-area comparison exists. |
| Is it faster than existing tools? | A local hold avoids waiting for debug completion before preserving the bus boundary. No matched product benchmark establishes a unique speed advantage. |
| Is it easier to use? | A single programmable instrument could reduce integration effort. No complete firmware or user study establishes that benefit. |
| Is the exact combination already documented? | The bounded source search did not establish that. Clock-stretch injection, protocol triggers, debugger cross-triggers and native peripheral freeze are documented predecessors. |

The [prior-art and target audit](transaction-breakpoint-prior-art.md) compares
Corelis, TRACE32 and TI debug-freeze behavior, and checks STM32 documentation and
errata. It distinguishes documented capabilities from possible integrations.
The original [search record](focused-novelty-search.md) explains why this
candidate received the experiment.

## Limits and disposition

The PIO program is a controlled single-write experiment. It does not parse ACK
values or transaction termination, and has no implemented arbitrary-traffic
guardian. The model assumes stable digital edges and omits analog rise time,
metastability and physical timing signoff.

A precise CPU halt or debug RAM access can stall while a peripheral transaction
is held. The model tests refusal and timeout policy but cannot establish real
STM32 halt progress. Its autonomous bus peer also completes after release even
when CPU resume fails; that is not evidence of system recovery. Multiword
memory snapshots and other DMA activity require separate treatment.

PIO itself has no hold timeout. The modeled executor remains responsive and
releases on success or failure. CPU alarm/override handling and a watchdog for
executor failure are additional, unimplemented integration work. A real hold
deadline must include all notification and release delays.

Do not spend further ASIC effort on this candidate now. Retain the program,
models and comparisons as reusable research. A later physical demonstration
could justify it as a feature, but would still need a specific diagnostic or
implementation advantage to reopen it as the central contribution.
