# Can PIO also change HX711 channels and catch stale data?

Yes, for two known words and this reader. I replayed the [same seven frames](../matched-reader/)
twice in the [PIO emulator](../build7/packets/pio/). Each run used all 178
clock pulses, including jitter and the extra delay on frame 6. Pulse 25
selects A for the next read. A 26th pulse selects B instead.

| Run | Words delivered, A = 923456 and B = 61C387 hex | Alarm |
|---|---|---|
| Healthy | A A A B B B A | None |
| First B replaced by A | A A A A B B A | Frame 4 only |

Both runs returned the programmed bit 100 ns after each rise and 1 ps before
each fall. The alarm rose after bit 24 and before pulse 25. On a faster
synthetic clock with 200 ns halves I requested B one frame into the run.
The alarm moved to frame 2. In a separate test I flipped each of the 24
bits on each channel once on the checker's input. All 48 frames raised
alarms. The clean frames before and after stayed quiet.

**Both programs can lose track together.** They poll for pulse 26 only
32 times, 136 ns apart. With a 4 µs low after pulse 25, the next read
returned B. At 5 µs both treated pulse 26 as the first bit of a new A.
DOUT was high at the next ready check. Clocking anyway gave 2468AD
and no alarm. This limit belongs to these programs and this clock.

## What runs where

[One PIO state machine](sensor.pio) sends the word. Its FIFO starts with
A and B and, for the fault, one extra A. On each B request a nonblocking
pull takes the extra word if available and otherwise uses B. A [second
state machine](checker.pio) sees only the clock and DOUT. It counts the
pulses itself and compares a full word against its own two preloads. The
programs occupy 24 and 30 instructions, one in each PIO block. No CPU
service, DMA or FIFO refills are modeled after startup.

[Python](check.py) supplies the recorded clock, passes the sensor's GPIO0
trace to the checker, injects the separate bit faults and scores the pins.
The checker runs in a second pass since its GPIO2 alarm cannot affect
the sensor. Both use GPIO1 for the clock. The model assumes 125 MHz,
three input stages, one output stage and 10 ns back to the reader.
The recorded edges include the incoming delays. Synthetic edges use
10 ns each way. This open-loop test omits Linux, conversion settling,
27-pulse gain selection, concurrent serial traffic and physical timing.
It establishes no speed ranking.

## Reproduce

From this directory with Python 3.11+ and rp2040-pio-emulator 0.88.0,
run the following to compare fresh emulation to the [recorded results](results.json).
The pin hashes cover the sensor output, checker input and alarm transitions
in picoseconds. The last two commands optionally verify the opcodes with
the Pico SDK assembler (tested with pioasm 2.3.1).

~~~sh
python3 -B check.py
pioasm -o hex sensor.pio | diff - sensor.hex
pioasm -o hex checker.pio | diff - checker.hex
~~~
