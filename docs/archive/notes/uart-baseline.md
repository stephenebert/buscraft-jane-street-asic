# Programmable output baseline

Historical contract for the output-only revision. The active implementation
uses [programmable-io.md](programmable-io.md), with different pin assignments
and added bidirectional instructions. Keep this document for reproducing its
recorded measurements.

This is the foundation for experiments, not the claimed original contribution.
The first milestone is a UART transmitter implemented by a loaded program in a
small general output sequencer. Input instructions, SPI/I2C firmware and the
final architecture remain future work.

## Execution contract

The core has 64 writable 16-bit words, eight output pins, an eight-bit shift
register, an eight-bit loop counter and a twelve-bit wait counter. Each word
has opcode bits 15:12. Unused bits must be zero. Program words are initially
invalid; reset clears their validity, not their stored bits.

| Opcode | Mnemonic | Operand | Behavior at the execution edge |
| --- | --- | --- | --- |
| 0 | HALT | None | Stop execution; retain output pins; set done. |
| 1 | OUT | Value in bits 7:0 | Replace all eight output bits. |
| 2 | WAIT | Unsigned value in bits 11:0 | Execute this instruction, then spend that many additional clock cycles waiting. |
| 3 | JMP | Word address in bits 5:0 | Select the next instruction. |
| 4 | LOAD | Value in bits 7:0 | Load the shift register. |
| 5 | SHIFT | Output pin in bits 2:0 | Write the shift register's low bit to that pin, then shift right with zero fill. |
| 6 | COUNT | Nonzero value in bits 7:0 | Load the loop counter. |
| 7 | LOOP | Word address in bits 5:0 | Decrement the counter; branch if it was greater than one, otherwise continue. Zero before decrement is a fault. |

Every instruction other than WAIT occupies one clock. WAIT 0 is a one-clock
no-op. For example OUT, WAIT 8, OUT changes the output ten clocks apart.
An invalid word, reserved opcode/operand, zero COUNT, zero-counter LOOP or
sequential fetch past word 63 faults and stops execution. A fault sets output
pins to `0x01`, the UART idle state. HALT at word 63 and branches from word 63
are legal. An instruction at word 63 finishes normally, including its wait;
only the following attempted fetch past memory faults. Fault and done persist
until reset, stop, clear or a permitted start.

Starting begins at word zero with pins `0x01` and cleared working registers;
the first instruction executes on the following clock. Program writes are
rejected while running. There is no instruction prefetch or hidden stall.

## Tiny Tapeout interface and loader

Top module: `tt_um_stephen_ebert_protocol`.

| Pins | Function |
| --- | --- |
| ui_in[7:0] | Loader data byte. |
| uo_out[7:0] | Program-controlled output pins; pin 0 is UART TX in the example. |
| uio_in[0] | Loader request toggle. |
| uio_in[2:1] | Loader command. |
| uio_out[3] | Acknowledge toggle. |
| uio_out[4] | Running. |
| uio_out[5] | Done after HALT. |
| uio_out[6] | Execution fault. |
| uio_out[7] | Loader error. |

When enabled and out of reset, `uio_oe=0xf8`; otherwise it is zero. Status
outputs are zero during reset or disable. Unused output bits are zero. The request
passes through two synchronizer registers. Hold command and data stable for
at least one core-clock period before toggling request, and until acknowledge
matches it. Do not issue a second request before the first is acknowledged.
Command/data use this bundled-data hold contract, not separate synchronizers.
This is a digital interface contract, not a metastability or pad-delay result.

Commands are:

- `00`: set the load address from data bits 5:0; bits 7:6 must be zero. Discard
  any staged low byte. Reject while running.
- `01`: stage a low instruction byte. Reject while running.
- `10`: commit `{data, staged_low}` to the current address and advance it.
  Reject while running, without a staged byte, or after address 63. Committing
  word 63 is legal and marks the loader address exhausted until a new address
  command. A commit consumes the staged byte.
- `11`: control. Data 0 stops and resets execution to idle; data 1 starts from
  word zero if not already running; data 2 clears program validity and resets
  execution. Other values are rejected. Clear is rejected while running.

Every received request is acknowledged, including rejected commands. Rejected
commands set a sticky loader-error flag and do not change the program, staging
state or running execution. Stop and clear reset that flag. Start is rejected
while the flag is set, so a failed load cannot silently start stale code.
Execution faults do not prevent loading a corrected program or restarting it.

Reset or deasserted `ena` resets execution and the loader handshake. `ena=0`
retains program contents and validity, drives `uo_out=0x01`, and disables all
bidirectional output enables. Hold request at zero while resetting/disabling;
begin a fresh handshake after enabling. Reset additionally invalidates the
program. Reset/disabling has priority over any pending command.
Internal reset and disable take effect on a rising clock edge. Hold `rst_n=0`
or `ena=0` across at least one rising edge; shorter pulses only mask the external
pins and status.

## UART firmware

The firmware generator accepts bytes and a bit period B of 3 through 4097
clocks. For each byte it emits:

```text
LOAD byte
COUNT 8
OUT 0                 # start bit
WAIT B-2
data: SHIFT 0         # least significant bit first
WAIT B-3
LOOP data
OUT 1                 # stop bit
WAIT B-2
```

One final HALT completes the program. Each frame has one start bit, eight data
bits and at least one stop bit. Adjacent frames have two additional idle clocks
for LOAD and COUNT. Up to seven bytes fit in the 64-word baseline program.
The generator must reject empty or oversized payloads and unsupported periods.

The initial physical-design target is 20 MHz, a 50 ns clock period. It is a
constraint to test, not an established frequency. At that clock, B=174 gives
approximately 114,943 baud. Exact bit spacing is defined in clock cycles.

## Reproducing the checks

The [test instructions](../../../test/README.md) cover the firmware generator and
independent pin-level simulation. GitHub's `test` workflow runs both; `gds`
runs the pinned CMOS5L physical-design flow, submission precheck and the same
pin-level tests against its gate-level netlist.

To repeat the separate native cell-area measurement, provide Yosys and the
[pinned CMOS5L Liberty file](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/2bbec755dc67ca3db0261c3d6163e15735d66710/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib):

```sh
python3 tools/check_uart_baseline.py --tool-bin /path/to/bin \
  --liberty /path/to/sg13cmos5l_stdcell_typ_1p20V_25C.lib
```

The [recorded result](../../../results/uart_baseline_area.json) includes source and
library hashes, the Yosys version, cell types and area. The runner checks that
all 1,024 writable program bits and 64 validity bits survive mapping. Its
3,818-cell result is a standard-cell synthesis estimate with no SRAM macro;
it does not establish routed timing or include later clock-tree and repair
cells.
