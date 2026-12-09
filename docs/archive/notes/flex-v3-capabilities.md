# What Buscraft can program

> Historical two-engine design. For the four-engine 50 MHz submission, use the [instruction set](../../isa.md) and [loader tests](../../../experiments/build7/README.md).

This two-engine revision ran at 40 MHz, with 25 ns per clock. Input
decisions also include two synchronizer stages and firmware scheduling;
25 ns is not a guaranteed response time at a pin. The controller keeps its
20 MHz default, and timed programs must match the explicitly selected clock.
See the [current hardware contract](../../current-hardware.md). The current diagnostic
revision reports circuit identity and can read instruction data/validity while
the selected engine is stopped. It does not measure its clock or identify board
voltage, wiring or the installed SDK.

| Resource or instruction | Current behavior |
| --- | --- |
| Engines and storage | Two independent 128 × 16-bit instruction stores, with separate TX/RX bytes, eight-bit accumulators and counters. No FIFO, DMA or direct inter-engine event channel. |
| Hardware diagnostics | Exact magic/ABI/ISA/features/depth/build-profile constants; coherent stopped-engine instruction data and validity. Reset and CLEAR invalidate words; invalid readback is zero. Running and paused memory reads are rejected. |
| Pin routes | Four logical pins per engine select any of eight UIO pins. Inputs may be shared; writable reservations are exclusive. Routes change atomically while stopped. |
| OUT / DIR / SET | Change output latches and enables. Open-drain programs keep the latch low and switch the enable. |
| LOAD / SHIFT / INBIT | Load a byte, copy or reverse RX into TX, shift TX onto a pin, or sample a synchronized input into RX in either bit order. |
| EDGE_SHIFT | After seeing the opposite input level, the engine waits for the requested synchronized level, drives the prepared low TX bit on one output latch, then shifts TX right. The selected route must allow drive. |
| Data computation | Explicit `byte-ops-v1` firmware can load the accumulator, XOR or add RX, perform polynomial shifts and copy the accumulator to TX/RX. CRC framing and iteration remain firmware, not an autonomous CRC engine. |
| JMP / JPIN / SKIPNE | JMP/JPIN address words 0–127; JPIN tests a synchronized pin level. SKIPNE skips the next instruction when RX differs from a byte. |
| COUNT / LOOP | Count 1–255; decrement and branch while iterations remain. |
| WAIT / WAITPIN | WAIT adds 0–4095 clocks after its execution cycle. WAITPIN polls a synchronized level; it does not queue edges. |
| PAUSE | Retain pins and state. The host may inspect RX and change TX, PC and count before resuming; instruction memory cannot be rewritten while paused. |
| LIMIT | Set a deadline of n × 256 subsequent clocks, n = 0–4095; zero disarms. The maximum is 26.208 ms at 40 MHz, or 52.416 ms at 20 MHz. It runs during waits and PAUSE; expiry releases outputs and faults. The clock must continue. |
| HALT / faults | HALT releases outputs and reports completion. Invalid operands, unwritten fetches and fetches beyond word 127 fault. The PC does not wrap. Output reservations remain until released by the host. |

## Instruction set

Each word has a four-bit opcode and a 12-bit operand. The table describes the
current core; reserved operand bits must be zero. TX, RX and the accumulator
are eight-bit registers, and pin operands select logical pins 0–3 before routing.

| Opcode | Instruction | Operation |
| --- | --- | --- |
| `0x0` | HALT | Stop, clear output enables and the watchdog, and report done. Operand must be zero. |
| `0x1` | OUT | Set all four output latches from operand bits 3:0. |
| `0x2` | WAIT | Wait 0–4095 additional clocks after this instruction. |
| `0x3` | JMP | Jump to word 0–127. |
| `0x4` | LOAD / byte operations | Load an immediate byte into TX (`0x40xx`), copy RX (`0x4100`), copy bit-reversed RX (`0x4300`), or use the accumulator operations below. |
| `0x5` | SHIFT | Write TX bit 0, optionally inverted, to one output latch or enable; shift TX right and insert zero. |
| `0x6` | COUNT | Set the loop counter to 1–255. Zero is invalid. |
| `0x7` | LOOP | Decrement a nonzero counter; jump to word 0–127 if iterations remain. |
| `0x8` | WAITPIN / EDGE_SHIFT | WAITPIN waits for a synchronized level. Build 4 also accepts the 32 EDGE_SHIFT words from `0x8100` to `0x811F`. |
| `0x9` | INBIT | Shift one synchronized input into RX, at the low end by default or the high end in right-shift mode. |
| `0xA` | SKIPNE | Skip the next word when RX differs from an immediate byte. |
| `0xB` | DIR | Set all four logical output enables from operand bits 3:0, subject to route permissions. |
| `0xC` | JPIN | Jump to word 0–127 when a synchronized input equals the selected level. |
| `0xD` | PAUSE | Wait for host resume while retaining state and pin drive. Operand must be zero. |
| `0xE` | LIMIT | Load 0–4095 units of 256 clocks into the watchdog; zero disables it. |
| `0xF` | SET | Set one output latch or output enable to a literal level. |

The byte operations below each execute in one core clock. Select their operand values as follows.

| Word | Byte operation |
| --- | --- |
| `0x44ii` | Load the accumulator with immediate byte `ii`. |
| `0x4500` | XOR RX into the accumulator. |
| `0x4600` | Add RX to the accumulator, modulo 256. |
| `0x47pp` | Shift the accumulator left; XOR polynomial byte `pp` if its previous bit 7 was set. |
| `0x48pp` | Shift the accumulator right; XOR reflected polynomial byte `pp` if its previous bit 0 was set. |
| `0x4900` | Copy the accumulator to TX. |
| `0x4A00` | Copy the accumulator to RX. |

Nonzero low bytes for `0x45`, `0x46`, `0x49` and `0x4A` are invalid. Reset,
disable, CLEAR, STOP and START clear the accumulator; PAUSE retains it.
Execution faults release drive while retaining data state. Construct
`Assembler(profile="flex-v3", instruction_set="byte-ops-v1")` to use these instructions.
The assembler's default remains `base-v1`. Route readback alone does not identify
which instruction set a chip implements. Build 4 reports ISA `3`. Select
`instruction_set="edge-shift-v1"` to assemble `edge_shift(src, level, dst)`
and the byte operations. The verified uploader checks the full build-4 identity
before writing an edge-shift program. The [loader replay](../../../experiments/prepared_bit/README.md)
also checks that build 3 refuses that program before stopping its running engine.

The watchdog runs during WAIT, WAITPIN and PAUSE. Expiry takes priority over
the next instruction, including another LIMIT, and releases outputs. HALT,
STOP and faults release drive but retain pin reservations until the host
releases those reservations.

The current branch encoding differs from the historical single-engine core:
JMP and LOOP use target bits 6:0. JPIN places target bit 6 in instruction bit
9, preserving pin bits 7:6 and level bit 8. The [datasheet](../../info.md),
[core](../../../src/flex_core.v) and [assembler](../../../tools/protocol_program.py) are
the current references; [programmable-io.md](programmable-io.md) describes
the historical 64-word design.

## Identification and verified upload

The shared REQ/ACK transport, engine selection, legacy RX/status/route selectors
and valid instruction timing remain unchanged. These operation-3 command bytes
snapshot the new diagnostic information:

| Command | Meaning |
| --- | --- |
| `0x20` | Magic `0xBCF1` |
| `0x21` | Loader ABI `0x0100` (1.0) |
| `0x22` | ISA `0x0003` (byte operations and edge shift) |
| `0x23` | Features `0x003F` for routing, byte operations, identity, stopped readback, explicit validity and edge shift |
| `0x24` | Program depth `0x0080` words per engine |
| `0x25` | Symbolic diagnostic build profile `0x0004` |
| `0x26` | Instruction snapshot at the existing selected load address, without increment |

Selectors 6–9 read the low-first nibbles of one coherent 16-bit snapshot.
Selector 10 reports presence in bit 1 and word validity in bit 0. Valid words
and constants return flags 3; invalid instruction slots return zero data and
flags 2; absent snapshots return zero data and flags 0. The
[protocol specification](../../../experiments/identity_readback/PROTOCOL.md) defines
snapshot invalidation and malformed-frame handling. Readback uses the existing
fetch mux while stopped; no second instruction store, FIFO or hardware queue
was added.

Identity constants are available while stopped, running or paused. Instruction
readback requires a stopped, clean selected engine; PAUSE remains running.
Reset/CLEAR invalidate words without clearing their underlying storage bits,
and the read path masks invalid data to zero. Readback does not stop, resume or
start either engine. A running peer continues under the shared clock.

Build 3 uses the same loader ABI and reports ISA `2`, features `0x001F` and
build profile `3`. The frozen 20 MHz release predates the diagnostic commands. An absent or unknown identity does not imply a clock frequency or
compatible ISA. Physical qualification is separate from these constants.

Select `program_verification="identity-readback-v1"` when constructing the
board `Loader` or `ContinuousLoader`. `replace(words)` and
`replace_verified(words)` then identify before STOP/CLEAR/write, compare all
128 slots after upload and leave the engine stopped. START/ARM requires a
successful verification of the selected image. The portable typed helper is
`tools.diagnostic_upload.upload_verified_program(...)`; request
`hardware_instruction_set="byte-ops-v1"` for byte-operation programs.

For the earlier routing hardware without diagnostics, explicitly select
`program_verification="ack-only"`. The current routing profile defaults to identity and readback. That path uses declared hardware/ISA and ACK
checks; it cannot confirm instruction contents. Failed identity or readback
never automatically selects ACK-only or starts the program. The Linux MCP host
requires the matching `--program-verification identity-readback-v1` option before
ARM. See the [production adapter guide](../../../demo/asic-bringup/ADAPTER-MIGRATION.md)
and [source-bound integration receipt](../../../experiments/identity_adapters/integration_receipt.json).

## Demonstrated operating points

| Example | Tested rate and scope |
| --- | --- |
| Concurrent UART | **156,250 baud** beside the combined SPI and Linux experiments: 256 clocks per bit at 40 MHz, or 128 clocks at 20 MHz. Other experiments retain their separately declared UART rates. |
| Computed SPI reply with recovery | **312.5 kHz, mode 0**, runtime requests of 1–255 bytes and a sum8, CRC-8/SMBus or CRC-8/MAXIM reply. SCLK half-period, CS setup and CS-high gap each use 1.6 µs. Reply setup/hold is checked at 50 ns and release after deselection at 800 ns. The watchdog needs time remaining to finish release; a selected-clock stall needs a host restart after expiry. [RTL/gate replay](checksum-routed-replay.md). |
| MAX31855 reply firmware | **156.25 kHz, mode 0**, preloaded 32-bit temperature/fault frames. The [40 MHz Linux migration](max31855-clock40.md) records 30 boots and 244 complete reads beside UART, including application repairs and error controls. No conversion model or real-controller timing. |
| Linux I2C examples | **Nominal 100 kHz** with 5 µs bus half-periods. The 40 MHz recovery test keeps a 16 ms watchdog budget across host-approved ACKs; the interrupt test keeps the same external pulse and bus timing. These are not full I2C-conformance tests. [Migration results](byte-operations-and-40mhz-applications.md). |
| Host-directed JTAG controller | The [40 MHz migration](byte-operations-and-40mhz-applications.md) checks 200/250 ns TCK-high intervals and 450 ns steady TCK-low intervals on both engines, starting from all 16 synthetic TAP states. Host pauses reduce whole-session throughput. No target propagation-delay or electrical model. |

These are demonstrated operating points, not maximum-speed guarantees. The
SPI routed replay is functional simulation without SDF delays. None of these
rates has been measured on manufactured silicon.

The repaired 8×4 layout passed 28 physical checks and ten official prechecks.
The least internal setup and hold slacks were +1.444 ns and +0.142 ns at 40 MHz.
In the separate HX711 pin replay, 3,750 sampled edges met the 100 ns reader budget.
The worst modeled phase bound across three corners was 99.395 ns.
[Build-4 timing and pin traces](../../../experiments/prepared_bit/RESULTS.md#does-build-4-meet-the-100-ns-deadline)

The preceding 6×4 build-3 circuit's
[physical qualification](../../../experiments/identity_physical/qualification_receipt.json)
passes at 25 ns across the three configured cell corners with nominal extracted
RC and 10 ns external timing budgets. Minimum setup/hold slack is
**1.467084 ns / 0.129622 ns**; all 28 physical checks and nine official prechecks
passed, alongside the separately bound routed functional tests. The earlier
[40 MHz byte-operation qualification](../../hardware-margin-40mhz.md) retains its own
+1.499005 ns setup margin and netlist identity. The
[earlier clock study](clock-envelope-review.md) applies to the frozen circuit
and retains its own failed 20 ns experiment. Neither study establishes a
maximum operating frequency or silicon performance.

The SPI-master and I2C generators reject a watchdog budget that cannot fit their
bounded no-stall transfer plus 256 clocks for host readback. Their default is
65,536 clocks; choose a larger `watchdog` when slower timings need it.
This check does not bound external waits: a delayed UART start bit, SPI-target
traffic, clock stretching and additional host time at PAUSE consume the same
budget. Choose `watchdog` for the complete transaction and readback deadline;
accepted arguments alone do not guarantee completion. Expiry deliberately faults
and releases outputs. The maximum budget is 26.208 ms at 40 MHz or
52.416 ms at 20 MHz; 65,536 clocks last 1.6384 ms or 3.2768 ms, respectively.

Byte operations improve computation within the same instruction and pin
limits. There is still no FIFO, DMA or autonomous CRC engine.
Arbitrary-payload CAN, low-speed USB and Ethernet implementations
are outside Buscraft's demonstrated scope. Known-pattern playback is
not equivalent to implementing those protocols. Future firmware remains
subject to the instruction, memory, timing and pin limits above.

Most operating points above were established on earlier source-pinned circuits;
those historical traces are not reassigned to the diagnostic RTL. The current
[identity qualification](../../../experiments/identity_physical/qualification_receipt.json)
and [production sequence integration](../../../experiments/reply_sequence/PRODUCTION.md)
record the additional current-source regression, diagnostic, sequence and Linux
checks with their own scope and input hashes.

Sources: [combined SPI contract](../../../experiments/checksum_recovery/README.md),
[40 MHz application migration](byte-operations-and-40mhz-applications.md) and
[controller clock results](../../clock-profile-40mhz-results.md). The
[JTAG experiment](../../../experiments/jtag_flex/README.md) and its migration do not
demonstrate arbitrary chains, SVF, device programming or processor debugging,
and has no target propagation-delay or electrical model.

The repaired trigger occupies **64/128 words**; the recovering SPI target
occupies **34/128**. The other engine remains available for an independent
program, subject to the shared loader and exclusive output reservations.
The JTAG controller separately occupies **34/128 words**, leaving 94 free;
its concurrent UART program uses 20 words on the peer.
The MAX31855 sensor image occupies **53/128 words**, leaving 75 free, beside
a 20-word UART image. Adding this application required no hardware change.
The combined checksum/recovery programs use **94/128 words for sum8** and
**103/128 words for either CRC**, beside an 11-word UART program. Those
programs require the new byte-operation circuit.

The current autonomous MAX31855 reply-sequence API stores up to three supplied
32-bit frames as immediate-data firmware: the standard hold-last image uses
84/128 instruction words and the cyclic image uses 86/128. This is not a hardware
queue. Its [production API](../../../experiments/reply_sequence/PRODUCTION.md) binds the
explicit 20/40 MHz timing contract, exact 32-clock completion rule, abort/retry
policy and host restart after watchdog expiry. The older 53-word sensor image
above remains a distinct recorded program.
