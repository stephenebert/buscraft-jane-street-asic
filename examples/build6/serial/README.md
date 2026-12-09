# Faster serial firmware at 40 MHz

Use one program at a time on engine 0 with its default routing. The four
programs use the existing instruction set. The four-engine sensor and
serial bridge example has its own timing contract.

| Program | Words | What changes |
| --- | ---: | --- |
| [SPI increment](spi.py) | 74 | Prepare the high bit early and handle a possible carry from the final request bit. Return the request plus one modulo 256. |
| [SPI CRC-8](spi.py) | 86 | Accumulate a reflected CRC as the request arrives. The reply is already in transmit order. |
| [UART receive](uart.py) | 25 | Check one 8N1 frame per arm. Pause for byte readback or trap on a low stop bit. |
| [UART transmit](uart.py) | 128 | Send six fixed bytes at an average of 16 Mbaud by alternating two and three clock periods. |

## Quick regression

Run from the checkout root with Python and Icarus Verilog on PATH. Choose
a new output directory. The script writes the four loader images, their
hashes, a simulation executable and the test log.

```sh
python3 -B -m examples.build6.serial.run --out build/serial-check
```

The [testbench](serial_tb.sv) uses only the public pins and loader. It
checks all 256 request bytes for both SPI roles. Each CRC request follows
an interrupted selection, with no loader intervention. UART covers all
256 bytes at three sender rates, two phases, and good and bad stop bits.
The six transmit bytes are decoded at the nominal rate. This quick run
uses RTL without propagation delays.

## Wire contracts

SPI uses mode 0. MOSI, MISO, clock and active-low select use pads 0–3 in
order. Hold select low for 1.6 µs before the first rising edge. Clock one
request byte and one response byte MSB first, with no gap between them.
The example checks a 110 ns half-period for increment and 350 ns for CRC,
including a 10 ns delay each way. Only the CRC image polls select during a
transfer. Restart the increment image after an interrupted transfer.

UART uses pad 0 in one direction at a time. With a 40 MHz clock the
receiver samples data on ticks 3, 6, 8, 11, 13, 16, 18 and 21 after first
seeing the start, then checks the stop on tick 23. The three test rates
are nominal and ±2%. The receiver must be armed for each frame.

Keep the original matched-clock 40 Mbaud test separate. At a 2% faster
peer rate, a bit can start 25.210 ns and end 49.720 ns after a reference
clock edge. A single input sampler ticking at 25 ns and 50 ns misses that
entire bit. No choice of program can reconstruct arbitrary missing data
from those samples.

## What the routed simulations established

All three timing views used the 40 MHz Build 6 layout from Tiny Tapeout
run 47606329584. UART at 16 Mbaud passed 189/189 matched-clock and
672/672 offset receives, plus 162 host decodes of transmitted frames.
The original 40 Mbaud image retained 189/189 matched receives but passed
580/672 with drift, compared with 585/672 for Build 5. Moving that signal
to another internal input improved drifted reception to 583/672 at the
cost of six matched-clock failures. The default mapping stays in place.

At a 350 ns SPI half-period, all 132 interrupted CRC transfers were
followed by a valid reply without a restart, 44 per timing view. The
host tested both sides of each sample edge, six request-boundary offsets
and six short selections. No physical measurements were taken. Icarus
models propagation delays here and skips the cell timing checks.

The two revised SPI programs restored all 15 cases that had passed on
Build 5 and failed on Build 6. On the original 2,808 points, 356 more
passed and no previous pass was lost. The increment reply passed 48/48 at
5 MHz, then 27/48 at 5.263 MHz. The one-byte CRC reply passed 48/48 at
2.222 MHz, then 35/48 at 2.273 MHz. These figures include all three timing
views. Keep 4.348 MHz as the conservative increment example. At 5 MHz
the worst simulated setup time of 5.011 ns cleared the test threshold
by just 11 ps.
