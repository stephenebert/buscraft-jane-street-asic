# Four-engine instruction test

I predicted each execution edge in Python, then loaded the same raw instruction
words through the public loader of the [50 MHz top](../../src/flex_top_6.v).
The comparison covers 256 generated programs in 64 groups of four. All
66,408 engine states matched over 16,602 clock edges. The test detected all
three deliberately altered versions of the RTL.

## Reproduce

From the repository root, with Python 3.11+ and Icarus Verilog on the path,
run the following commands. The second compares the complete JSON output,
including the stimulus and source hashes, with the [saved run](results.json).

```sh
python3 -B test/build7_reference/run.py > reference-run.json
diff -u test/build7_reference/results.json reference-run.json
```

A successful comparison prints no differences. For a fresh sample, run
`python3 -B test/build7_reference/run.py --seed 12345 --trials 64`.
An unexpected observation, unknown bit, missing trace row or undetected
mutation stops the run with an error. The published run uses seed 712506.

## What is independent?

The [interpreter](model.py) decodes raw 16-bit words without importing the
assembler, firmware, simulator outputs or earlier interpreters. I wrote the
model with access to the RTL. It predicts the next instruction from a program
map, uses a Python list for shared memory, and computes the Modbus CRC by
polynomial division with the check vector `123456789` → `4B37`. The
[generator](run.py) finishes the expected traces before invoking Icarus.

The [bench](trace.sv) runs the four production modules with the IHP behavioral
memories at a 20 ns clock period. It shares the existing public loader tasks.
Each engine waits for a common input, writes its own pair of bytes to a
contested word and reads back through the rotating slots. The generator
varies slot phase, instruction page, branch targets, arithmetic, pin stimulus,
waits, loops and memory addresses. Each engine owns a different pair of
external outputs. Input samples come from the stimulus generator independently
of the output levels.

At each sampled edge the comparator checks the next slot, all eight routed
output values and drive enables, and 16 fields per engine via read-only RTL
taps. These include the PC, logical output latches, byte and word registers,
loop and delay counters, watchdog, status, edge detector and pending load.
The speculative PC after a fault is excluded. Counts include waits and
terminal states held while peers finish, plus four settling clocks.

## Coverage and controls

| Observation | Default run |
|---|---:|
| Primary opcode families and 16-bit W operations exercised | 16/16 and 6/6 |
| Shared reads and writes accepted | 677 and 690 |
| Edges waiting for a shared slot, summed over engines | 2,450 |
| Completed edge-triggered shifts | 700 |
| Taken and untaken pin branches | 223 and 194 |
| Halted and paused at the end | 32 and 32 |
| Invalid encoding or empty loop count | 64 |
| Unwritten fetch and fall-through past word 511 | 32 and 32 |
| Watchdog expiry during a delay or pause | 64 |

In a temporary directory the runner substitutes XOR for 16-bit addition,
changes the CRC polynomial and reverses slot ownership, one change at a
time. The fixed first group detects both arithmetic changes in W and the
scheduling change in the slot signal. Each control must fail in that field.

This is sampled RTL execution with internal observations. The comparison
starts after upload and initialization. Pause is terminal or followed by
watchdog expiry. The [public interface tests](../../experiments/build7/README.md)
cover host edits during pause, readback, reset and invalid route proposals.
Gate timing, memory-cell behavior and physical measurements lie outside
this test.
