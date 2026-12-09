# Four engines on eight pins at 50 MHz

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

## Checks carried over from the 40 MHz four-engine design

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

This is a digital chip test at a 50 MHz core clock. The reader and SPI host
are simulated fixtures. The timing here does not establish physical margins.

## Replay

With Python 3.11+ and Icarus Verilog on PATH, run from the source root.

```sh
python3 -B -m examples.build7.bridge.run --out build/bridge/rtl
python3 -B examples/build7/bridge/decode.py build/bridge/rtl
```

The first command builds and tests all three cases. The second rechecks
the saved CSV files with just the Python standard library. Each row gives
the time in picoseconds, resolved pad byte and output-enable byte, sampled
once per core clock. The summary includes source, program and capture hashes.

For a second run on functional gates, set `NETLIST` to the final 50 MHz Verilog
netlist and `CELLS` to the directory containing `sg13cmos5l_udp.v` and
`sg13cmos5l_stdcell.v`. The SRAM models come from `test/models/ihp`.

```sh
python3 -B -m examples.build7.bridge.run --out build/bridge/gates \
  --netlist "$NETLIST" --cells "$CELLS" --compare build/bridge/rtl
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
The target stores both bytes at `0x101` and sets the ready flag at `0x1ff`
after the eighth falling edge. The UART program copies the pair into its
private 16-bit W register, clears the flag and transmits at 1 Mbaud. The
mailbox can now hold one more pair while transmission is in progress.

The wrong-address case changes just the UART load to `0x001`. This word is
zero after startup. Thirteen pairs should mismatch. The `00 00` pair is the
sole exception because CRC-8 of `00` is also `00`.

## When the next request starts early

The [original programs](baseline.py) could join a frame partway through
and compute a valid CRC for the wrong byte. The [original test](../mailbox/README.md)
preserves that failure and a workaround using an extra BUSY pin and engine.
The nine historical four-engine propagation-delay runs used those original
SPI and UART programs.

The [revised firmware](firmware.py) uses the same four engines and eight
pins. SPI checks for space once per selection. If full, it skips the entire
frame even if UART frees space mid-frame. Deselecting the target aborts a
partial input and releases MISO. Once the request is complete, cutting the
reply short cannot cancel the UART transfer.

* The revised [RTL](current-rtl.json) and [functional gate](current-gates.json)
  runs above matched on all three four-engine cases, including the alarm
  and deliberate wrong-address control.
* The [28 boundary tests](regression/README.md) cover short gaps, truncated
  frames, a stalled consumer and retry. The [timed replay](timed_fix/README.md)
  checks two short gaps on the routed design with the sensor engines idle.
* The [traffic sweep](traffic/README.md) checks sustained input separately.
  Two 8N1 bytes take at least 20 µs at 1 Mbaud. Pace the host or use explicit
  flow control. A physical host cannot reliably infer acceptance from an
  undriven MISO wire.
