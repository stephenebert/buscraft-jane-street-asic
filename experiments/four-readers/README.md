# Could three engines do it?

Give me four HX711 readers. I know what each one should read. I even know
the instant when the first clock edges might arrive. The one thing I
don't know is **which readers will start**.

All four DOUTs are low for ready. I chose words whose first bit is 1.
If just readers A and C start, then 100 ns later A and C must see 1 and
B and D must still see 0. There are 16 ways to choose who starts,
including nobody.

**Three Buscraft engines can answer at most eight of those 16 cases in
time. Four can answer all 16.** This is a result for a particular digital
interface and deadline. Two programs on the [actual RTL](three.sv)
show how close three can get.

| First pulse, fixed phase | Correct masks at 100 ns | Correct masks at 120 ns |
|---|---:|---:|
| Three engines, leave B low | 8/16 | 8/16 |
| Three engines, branch on A then B | 4/16 | 16/16 |
| Four engines, one per reader | 16/16 | 16/16 |

In [mask 5](three.txt), A and C start together. With the two branches,
C's bit arrives at 79 ns. A's bit arrives at 119 ns. Both are correct
if I wait until the clock falls. That's why I check each change at the
reader and time it from the rising edge.

## Try other data

Run from the repository root. Python 3.11 or later can check the five
saved [recordings](captures.zip) with no simulator.

```sh
python3 -B experiments/four-readers/run.py
```

With Icarus Verilog and vvp, pick four 24-bit words in hex. Keep the
first bit high to make a missed start visible. A positive seed varies
the later clock phases and periods separately for each reader. Every
simulation and proof needs a fresh output folder.

```sh
python3 -B experiments/four-readers/run.py --out build/other-readers \
  --words 800000 ffffff abcdef aaaaaa --seed 1103
python3 -B experiments/four-readers/three.py --out build/three
```

## Where the limit comes from

I used the same 100 ns sample point as the [single-reader experiment](../matched-reader/)
and allowed 10 ns each way outside the design. The ideal model has a
50 MHz clock, zero internal propagation delay, ordinary synchronous SRAM
and two-state sampling. Each reader drives its own clock and receives
its own actively driven DOUT on separate wires. The initial history,
programs, data and routes are fixed before the choice. The loader is
quiet, reset stays released and enable stays high. No external logic
helps. Any legal allocation and program on the active engines is fair.

Pick a launch with a core edge 9 ns later. The clock takes 10 ns to
reach the chip and misses that edge. In this phase the
[input pipeline](../../src/flex_core.v#L83) gives us the following.

| Time from launch | Earliest effect |
|---:|---|
| 29 ns | Capture the reader's clock in `input_meta`. |
| 49 ns | Transfer it to `input_sync`. |
| 69 ns | Execute the first instruction that could react. |
| 89 ns | Execute one more instruction. A change reaches the reader at 99 ns. |
| 109 ns | A third instruction could act. Its change arrives at 119 ns. |

Why can't an engine use those two instructions to answer two clocks?
It can test A, then test B. But if it branches on B in the second
instruction it still has to **execute the branch target**. There is
one instruction that can both test a clock and drive a data bit.
[`EDGE_SHIFT`](../../src/flex_core.v#L320) must already have seen the
opposite level while waiting on *that same instruction*. It cannot
start armed at a fresh branch target.

I checked that argument across the decoder, including programs that
use shared memory. [The Yosys runner](prove.py) makes temporary copies
of the production sources and checks these lemmas.

1. From reset, an armed shifter is still executing its own instruction.
   The [invariant](monitor.vh) also checks that a running engine fetched
   its current PC. A repeated read at the same address returns the same
   word. All other instruction values can be arbitrary for this part.
   The loader cannot start and write a program on the same edge.
2. Compare [two copies of one engine](pair.sv) with equal state apart
   from their two input stages. On the first execution edge the shared
   RAM request, write flag, address and payload agree even if **all**
   sampled inputs differ. Hence every engine gets the same grant and
   memory reply in both runs through the second edge.
3. The current instruction picks one input index, bits 7–6 for
   `JUMP_PIN` and 1–0 otherwise. If just this synchronized input agrees,
   the fetch and all state outside the input stages agree after the
   first edge. This also explains why nothing can react before 69 ns.
   If that index agrees in **both** input stages, every output latch and
   enable agrees through the second edge. The other inputs may differ.

The last step is counting. At 69 ns the instruction and its index were
fixed before launch. The two samples at that index correspond to 29
and 49 ns. The clocks hold the same subset high through both samples.
Any data pins observed then are still independent of the choice.
So each engine's entire response can depend on at most one fresh bit.
Even with arbitrary fixed routing, three engines yield at most
2 × 2 × 2 = 8 response vectors. Each vector answers just one mask.
One permitted phase suffices to rule out a guarantee for all phases.

The [three-engine programs](three.py) attain eight by ignoring B, or
all 16 at the earliest possible 119 ns for this phase by using two
branches and an `OUT`. They only attempt the first bit and the latter
is timed for this known launch instant. The bound says nothing about
a shared clock, advance notice of the subset or a different processor.

## Why four suffice

[The firmware](run.py) uses 32 words per engine. The output starts low.
Each of three loads puts the next byte in reverse order in the shifter.
Eight rising edges send it MSB first. Pulse 25 sets busy and the program
parks. This models one channel A, gain 128 readout with a prepared
sample. Conversion, gain changes and the next sample are outside the test.

[The positive proof](sensor.vh) checks startup and an inductive step
on the production core given those 32 valid instructions and a fixed,
arbitrary 24-bit sample. It tracks the bits already sent, output value
and direction, remaining TX bits, PC and arming on each step. The Python
checker separately compares the assembler with the expected encoding
for all 256 values of each byte.

Start with each clock low for at least 200 ns after its engine starts.
Keep each low and high interval at least 200 ns, and highs at most 50 µs.
That gives ten core periods to see each level. Even across a byte
boundary there is just one intervening load. The next low therefore arms
the next shift, and the first high captured at core edge k sends the bit
at k + 2. A held high cannot consume another bit. In the ideal model the
round trip is at most 10 + 20 + 40 + 10 = **80 ns** including phase.
Each engine can do this independently. The timing and counting arguments
here use the machine-checked steps, with [pad ownership and SRAM
slots](../../test/build7_properties/) checked separately.

```sh
python3 -B experiments/four-readers/prove.py --out build/four-proof
```

I used Yosys 0.69+75 with SAT support. The [proof record](proof.json)
identifies the checks and source hashes. The output folder retains each
generated design, script and log. Three controls require counterexamples.
Change the selected clock on an armed shift, let a modified `OUT` copy
two inputs directly to two outputs, or make the shifter send TX bit 1
instead of bit 0. Only temporary copies are changed.

## At the pins

[The testbench](readers.sv) resets before each mask and writes and reads
back all four routes and 128 instructions over the public loader. The
clock and data pairs are UIO 0–1, 2–3, 4–5 and 6–7 for A through D.
The words are `AA55AA`, `923456`, `C3A596` and `DB60E2`. Any reader
sitting out the first launch starts at least 241 ns later. Each reader
then visits 20 phases in 1 ns steps, varies its high time and pauses
partway through its word.

| Latest data change from launch | A (ns) | B (ns) | C (ns) | D (ns) |
|---|---:|---:|---:|---:|
| RTL and functional gates | 79.500 | 79.500 | 79.500 | 79.500 |
| Fast | 81.601 | 83.560 | 82.410 | 81.580 |
| Typical | 82.599 | 85.100 | 83.349 | 83.630 |
| Slow | 84.445 | **88.753** | 85.946 | 85.408 |

Reader B had the largest observed delay at each of the three routed
corners. In the slow trace, mask 8, it launched pulse 8 at 10,438.500 ns and saw DOUT fall at 10,527.253 ns.
I repeated all three timed runs with a [clock-wire check](../timing-runs/).
The slow peak moved from 88.360 to 88.753 ns. In a [separate experiment](../reader-assignment/)
I kept B on the same pins and changed its engine.
The [earlier timing audit](../build7/timing_audit/) followed the path
on A. Its 86.237 ns bound applies to that route alone.

Every model returned 64 words, 1,536 data bits and 64 busy indications.
Only 1,024 data bits required a transition. The checker verifies the
remaining levels too. It checks every recorded transition and rejects
both a change 1 ps late and a stray pulse on a waiting reader. The
RTL and functional gates agree wire for wire.

The [archive](captures.zip) includes each program, the clock schedule
and five traces. A `run` row gives the hex mask, initial L, A, P and D,
then output enables. Subsequent rows give elapsed ps, tag and hex levels
with A in bit 0. L and A are launched and arrived clocks. P and D are
data at the chip and back at the readers. E ends the run. The
[summary](results.json) gives timings and input hashes.

```sh
python3 -B experiments/four-readers/run.py --out build/four-rtl
python3 -B experiments/four-readers/run.py --out build/four-gates \
  --physical /path/to/Buscraft-physical.zip --jobs 3
```

The second command uses the [physical kit](../../docs/current-release.md#get-the-review-package)
and Icarus 14 with interconnect support. It checks the [delay inventory](../../results/build7/census/delay-inputs.json)
after restoring the recorded SDF date on temporary copies. The three
routed simulations use nominal interconnect and maximum propagation
delays. The adapter omits five SRAM timing-check sections and Icarus
skips 3,044 other sections per run. These samples give no worst-case
delay or silicon guarantee. They do not model metastability, board
loading or supply noise.
