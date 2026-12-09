# SPI controller mode extension

Keep the frozen Build 7 hardware, public loader, routes, 50 MHz clock and
production assembler. Use mode 0 as the existing four-byte control. Apply
[Microchip table 30-2](https://onlinedocs.microchip.com/oxy/GUID-DE09DA5A-1CBB-49A8-9DA0-B2EB94E57E56-en-US-11/GUID-67490DA2-F73A-42D5-889A-2AF016ADDFE3.html).
Modes 0 and 1 idle low, 2 and 3 idle high. Sample on the leading edge in
0 and 2, on the trailing edge in 1 and 3. Data must be ready before that edge.

For each mode, use one engine, one active-low select and 32 MSB-first clocks.
Require 400 ns per bit within bytes and report interbyte gaps. Send
03 AC 70 4D. First read 5C E2 81 36, then change only the peer to A3 1D 7E C9.
Invert MISO from 60 to 180 ns after the first sample in a separate capture.
The controller should still read the base reply. For a negative control
supply every bit 40 ns after its sample instead. The idle pull-up should
yield AE 71 40 9B. This is a corrupt reply, with no error indication expected.

Check every program word, bus directions, pin decode, SRAM readback, halt and
release. Compare RTL and functional hosted gates and independently decode
both directions with sigrok. Replay normal reads with propagation delays at
fast, typical and slow corners. Report disagreements and misses. No electrical
measurements, streaming, device command interpretation or maximum rate claim.

## Follow-up after first comparison

The byte-for-byte CSV assertion failed first on mode 1. Separate raw simulator
events at one timestamp can describe coincident updates on different data
lines. Keep both traces. Reject any clock, select or output-enable change at
a duplicate timestamp. Compare every transition of each individual signal,
including its exact time, and retain the original file equality result.
Repeat a base transfer in all modes with only target launch shifted from
20 ns to 19 or 21 ns. Require raw file equality in both off-coincidence runs.
