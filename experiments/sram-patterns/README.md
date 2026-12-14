# Checking all five SRAMs through the loader

All **5,120 word comparisons passed** in the 50 MHz functional RTL simulation.
The [pin-level fixture](patterns_tb.sv) wrote and read all 512 addresses of
each of the five 16-bit memories twice. Every bit at every address held both
a zero and a one across the two passes.

* **Instruction stores, 4,096 reads.** The host filled all four stores before
  reading them in reverse order. It checked the validity flag and four
  diagnostic nibbles per word. The engines stayed stopped during these tests.
* **Shared data, 1,024 reads.** The loader has no direct data port. The host
  installed eight 257-word programs to fill the array in 64-word chunks.
  Only then did another engine read it in reverse order. The reader paused
  twice per word for the host to collect the low and high bytes. Engine 0
  wrote for engine 1 on the first pass and 2 wrote for 3 on the second.

The first pattern multiplies the one-based word number across all five
stores by `9E37` hex, keeping the low 16 bits. This gives every word a
distinct value. The second pass complements all 16 bits. The
[checker](run.py) generates the expectations by repeated addition.

Two deliberate changes tested the checker through the public interface. Flipping bit 15 of instruction
store 3 at address 511 produced `C7FF` in place of `47FF`. A two-word
firmware write swapped `10FF` and `72C8` at shared addresses 255 and 256.
The checker reported exactly those three differences.

## Reproduce

From the repository root, Python 3.9 or newer can check the
[saved readback](readback.txt.gz). Each row gives the phase (0, 1 or 2 for
controls), bank (4 for shared), address and hexadecimal word.

~~~sh
python3 -B experiments/sram-patterns/run.py
~~~

To simulate again, use a new output directory and put `iverilog` and
`vvp` on PATH. This command checks the [frozen input hashes](../build7/blind/freeze.json)
for the RTL, loader tasks and behavioral SRAM models, then compares the
entire fresh readback with the recording.

~~~sh
python3 -B experiments/sram-patterns/run.py --out /tmp/buscraft-sram-run
~~~

These are logical read and write checks. A consistent permutation on both
read and write paths can be invisible. Physical memory yield, retention,
timing margins and silicon operation remain unmeasured.
