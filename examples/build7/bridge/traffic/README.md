# Sustained SPI traffic and short replies

The repaired bridge accepted every byte with 625 core clocks between
transactions. With just 25 clocks between them the SPI host outpaced the
UART. The bridge declined 36 whole requests. None of those requests reached
the UART, and every accepted byte arrived in order with its own CRC.

| CS high | Requests | Accepted | Declined | UART bytes | Longest MISO release |
| --- | ---: | ---: | ---: | ---: | ---: |
| 625 clocks (12.5 µs) | 256 | 256 | 0 | 512 | 4 clocks |
| 25 clocks (0.5 µs) | 256 | 220 | 36 | 440 | 4 clocks |

This is a 50 MHz RTL simulation with only engines 2 and 3 active.
The test loads the programs once. Each stream sends every byte once in
the order `(197*i + 71) mod 256` for `i = 0…255`. A mode 0 transaction
uses eight 1 MHz input clocks, one extra bit time for turnaround and eight
reply clocks. CS stays low for 25 more core clocks after the last falling
edge. At the shorter gap a request arrives every 18 µs. Two 1 Mbaud 8N1
characters take at least 20 µs.

The decoder requires one continuous MISO drive interval covering every
clock of an accepted frame, or no drive at all throughout a declined frame.
**Output enable (OE) is a simulation indicator only.** An SPI host cannot
reliably identify a declined frame from a floating MISO line. Use adequate
spacing or an explicit ready signal when every request must arrive.

The second test ends CS 1 through 40 core clocks after the eighth falling
edge of `C7`, omitting the reply. After 25 clocks with CS high the host sends
a complete `35` transaction. All 160 cases (40 delays × four start phases)
forwarded `C7 5B 35 8B` on UART and returned `8B` on the second SPI transfer.
The longest observed MISO release took eight clocks. CS changes only while
SCK is low. These tests do not cover simultaneous edges or physical timing.

## Repeat from the repository root

Use Python 3.11+ and Icarus Verilog with a fresh output directory.

```sh
python3 -B -m examples.build7.bridge.traffic.run --out build/traffic
cmp build/traffic/summary.json examples/build7/bridge/traffic/result.json
python3 -B -m examples.build7.bridge.traffic.decode build/traffic/pins.csv
```

The [receipt](result.json) includes source, image and recording hashes.
The last command rechecks the saved samples without loading firmware or
examining internal state. The CSV columns are case, phase, time in picoseconds,
pad byte and OE byte. Cases −1 and 0 are the two streams. Positive cases
specify the delay before deselecting. The decoder verifies CRC-8 by polynomial
division, every UART bit width and both bytes per accepted request. Each
recording continues for 3,000 clocks after the last deselection and must
end with at least 500 idle UART clocks.
