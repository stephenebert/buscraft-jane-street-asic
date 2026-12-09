# When can the SPI host send the next byte?

This test preserves the [original firmware](../bridge/baseline.py) and
its pin recordings by hash. The [revised bridge](../bridge/README.md#when-the-next-request-starts-early)
handles the two early requests without a BUSY wire. Use the original
programs below to reproduce the failure and the separate BUSY workaround.

At 1 MHz SPI, the original bridge needs longer to forward two UART bytes
at 1 Mbaud than it takes the SPI host to finish its transaction. The
[bridge](../bridge/README.md) spaces requests generously. This experiment
deliberately starts the next request early and tests an acknowledgment.

## What the pins showed

In each fresh 50 MHz RTL simulation, the host sent `C7` followed by `35`.
Each SPI frame had 16 clocks with an extra bit time before the CRC reply.
The table counts the four starting phases, one 20 ns clock apart, at
each gap. The first transfer correctly forwarded `C7 5B` in every row.

| Host policy | Gap | Second UART pair | Second SPI reply | Runs |
|---|---:|---|---|---:|
| Fixed delay from chip-select release | 0.5 µs | Missing | MISO enabled late | 4/4 |
| Fixed delay from chip-select release | 5 µs | `40 C7` | MISO enabled late | 4/4 |
| Fixed delay from chip-select release | 12.5 µs | `35 8B` | `8B` | 4/4 |
| Wait for acknowledgment, then delay | 0.5, 5 or 12.5 µs | `35 8B` | `8B` | 12/12 |

The 5 µs result matters because **the CRC was correct for the wrong byte**.
The target began listening partway through the second frame. The independent
decoder recovered `35` from MOSI and `40 C7` from UART. It checked CRC-8
of `40` by polynomial division. In both early cases the target kept driving
MISO throughout the 2,000 clocks (40 µs) recorded after the second select
rose. A host must avoid starting another transfer while the target is busy,
especially on a shared bus.

## Handshake

Engine 2 runs the unchanged [36-word SPI target](../bridge/baseline.py).
It waits for zero in the low byte of SRAM word `0x1ff`, accepts a request,
stores the byte and CRC at `0x101`, then writes the ready flag with low
byte one. Engine 3 runs the original 29-word UART program. It polls that
flag, loads the payload, transmits both bytes and clears the flag. Each
word has one writer in each phase. Fixed SRAM slots serialize individual
accesses. Firmware orders the payload and flag operations.

For this experiment a [nine-word observer](busy.py) on engine 0 mirrors the
flag onto pad 0 as BUSY. Engine 1 stays stopped. The observer runs for both
policies. The host sees BUSY high by the end of the first SPI frame, then
waits for BUSY to fall before timing its next request. A low level at startup
does not acknowledge a transfer. The extra pin and engine replace the sensor
fixture for this test. This is one way to provide backpressure when those
resources are free.

* Fixed gaps run from the rising edge of the first active-low chip select
  to the falling edge of the second.
* Acknowledged gaps run from BUSY falling to the second chip select falling.
  The host sees BUSY fall 565–572 clocks after the first select rises.
* In four additional control runs with a 0.5 µs acknowledged gap, flipping
  address bit 8 in the UART load selected cleared word `0x001`. Both SPI
  replies were correct and the UART emitted `00 00 00 00`. The checker
  required this mismatch in every control.

The test uses two requests per run and stops recording 40 µs after the second
frame. It establishes behavior within those windows. It does not establish
a minimum safe fixed delay, eventual recovery, continuous throughput or
electrical timing. A stalled consumer could keep BUSY high indefinitely.

## Reproduce

From the repository root with Python 3.11+ and Icarus Verilog, choose a fresh
output directory. The first command runs all 28 cases. The second decodes the
saved pin recordings without the assembler or simulator.

```sh
python3 -B -m examples.build7.mailbox.run --out build/mailbox
python3 -B -m examples.build7.mailbox.decode build/mailbox
cmp build/mailbox/summary.json examples/build7/mailbox/results.json
```

[Recorded results](results.json) include the source, program and raw capture
hashes. Every sample has a picosecond timestamp, resolved pad byte and output
enable byte. The checker validates host clocks and payloads, MISO drive and
CRC, BUSY pulse timing, UART framing and data, and the observation window.
The host loader stays idle during each recording. Each replay uses the
behavioral SRAM model and the final 50 MHz RTL without propagation delays.
