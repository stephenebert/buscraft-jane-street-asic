# Modbus with a live 16-bit register

For other 50 MHz examples, see the [HX711 monitor with SPI-to-UART forwarding](bridge/README.md) and [concurrent CAN, LIN and SMBus](buses/README.md).

One Buscraft engine accepts a function 03 request, computes the request
CRC-16/MODBUS, looks up a value, computes a fresh response CRC and
serializes the result. The loader reads back every word and arms engine 0
once. RX uses UIO0. TX uses UIO1. The other engines stay stopped. Four
scratch words in shared SRAM (0x100 through 0x103) hold the selection, the
response, the counter and a saved field. No register or checksum crosses a
feedback pin.

The [older diagnostic](../../docs/modbus-diagnostic.md) used 85 + 128 words
on two engines. It encoded two fixed replies, including their CRCs, and
used six pads for RX, TX, feedback, checksum verdict and register choice.
The first one-engine draft here unrolled the receiver and used 280 words.
Reusing the receiver for all eight bytes reduced it to **199 of 512 words**
while keeping the same pin-level outcomes. The accumulator holds a one-hot
field index while an independent 16-bit register holds the running CRC.
This compares two implementations with different firmware, registers and
memory use. It does not measure a minimum size or isolate the hardware gain.

## Fixed cases and results

The [trial plan](PLAN.md) specifies the nine original cases, the timing
and counter checks, and the rules for silence and recovery. Two further
trials exercise the former fast and slow sender failures. The 18-request
session is repeated in RTL with a separately assembled wait schedule at
each clock. The UART peer supplies 8N2 at 19,200 baud unless specified.

| Trial | 40 MHz RTL | 50 MHz RTL |
| --- | ---: | ---: |
| Correct replies / expected | 12/12 | 12/12 |
| Requests requiring silence | 6/6 | 6/6 |
| Next request successful after each rejection | 6/6 | 6/6 |
| Time to first reply bit from end of request | 2.0596–2.0650 ms | 2.0554–2.0635 ms |
| Public pin records including endpoints | 1,042 | 1,042 |
| Corrupt captures rejected | 2/2 | 2/2 |

Unit 0x11 exposes the two original fixed values at 0x0120 and 0x0121.
The additional register at 0x0123 increments only on an accepted read.
For the following sequence all bytes are hexadecimal. The two CRC bytes
are transmitted low first while the register value is sent high first.

| Request | Response |
| --- | --- |
| 11 03 01 23 00 01 76 AC | 11 03 02 00 FF 39 C7 |
| 11 03 01 23 00 01 76 AD | Silence |
| 11 03 01 23 00 01 76 AC | 11 03 02 01 00 78 17 |
| 11 03 01 23 00 01 76 AC | 11 03 02 01 01 B9 D7 |

Other negative cases cover a bad CRC for a fixed register, unsupported
0x0122 with a correct CRC, a missing trailer, an extra zero preserving
zero residue and a 22-bit gap before the CRC. Sampling is synchronized to
each character. The earlier 4.75 µs gap at a 52.075 µs bit period and
the two previously silent contiguous periods of 51.650 and 52.150 µs
all produced correct replies. These three points are individual tests,
not a complete tolerance sweep.

The digital peripheral handles one register per request. It stays silent
instead of generating exception responses. It omits writes, multidrop
direction control, general RTU timing validation and electrical behavior.
Passing at a selected RTL clock does not establish routed timing.

## Reproduce

Use Python 3 and Icarus Verilog with SystemVerilog from the source root.
Each run requires a fresh output directory.

```sh
python3 -B -m examples.build7.run --mhz 40 --out build/modbus40
python3 -B -m examples.build7.run --mhz 50 --out build/modbus50
python3 -B examples/build7/decode.py build/modbus50
```

For a shorter check, use `--counter-only` on both the run and the decoder.
It exercises the first three transactions from the counter table using
the same firmware as the full session. For a functional gate comparison,
set NETLIST to the logical routed Verilog file and CELLS to the IHP
standard-cell Verilog directory.

```sh
python3 -B -m examples.build7.run --mhz 50 --counter-only --out build/short-rtl
python3 -B -m examples.build7.run --mhz 50 --counter-only --out build/short-gates \
  --netlist "$NETLIST" --cells "$CELLS"
cmp build/short-rtl/pins.csv build/short-gates/pins.csv
python3 -B examples/build7/decode.py --counter-only build/short-gates
```

The decoder reconstructs both UART streams from public pin changes. It
checks framing, request timing, ownership, responses and CRC using a
left-shifting, reflected-input recurrence independent of the RTL's
right-shifting update. Deliberately removing a TX edge or violating pin
ownership must make verification fail. The gate option uses functional
models without propagation delays.
