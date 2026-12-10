# SPI and UART running together on Buscraft

These are bounded functional simulations of existing protocol families. The
[production generators](../../../tools/protocol_program.py) already include SPI
controller and UART receive firmware. The [UART transmitter](../../../tools/uart_program.py)
also predates this exercise. The additions here test the controller's input
timing, a four-byte exchange and two independent UART directions at once.

The 50 MHz RTL and the final hosted netlist each ran all 12
cases. The [records](../../../results/build7/spi_uart/result.json) include
program hashes, pin hashes, decoded data and the expected negative outcomes.
There is no SDF, physical board, analog pad model or measurement of setup and
hold limits.

## SPI controller

Engine 0 drives UIO0 MOSI, UIO2 SCK and UIO3 active-low CS. The peer drives
UIO1 MISO beginning 20 ns after selection, updates it 20 ns after falling
clocks, and releases it 20 ns after deselection. The decoder reads both data
lines MSB first on rising clocks with SCK idle low. Each active clock is high
for 200 ns and normally low for 200 ns, giving 2.5 MHz within each byte.
The first rise is 180 ns after selection. CS rises 220 ns after the final fall.

| Firmware | 16-bit words | MOSI | Base and changed MISO readbacks | CS low |
| --- | ---: | --- | --- | ---: |
| Existing spi_master_program | 17 | 9F | 62 / BD | 3.400 µs |
| Aligned single byte | 18 | 9F | 62 / BD | 3.400 µs |
| Aligned burst | 59 | 03 AC 70 4D | 5C E2 81 36 / A3 1D 7E C9 | 13.240 µs |

The burst uses one CS assertion and 32 pulses. Each received byte goes to
shared SRAM. The three low intervals between bytes last 280 ns each, including
the store and loop setup. The peer supplies test bytes without interpreting
MOSI as a device command.

**The original receiver can disagree with the rising-edge decoder.** In each
late case the peer inverts the first MISO bit from 60 to 180 ns after the first
rise, within the 200 ns high phase. The 17-word and 18-word programs produce
identical external pin records for each matching input, including this pulse.
Their loader readbacks separate the two schedules.

| Perturbed case | Rising edges | Rise + 140 ns | Loader RX |
| --- | --- | --- | --- |
| Original | 62 | E2 | **E2** |
| Aligned single byte | 62 | E2 | 62 |
| Aligned burst | 5C E2 81 36 | DC E2 81 36 | 5C E2 81 36 |

At this setting the original IN instruction executes nine clocks after the
rise. Its two-stage input synchronizer exposes the sample from seven clocks
after the rise. The aligned program executes IN two clocks after the rise
and spends the rest of the high interval waiting. This places the effective
sample on the modeled rising edge. The waveform comparison probes one
unstable interval. It does not measure a physical sampling aperture or
establish compatibility with every SPI target.

## Simultaneous full-duplex UART

Engine 0 runs the 38-word production transmitter on UIO0. Engine 1 uses a
63-word receive program on UIO4, checking the start and stop centers and
storing each byte in shared SRAM. Both directions use 1 Mbaud, 8N1, LSB first.
The peer starts independently at 447 ns and sends contiguous frames. The first
TX start is at 70 ns. The transmitter spends 40 ns extra between frames.
Corresponding 10 µs frames overlap by 9.623, 9.663, 9.703 and 9.743 µs.

| Case | TX pin | RX pin data | Receiver outcome |
| --- | --- | --- | --- |
| Base | D3 28 71 A6 | 4E 91 C2 5B | All four bytes read back |
| Changed | D3 28 71 A6 | B1 6E 3D A4 | All four bytes read back |
| Bad final stop | D3 28 71 A6 | 4E 91 C2 5B | Engine 1 fault status 4, no payload readback |

The bad case holds the last RX stop low for a bit. TX completes normally.
The fixture checks a fixed four-frame exchange at one phase and baud rate.
It does not test indefinite streaming, baud recovery or fault recovery.

## Replay and regeneration

Run from the root of [`buscraft-review-50mhz-r2`](../../../docs/current-release.md#check-the-tagged-checkout) with Python 3.11 or newer. Offline replay needs
only the standard library and the repository files.

~~~sh
python3 -B -m experiments.build7.spi_uart.check
~~~

To regenerate, provide Icarus Verilog and `Buscraft-physical.zip`.
Choose a new output directory. The [shared extractor](../blind/run.py)
checks the qualification ZIP, models, netlist and frozen RTL against the
[freeze record](../blind/freeze.json).

~~~sh
python3 -B -m experiments.build7.spi_uart.run --physical /path/to/Buscraft-physical.zip --out build/new-spi-uart
python3 -B -m experiments.build7.spi_uart.check --records build/new-spi-uart
~~~

The [fixture](pins_tb.sv) checks hardware profile 0701, configures and reads
back the routes, and verifies every uploaded word through the public loader.
No host command occurs during a capture. After the transfer it reads paused
RX bytes with acknowledged low/high nibbles, checks the terminal status and
checks that all drivers release. The UART fault case checks status instead.

Each case retains one identical copy of the two resolved traces plus separate
RTL and gate transcripts containing their trace digests. The runner compares
the raw traces byte for byte before discarding the duplicate. CSV rows store
integer nanoseconds from the acknowledged engine 0 START, then hexadecimal
peer levels, peer drive mask, resolved pads and chip output enables. Undriven
peer bits specify passive levels. The final row marks the capture duration.

The [decoder](decoder.py) uses only these wires. The [checker](check.py)
compares its result with the prescribed bytes and loader transcript. It also
rejects four mutations per case, comprising a flipped outgoing data bit, a
flipped peer bit, a shifted SPI clock or inverted UART stop, and an altered
readback or fault status. These 48 checks operate offline on the records.
The late MISO pulses and bad stop are separate live peer tests on both models.
