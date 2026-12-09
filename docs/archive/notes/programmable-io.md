# Programmable I/O contract

> This is an earlier design record. For the 50 MHz four-engine submission, see the [reviewer guide](../../reviewer-start.md).

This is the preserved **`legacy-v1`** implementation contract. Its instruction
meanings are also the basis of `flex-v2`, but its 64-word memory, pin assignments
and byte loader describe the original single-engine circuit. For the final design, use the [current instruction reference](../../isa.md). The
[two-engine guide](../../flex-migration.md) records the intervening branch encoding.
Earlier output-only measurements remain historical. The clock target is 20 MHz.

## Pins and host interface

Four protocol pins P0..P3 map to `uio[4]`..`uio[7]`. Each has an output latch,
an independent output enable and two input synchronizer stages. An instruction
uses the old second stage at its execution edge. With power and the core clock
present, synchronizers continue sampling while stopped, paused or disabled;
START does not reset their history. Reset initializes both stages high. Actual
pad levels must be fed back through uio_in.

`ui[7:0]` remains the loader byte, `uio[0]` the request toggle, `uio[2:1]`
the command and `uio[3]` the acknowledge toggle. The prior bundled-data contract
is unchanged: data/command stable one core clock before request and until ACK.
Every received request, including a rejected one, is acknowledged.

`uo[3:0]` is a dedicated host readback nibble. `uo[4]` is running, `uo[5]`
is event (`done | paused`), `uo[6]` execution fault and `uo[7]` loader error.
Running/event `1,1` means paused; `0,1` means completed. Host reads never drive
protocol pins. After reset qualification and while enabled, ACK is always
enabled; protocol enables come from the core. Raw reset or disable immediately
masks every bidirectional enable and all uo/uio output values to zero.

At the ASIC boundary, asserted raw reset is captured asynchronously by a
two-stage release qualifier. A reset pulse while the clock is stopped remains
effective after raw release: outputs stay masked without clocks. Core and
loader reset synchronously on the first two resumed rising edges. After the
second edge, ACK is enabled at zero and protocol pins remain undriven. Hold
REQ=0 through startup, then use the ordinary data/command setup and ACK rules.
Reset invalidates program validity and discards staged bytes and pending
requests; execution requires checked loading and an explicit START. See the
[controlled startup contract](asic-reset-interface.md) for board ownership,
clock and reset sequencing.

While power is maintained, enable is independent of the reset qualifier. A
sampled `ena=0` stops execution and resets the loader while retaining program
validity. A disable pulse missing every clock edge only masks outputs
temporarily; it can expose retained state when released.

This retention describes powered RTL behavior. On the demo board, deselecting
the design removes power and loses its state. After every reselection or power
interruption, follow the [controlled startup sequence](asic-reset-interface.md),
reload the complete program and explicitly START it. Do not resume the previous
controller session.

Neither the digital release sequence nor static timing under a specified reset
phase establishes arbitrary-phase analog or metastability behavior.

Loader commands 00=set address, 01=stage low byte, 10=commit high byte retain
their previous rules. Memory is 64 writable 16-bit words with separate validity.
Program commits, address changes and CLEAR reject while running, including PAUSE.
Staging a byte is allowed while stopped or paused, but not during active execution.
Sticky loader errors prevent START and RESUME; STOP or CLEAR clears the error.

Control command 11 takes these byte values:

| Value | Operation |
| --- | --- |
| 0 | STOP: reset execution, release all protocol outputs while retaining output latches, clear loader error and readback snapshot. |
| 1 | START from word zero while stopped and without loader error; reset working registers and release outputs. |
| 2 | CLEAR while stopped: invalidate memory and reset loader/execution/readback state. |
| 3 | Snapshot RX and present its low nibble; reject unless stopped or paused. |
| 4 | Present the same snapshot's high nibble; reject without a valid snapshot or while actively executing. |
| 5 | RESUME only while paused and without loader error; continue at the retained next PC. Clear snapshot/readback. |
| 6 | While paused without loader error, consume a staged byte into TX. |
| 7 | While paused without loader error, consume a staged address into PC; reject addresses above 63. |
| 8 | While paused without loader error, consume a staged nonzero byte into the loop counter. |

Other values reject. On a simultaneous RX update, snapshots use its previous
value; normally the host pauses first, so RX is stable. A snapshot lasts until
STOP, CLEAR, START, RESUME, reset or disable, or the next snapshot command.
Rejected requests leave address, staging, program, snapshot and execution intact.
Controls 6 through 8 reject without a staged byte. They do not resume execution
or reset the watchdog. This permits host-orchestrated SWD through preloaded
bit-transfer routines while preserving a held I2C line. It does not permit
changing instruction memory during a hold.

## Instructions

Opcode is bits 15:12. Unlisted operand bits must be zero. Outputs and enables
are four bits; TX, RX and loop count are eight bits. Sequential PC is seven bits
to detect overflow beyond address 63. WAIT has a twelve-bit additional-cycle
count. TX and RX are separate so simultaneous SPI transmit and receive work.

| Opcode | Instruction | Operand and execution |
| --- | --- | --- |
| 0 | HALT | Operand zero. Stop, set done, clear all output enables, retain output latches and working registers. |
| 1 | OUT | Bits 3:0 replace the four output latches. Enables unchanged. |
| 2 | WAIT | Bits 11:0 additional waiting clocks after this one. |
| 3 | JMP | Bits 5:0 next address. |
| 4 | LOAD | Bits 7:0 load TX. `4100` copies RX to TX; `4300` copies bit-reversed RX. These two forms require low eight bits zero. |
| 5 | SHIFT | Pin bits 1:0; bit 2 selects enable instead of output latch; bit 3 inverts the emitted bit. Emit TX bit zero XOR invert, then shift TX right with zero fill. |
| 6 | COUNT | Nonzero bits 7:0 load loop count. |
| 7 | LOOP | Bits 5:0 target; decrement nonzero count, branch if old count exceeded one. |
| 8 | WAITPIN | Pin bits 1:0, level bit 2. Stall until synchronized input matches, then advance. |
| 9 | INBIT | Pin bits 1:0; bit 2 selects shift right (new bit at RX bit 7), otherwise shift left (new bit at RX bit 0). |
| A | SKIPNE | Bits 7:0 compare with RX. If unequal, skip the next word; otherwise continue to it. |
| B | DIR | Bits 3:0 replace all output enables. |
| C | JPIN | Target bits 5:0, pin bits 7:6, required level bit 8. Branch if synchronized input matches. |
| D | PAUSE | Operand zero. Advance PC and freeze execution with running and paused set; retain outputs, enables and registers. |
| E | LIMIT | Bits 11:0 arm a watchdog for operand times 256 subsequent core clocks; zero disarms it. |
| F | SET | Pin bits 1:0, value bit 2, bit 3 selects enable instead of output latch. Other pins unchanged. |

Every retiring instruction takes one clock. WAIT counts additional clocks.
PAUSE retires before freezing; RESUME consumes its acceptance edge and the next
instruction executes on the following edge. WAITPIN tests a level, not an edge
queue. A program uses paired low/high waits when it needs edge recognition.
All eight received bits replace RX's prior contents. MSB-first protocols use
left-shift input; LSB-first UART/SWD use right-shift input.

Reset, CLEAR and START set output latches to `1`, enables to `0`, PC and
TX/RX/count/wait/watchdog to zero, and clear execution status. Disable resets
the same internal state. STOP does the same except that output latches retain
their values. HALT also releases outputs without changing latches. Retaining
data on STOP and faults avoids changing a driven-low I2C latch to high while
its physical output enable falls. PAUSE preserves an intentional hold.
Fault releases outputs, retains latches, stops, clears paused/done and
disarms the watchdog. Reserved operands, invalid fetch, zero COUNT/LOOP and
sequential fetch past word 63 fault. An instruction at word 63 may complete;
its next fetch faults, including after a PAUSE/RESUME or skip. Branches and
HALT at word 63 remain legal. `0001` is an explicit firmware trap via the
reserved-operand fault path.

The watchdog decrements on every running clock, including WAIT, WAITPIN and
PAUSE. At count one, it faults before any instruction or RESUME can execute.
STOP/reset/disable take priority. LIMIT loads after its own execution edge;
an armed value N expires exactly N*256 clocks later unless replaced/disarmed.
HALT disarms it. This bounds a hold only when firmware arms it before asserting
the hold, and only while the core clock runs. Reset/disable provide immediate
external release even without a clock. Analog release and target recovery are
separate from ceasing our drive.

## Protocol programming rules

For open-drain I2C, output latches stay zero and only enables change. An inverted
SHIFT into the SDA enable emits TX zero as drive-low and TX one as release.
After releasing SCL, wait for its sampled level before advancing the transaction.
Host-prepared MSB-first transmit bytes are bit-reversed before LOAD. COPY of
reversed RX can support a dependent SPI reply. SET and per-pin enable operations
preserve unrelated lines, including an I2C hold during SWD.

UART, SPI, I2C and SWD framing belongs in downloadable firmware and host tools.
The instruction set does not contain fixed protocol controllers. Rates,
supported transaction forms and recovery guarantees must be demonstrated by
the corresponding programs and pin-level tests. No speed or physical-fit claim
for this revision follows from the earlier output-only design.
