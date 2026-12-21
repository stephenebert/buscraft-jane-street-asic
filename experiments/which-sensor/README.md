# Which thermometer is it?

On the 71st rising edge of SCL, the controller sampled a bit that depended
on which thermometer I was pretending to be. The first clue arrived
87.12 µs later. By then I had sent the whole answer.

I took the [27 Linux driver recordings](../../evidence/README.md#one-missing-ack)
from the stock kernel runs with error code 121. I removed the two
testbench signals that marked measurements and write boundaries.
Could one program answer using just SDA and SCL?

## Two identical questions

At address `48` hex, LM77 and LM92 both read register `01`, got zero
and asked for register `00`.

| Event in the recording | LM77 | LM92 |
|---|---|---|
| First temperature word | `0100` (16 °C) | `0C00` (24 °C) |
| SCL rise 71 at 205.040 µs | Pull SDA low | Release SDA |
| First difference in the controller signals at 292.160 µs | Asking for `03` | Asking for `00` |

I counted all SCL rises, including setup for repeated START and STOP.
Rise 71 samples the fifth bit of the high byte. All prior sampled answers
and controller signals agree. A deterministic target starting in the same
state can't give both answers, even with a perfect clock.

Maybe I'd just picked different temperatures. Later, each driver reported
**32 °C**. I substituted those words, `0200` and `1000`, for the first
temperature in each recording. The answers now differed one clock earlier,
at **202.400 µs**. For this control I compiled a separate 470-word program
and replayed just the first two exchanges of each history.

## One extra bit

I [checked all 351 pairs](corpus.py). Only LM77 and LM92 conflicted.
**I can match at most 26 of the 27 driver recordings without a hint.**
One 446-word program on engine 0 matched 26 with UIO2 low. With UIO2 high it
matched LM77. Swapping the settings on the two prefixes produced the
first wrong bit exactly at rise 71. Either setting worked on RTL for
the other 25. LM83 and MAX1668 had identical questions and answers,
so the 27 recordings give 26 distinct wire histories.

The [compiler](firmware.py) uses all 27 histories. Each has just one
stream of changing replies, including the planned faults. Auxiliary
reads can return zeros without advancing it. The engine tracks the first
two command bytes, the current command and a position counter in four
SRAM words. The address, those bytes and UIO2 select the stream. UIO0
is open-drain SDA and UIO1 is SCL. The controller ends a read on the wire.

## Replay and a live branch

I uploaded and read back the same program after each reset. The [bench](bench.sv)
replayed the controller's actions on the two wires. On both 50 MHz RTL
and functional gates the target matched the archived drive decisions at
**55,850 SCL rises in 1,446 exchanges**, including ACKs and 1,683 reply
bytes. The two new simulations also agreed between samples. The old
recordings can differ in when SDA changes during SCL low.

Then I wrote a [400 kHz controller](live.svh) that picks its next register
from the word it sees on SDA. After `0100` it asks for `05`, skipping the
stock driver's `03` and `04`. After `0C00` it asks for `00` again. Both
branches probe unlisted address `37`, get no ACK and read `00` at `48`
again. Both models passed.

The bound applies to these sampled histories. The exact software lookup
returns an empty set for an unseen prefix. Firmware can answer an unfamiliar
register with zeros or a programmed reply. I didn't implement 27 complete
devices, boot new Linux guests or simulate propagation delays here.

## Check it

From the repository root with Python 3.11 or newer, run

~~~sh
python3 -B experiments/which-sensor/run.py
python3 -B experiments/which-sensor/test_sensor.py
~~~

The checker rebuilds both programs from [the original archive](../../evidence/linux-evidence.zip)
and verifies [the captures](captures.xz) and [results](results.json). Each
model ran the 27 histories and six controls. RTL also ran the 25 alternate
settings. The XZ file contains JSON indexed by model and trial, with the
hint, program hex file SHA-256 and trace. Each row gives time in ns, the
controller's SCL and SDA bits as one integer, and the chip's SDA enable.

For fresh simulations use Icarus Verilog 14 and a new output directory.
Omit the [physical kit](../../docs/current-release.md#get-the-review-package)
argument for RTL alone.

~~~sh
python3 -B experiments/which-sensor/run.py --out /tmp/which-sensor \
  --physical /path/to/Buscraft-physical.zip --jobs 4
~~~
