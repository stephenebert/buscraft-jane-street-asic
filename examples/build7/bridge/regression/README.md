# Two requests without a BUSY pin

With the [original firmware](../baseline.py), a second request 5 µs after
deselection sent `40 C7` to UART even though the host sent `35`. The
checksum belongs to the wrong byte. The SPI target also continued to drive
MISO throughout the next 40 µs of observation.

The [revised SPI and UART programs](../firmware.py) use 54 and 31 words.
The UART engine copies the payload and checksum into its private W register
before clearing the shared flag. SPI checks space once after chip select.
When the mailbox is full it waits for deselection and ignores the entire
request. The target also checks select while waiting for each clock level.
Only engines 2 and 3 run in this test. The [earlier BUSY experiment](../../mailbox/README.md)
used an additional engine and pin.

## Observed at the pins

I used the same 50 MHz circuit and 1 MHz mode 0 host as the
[four-engine example](../README.md). The host sent `C7` and then `35`.
A complete frame has eight request clocks, an extra bit time to prepare
the CRC and eight response clocks. A gap starts at the rising edge of
active-low select and ends when it falls again. The starting times span
all four shared-memory slots in 20 ns steps.

| Test | Expected UART bytes and pin behavior | Cases per model |
|---|---|---:|
| Complete frames separated by 0.5, 5 or 12.5 µs | `C7 5B 35 8B` and both SPI checksums | 12/12 |
| Deselect after four input clocks | Discard the partial input. Receive `35 8B` on the next request. | 4/4 |
| Deselect after four reply clocks | Keep the accepted request. Forward `C7 5B 35 8B` once. | 4/4 |
| Deselect four core clocks after the eighth falling edge | Keep the accepted byte, release MISO and receive the next request. | 4/4 |
| UART stopped, then restarted during a rejected frame | Leave MISO undriven throughout that frame. Forward `C7 5B` and accept `35 8B` on retry. | 4/4 |

The four- and twelve-clock frames end 25 core clocks after the last
falling SCK edge. The eight-clock case allows just four clocks. Each
retry starts 25 clocks after deselection. For the full-mailbox test,
the host selects again after 25 clocks, starts the UART loader command
100 clocks into that frame and retries 1,000 clocks after deselection.
Only this test uses loader traffic during a capture. The testbench samples
every rising core edge, including 2,000 clocks after the last deselection.
Across the 28 repaired cases MISO released within eight observed clocks.
Both the [RTL](rtl.json) and [functional gate](gates.json) recordings
matched byte for byte. Each model also reproduced the original failure
in a single 5 µs control.

The host changes select only while SCK is low and leaves at least 25
core clocks (0.5 µs) between frames. This test does not cover simultaneous
edges or deselection with SCK high. UART still needs at least 20 µs to send two
8N1 bytes at 1 Mbaud. A long stream of shorter SPI frames can fill the
one-word mailbox. A host that needs guaranteed delivery must pace its
requests or use explicit flow control. An undriven MISO level alone does
not tell a physical host whether a transfer succeeded. These are sampled
digital signals with behavioral SRAM and no annotated delays.

## Reproduce

Run from the repository root with Python 3.11+ and Icarus Verilog.
Use fresh output directories. The [decoder](decode.py) can recheck the
recordings using only Python. It validates the select and clock windows,
request and reply bits, drive intervals, UART framing and CRC by polynomial
division. It reads no internal engine state.

```sh
python3 -B -m examples.build7.bridge.regression.run --out build/pairs-rtl
python3 -B -m examples.build7.bridge.regression.decode build/pairs-rtl
cmp build/pairs-rtl/summary.json examples/build7/bridge/regression/rtl.json
```

For functional gates, set `NETLIST` and `CELLS` as in the
[bridge instructions](../README.md). The runner checks the hosted netlist
hash and compares the actual pin files and both firmware images.

```sh
python3 -B -m examples.build7.bridge.regression.run --out build/pairs-gates \
  --netlist "$NETLIST" --cells "$CELLS" --compare build/pairs-rtl
cmp build/pairs-gates/summary.json examples/build7/bridge/regression/gates.json
```
