# Experimental byte operations

This is a separate hardware candidate, not a change to the frozen Buscraft
circuit. It adds one eight-bit accumulator per engine. The loader, top-level
ports, instruction store and pin routing are unchanged.

The purpose is to compute on bytes received at the pins without pausing for
the host. Larger program memory alone cannot supply this missing datapath.
These are conventional byte and CRC operations, not a claim of a new ISA
technique or a complete USB, CAN, SMBus or 1-Wire implementation.

## Instruction contract fixed before execution

| Word | Operation |
| --- | --- |
| `44ii` | Set accumulator to immediate byte ii. |
| `4500` | XOR RX into accumulator. |
| `4600` | Add RX into accumulator modulo 256. |
| `47pp` | Shift accumulator left once; XOR polynomial pp if its previous high bit was set. |
| `48pp` | Shift accumulator right once; XOR reflected polynomial pp if its previous low bit was set. |
| `4900` | Copy accumulator into TX. |
| `4A00` | Copy accumulator into RX for existing snapshot/readback. |

Every operation takes the same single instruction cycle as LOAD. Nonzero low
bytes in `45`, `46`, `49` and `4A` fault. Other unassigned LOAD-family encodings
remain invalid. Previously valid instructions keep their behavior and cycle
counts. Previously invalid instructions assigned here intentionally change
behavior, so compatibility does not mean identical behavior for all words.

Reset, disabled execution, CLEAR, STOP and START clear the accumulator through
the existing execution-reset path. PAUSE preserves it; host TX/PC/count edits
do not write it. The watchdog retains priority over every byte operation,
including when the host resumes. Faults preserve data state while releasing
drive, matching the existing core's treatment of RX and TX.

## Falsifiable acceptance

The candidate must receive payload bytes from external pins, compute an
independently predicted checksum and transmit that computed byte on a pin.
The host may configure length and algorithm but must not supply the payload
or expected checksum in the firmware image. Known vectors and deterministic
random payloads cover addition, CRC-8/SMBUS and CRC-8/MAXIM-DOW. `123456789`
must produce `DD`, `F4` and `A1`, respectively.

The peer engine must continue transmitting valid UART A5 frames, with its
output trace identical to an isolated copy. Directed core checks cover
arithmetic values, polynomial directions, reserved operands, execution reset,
PAUSE and watchdog priority. Deliberate wrong-result RTL must fail the same
application checker. Every attempt uses a new output directory; failures are
retained. Production RTL hashes must remain unchanged.

The useful-gain claim fails if the application needs per-byte host service,
uses precomputed payload replies, interrupts peer UART, cannot meet its chosen
digital schedule, or exceeds the instruction capacity. Physical adoption also
requires acceptable mapped area and new placement, routing and timing checks.
This experiment alone supplies no frequency, package, board or silicon claim.

## Assemble and upload

The production Python assembler accepts these operations only with an explicit
instruction-set selection. Existing hardware profiles still default to
`base-v1` and reject the new words. For example:

```python
from tools.protocol_program import Assembler, acc_load, acc_add_rx, tx_from_acc, halt
from tools.program_upload import upload_program

code = Assembler("flex-v3", instruction_set="byte-ops-v1")
code.emit(acc_load(0), acc_add_rx(), tx_from_acc(), halt())
image = code.finish()
# After the caller has configured the candidate clock, reset and pin ownership:
receipt = upload_program(engine, image, hardware_instruction_set="byte-ops-v1")
```

`upload_program` checks the final words, labels and ISA metadata before calling
the selected engine's transport. Its default rejects candidate images before
any I/O. The receipt identifies the requested image and declared capability;
it is not instruction-memory or hardware-capability readback. Raw
`Engine.replace` and `Loader.replace` remain low-level, untyped interfaces.
Do not select `byte-ops-v1` for the frozen hardware.

The public encoders are `acc_load`, `acc_xor_rx`, `acc_add_rx`, `crc_msb`,
`crc_lsb`, `tx_from_acc` and `rx_from_acc`. The checksum fixture now uses this
assembler; its complete length/algorithm image corpus is unchanged. New runs
capture both public assembler modules and generate firmware in an isolated
Python process using those copies.

The opt-in timeout checker also requires the new ISA explicitly:

```sh
python3 tools/firmware_timeout.py program.hex --profile flex-v3 \
  --instruction-set byte-ops-v1 --max-cycles 262145
```

Candidate reports use schema `firmware-timeout-byte-ops-v1`, so baseline-only
certificate consumers cannot mistake them for frozen-hardware evidence.
Byte operations take one cycle; the analysis still treats received-byte and
pin branches conservatively. Existing timing interpreters reject byte-op
images instead of supplying unimplemented data semantics. These declarations
do not select a clock, and a cycle bound is not a wall-time measurement.

## Run

Use an already installed Icarus Verilog toolchain:

```sh
python3 experiments/hardware_extension/run.py --output build/byte-ops-01 \
  --iverilog /absolute/path/to/iverilog --vvp /absolute/path/to/vvp
```

The receiver uses logical MOSI 0, MISO 1, SCLK 2 and CS 3. It accepts a
configured fixed byte count after CS falls, then returns one MSB-first byte.
The test uses 32 core clocks per SCLK half-period and an extra 64-clock gap
before reading the result. It is a digital mode-0 transaction fixture, not a
general SPI device: CS aborts, variable-length framing and real pin delays are
outside this new application's scope. CRC programs use eight step instructions
per byte; this is not a byte-parallel CRC accelerator.
