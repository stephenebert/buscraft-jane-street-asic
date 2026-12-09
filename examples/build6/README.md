# Four engines on eight pins

> Historical 40 MHz fixture. Use the [SPI-to-UART bridge](../build7/bridge/README.md) for the 50 MHz chip.

This functional test keeps four firmware programs running from one upload.
The two sensor programs share the clock and data pins. The SPI target passes
a word to the UART transmitter through on-chip data SRAM. Neither needs a
host to move the data.

| Engine | Role | External pins |
| --- | --- | --- |
| 0 | HX711 target, short conversion waits | clock 0, data 1 |
| 1 | Check the selected sensor input and 24-bit word | observe 0 and 1, alarm 4 |
| 2 | SPI mode 0 target, receive a live byte and return CRC-8 | MOSI 2, MISO 3, SCK 5, active-low select 6 |
| 3 | UART 8N1, forward the SPI byte and its CRC-8 | TX 7 |

## Acceptance criteria set before testing

* Compare a healthy sensor with a version that returns A's value on the
  first B conversion. Require zero vs one alarm, recovery on the next B
  conversion and no reload. Both runs use the same clock and SPI requests.
* Decode HX711 words and channel selections, SPI requests, replies and UART
  frames independently from external pin recordings. Require a live response
  and two UART bytes per request, with a correct CRC-8 (polynomial 0x07,
  initial and final XOR zero). Reject driven input pins, missing output enables,
  unexpected clocks or UART framing errors.
* Require a selected SPI transfer with a simultaneous UART frame at the alarm.
  The serial traces must agree across healthy and faulty runs. The public
  loader stays idle throughout the measurements.
* As a negative control, direct UART to the wrong SRAM address. Require a
  UART data mismatch while the SPI and sensor checks continue to pass.

This is a digital chip test at a 40 MHz core clock. The reader and SPI host
are simulated fixtures. The timing here does not establish physical margins.

## Replay

With Python 3.9+ and Icarus Verilog on PATH, run from the source root.

```sh
python3 -B -m examples.build6.run --out ../parallel-check/rtl
python3 -B examples/build6/decode.py ../parallel-check/rtl
```

The first command builds and tests all three cases. The second rechecks
the saved CSV files with just the Python standard library. Each row gives
the time in picoseconds, resolved pad byte and output-enable byte, sampled
once per core clock. The summary includes source, program and capture hashes.

For a second run on functional gates, set `NETLIST` to the Build 6 Verilog
netlist and `CELLS` to the directory containing `sg13cmos5l_udp.v` and
`sg13cmos5l_stdcell.v`. The SRAM models come from `test/models/ihp`.

```sh
python3 -B -m examples.build6.run --out ../parallel-check/gates \
  --netlist "$NETLIST" --cells "$CELLS" --compare ../parallel-check/rtl
```

`--compare` requires byte-identical firmware, stimulus and external pin
recordings, including timestamps. Both runs are functional simulations
without delay annotation.

## What the fixture exercises

The sensor returns seven words on channels A, A, A, B, B, B, A. The first
B word is the deliberate fault in the stale case. The reader uses 2.5 µs
half-clocks and shortened conversion intervals. It only requests A/128 and
B/32. The checker observes the sensor pins and pulses its alarm on a mismatch.

Fourteen distinct bytes arrive on 1 MHz SPI, two during each conversion read.
The host pauses for one extra bit time between each request and its CRC.
The target saves the two bytes at address `0x101`, then sets a ready flag at
`0x1ff`. UART transmits both bytes at 1 Mbaud and clears the flag. This is a
single-slot mailbox. The host leaves enough time for each pair to drain before
the next transfer. Continuous back-to-back SPI traffic is outside this test.

The wrong-address case changes just the UART load to `0x001`. This word is
zero after startup. Thirteen pairs should mismatch. The `00 00` pair is the
sole exception because CRC-8 of `00` is also `00`.
