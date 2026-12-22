# Four questions, one lie

I gave Buscraft a mystery SPI device. It takes a byte, rearranges the
eight bits and inverts some of them. The wiring stays fixed. I let
myself flip **one bit in one reply**.

| Buscraft sent | It got back | In binary |
|---|---|---|
| `00` | `4E` | `01001110` |
| `AA` | `18` | `00011000` |
| `CC` | `A2` | `10100010` |
| `F0` | `DB` | `11011011` |

**Which byte would you send again?**

Open [index.html](index.html) locally to play. Pick a row, try another
wiring or give me two flips. The browser runs the assembled instructions
in the [software model](../../demo/playground/machine.js). The programs
start loaded. It skips the serial loader and propagation delays.

## What came back the second time

Count the ones. I got four, two, **three**, six. Each question had an
even number of ones. Reordering bits doesn't affect parity and a fixed
set of inversions has the same effect on every reply. Engine 0 sent
`CC` again and got `AA`. I had flipped bit 3.

Then I disconnected the device. In the long RTL run I sent Buscraft
all 256 bytes over SPI, starting with `72`. It answered `DD`. I replaced
just the SPI responder with an I²C program and tried all 256 in reverse
order. The last reply, to `72`, was still `DD`. Every answer matched.

I used the familiar [counting sequence for testing wires](https://pure.tue.nl/ws/portalfiles/portal/92985613/btw02.pdf#page=2).
The answer to `00` tells me which outputs are inverted. XOR that away
and read down a column of the other three answers, low bit first. The
three bits spell out the input number. For output 7 I get 0, 1, 1.
That's input 6.

## What the chip knows

I gave it the byte format, the problem and the error budget. Only the
[device in the testbench](bench.sv) gets the wiring and fault position.
The same [programs](firmware.py) run in every case. The host never tells
the learner which question to repeat or writes the answer into SRAM.

| Engine | Words out of 512 | Job |
|---|---:|---|
| 0 | 409 | Ask the questions, retry if needed, save eight columns and halt. |
| 1 | 143, then 223 | Accept a byte over SPI, then after reload over I²C. |
| 2 and 3 | 276 each | Read the saved columns and compute four answer bits each. |

How do you turn four rows into eight columns without an indexed load?
I shifted one bit out of each row, packed the four bits
into a word, then moved the table itself down one address to make room
for the next word. The eight columns end up in shared words 8 through 15.

The two SPI ports use MOSI, MISO, SCK and active-low CS in that order
on UIO0–3 and UIO4–7. All exchanges are mode 0, most significant bit
first. The client clocks at 1 MHz and leaves an extra 6 µs between bytes
for the workers. After the loader replaces engine 1, the client writes a
byte to I²C address `2A`, issues STOP, then reads one byte at 50 kHz on
UIO5 (SDA) and UIO6 (SCL). This is one specific transaction format.

## Why not always ask the same five questions?

With **four** questions even an adaptive strategy can fail. After three
clean replies the eight wires have at most four distinct input histories
up to inversion. Swap two indistinguishable wires and adjust their
polarities. Both devices give the same first three replies, so the fourth
question is the same. The replies now differ in zero or two bits. One
bad bit can make either device produce the very same transcript.

With **five fixed** questions any two input histories must differ in
at least two positions, even after inverting one of them. Otherwise the
same swap defeats us. Normalize each history to start with zero. Of the
[12,870 ways to pick eight distinct histories](fixed_questions.py) from
the 16 possibilities, none meets that condition. Six fixed questions can.

Asking the fifth question *only after seeing the first four replies*
buys exactly one question in the worst case. With clean replies I stop
at four.

**Where it breaks.** I tried straight-through wiring and flipped bits 0
and 4 in the reply to `F0`. The four replies are exactly what a clean
device with those two wires swapped would give. Buscraft never retried.
It got 128 of the 256 SPI replies wrong on both RTL and functional gates.

## Check the result

Use Python 3.11 or newer from the repository root. The first four checks
need only the standard library.

~~~sh
d=experiments/four-questions
python3 -B "$d/verify.py"
python3 -B "$d/proof.py"
python3 -B "$d/fixed_questions.py"
python3 -B "$d/bundle.py" --check
~~~

* [The pin checker](verify.py) decodes [79 captures](pins.zip) and
  checks the [inventory](record.json), firmware, byte order, drive
  enables and replies. It rejects altered copies of each bus.
* [The instruction proof](proof.py) follows the assembled 409 words of
  engine 0. It leaves seven bits of each reply symbolic and sets the
  eighth to give all four the same parity. Both parities, no fault and
  all 32 fault locations cover every allowed wiring. It checks the
  request sequence, saved columns, ready signal and halt. It assumes
  correct bit sampling and exclusive, atomic access to those SRAM words.
  It doesn't prove the responder, concurrent timing or the RTL.
* [The C++ check](probe_check.cpp) separately tries all 8! × 256 wirings
  in the mathematical decoder, each clean and with each of 32 faults.
  That's 340,623,360 cases. The simulated chip runs below are a sample.

These optional checks use a C++17 compiler and Node. The last command
builds a single file that works offline.

~~~sh
mkdir -p build
c++ -O2 -std=c++17 "$d/probe_check.cpp" -o build/probes
build/probes
python3 -B "$d/test_play.py"
python3 -B "$d/bundle.py" --check --out build/questions.html
~~~

### Repeat a simulation

Use Icarus Verilog 14 and a fresh output folder per run.

~~~sh
python3 -B "$d/run.py" build/one-question-set
python3 -B "$d/run.py" build/my-wires --cable F6543210 --flip 31
python3 -B "$d/run.py" build/rtl-wires --suite sweep --jobs 4
python3 -B "$d/run.py" build/all-wires --suite physical --jobs 4 \
  --physical /path/to/Buscraft-physical.zip
~~~

A cable has one hex digit per output, 7 down to 0. Use each input 0–7
exactly once, adding 8 to invert it. `F6543210` inverts input 7.
Fault 0 flips bit 0 of the first reply. Fault 31 flips bit 7 of the
fourth. A custom cable with no fault argument gives clean replies.

I ran 71 RTL trials. I held the example wiring, requests and clock phase
fixed for a clean run and each fault position, including an exact repeat
of the opening example. I also varied the wiring and phase, tried late
branches on each worker, checked every byte and ran the two-error control.
Five functional gate traces matched RTL byte for byte. The example with
16 SPI and three I²C requests also ran at three routed delay corners.

The last command uses the [physical kit](../../docs/current-release.md#get-the-review-package)
to simulate the same layout. Each direction adds 10 ns of external delay.
I selected maximum delays. The [simulator issue](../timing-runs/) means
I count these three SDF runs as tests with cell delays only.
The [adapter](../build6/bench/views.py) omits five SRAM timing-check
sections. Icarus skips 3,044 more per run. These are simulated exchanges,
with no measurement of a board or silicon.

Each trace row records elapsed picoseconds, stage, fixture levels, resolved
connector levels and output enables. The last three fields are hex. Stages
1–4 mark learning, SPI, the engine 1 reload and I²C. The loader is quiet
during learning and both client tests.
