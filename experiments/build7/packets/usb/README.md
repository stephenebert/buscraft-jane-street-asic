# A USB DATA0 packet from a byte received after startup

One 392-word program sent all 256 byte values in shuffled order and repeated the first. Engine 0 started once per model. RTL and the 50 MHz routed gates produced identical recordings, including all 15,706 public pin records. This follow-up to the 30-role draw tests a low-speed digital transmitter. The separate [four-engine device](../../usb_device/) handles tokens and handshakes for Linux enumeration. Both experiments simulate digital pins.

The peer clocks in one byte every 44 µs on pads 2 and 3, then releases pad 2. The firmware uses pad 2 for shifter feedback and drives D+ and D− on pads 0 and 1. It computes CRC-16, inverts the two checksum bytes and tracks consecutive ones through the payload and checksum. Of 257 packets, 227 needed zero stuffed bits, 26 needed one and four needed two. The sync field and DATA0 packet identifier are fixed. [Firmware](firmware.py)

## Check the stored evidence

From this directory, run `python3 -B check.py` with Python 3.11 or later. The standard-library checker reconstructs the auxiliary input and decodes NRZI, stuffing, payload, CRC residue and end-of-packet from the recorded pins. It compares the saved sigrok line and packet annotations, tries a wrong expected byte and changes one symbol per packet. All 257 altered packets failed.

- [Checker](check.py)
- [Recordings](captures.zip)
- [Image, netlist and delay identities](receipt.json)

Nine inputs per delay view were `7F 1F 00 CC F0 01 9B FF 7F`. Each view preserved the order and polarity of 720 transitions counted separately on the four pads and their enables. The checker reads the raw picosecond files and samples the bus every 20 ns with a fixed phase. All nine packets decoded in each view. The 20 ns bound in the checker measures edge rounding relative to packet start on the sampled waveform. It gives no electrical timing guarantee.

| Delay view | Packets | Largest delay from the functional edge | Largest skew for simultaneous edges |
|---|---:|---:|---:|
| Fast | 9/9 | 2.28 ns | 0.51 ns |
| Typical | 9/9 | 3.49 ns | 0.75 ns |
| Slow | 9/9 | 5.64 ns | 1.20 ns |

The archive contains one shared image, loader readback lines, the functional host and pin files, the nine-input RTL reference and the delayed traces. The timing records identify the adapted SDFs. Icarus skipped 3,044 timing-check sections per run. The adapter removed five SRAM timing-check sections. These simulations cover propagation delays. [Delay model](../../census/TIMING.md)

## Reproduce from the repository root

Use a fresh output directory per command. The first command uses Python and the production assembler. The second invokes the two external sigrok decoders on the recordings. For fresh simulations, put Icarus on the path and set `B7_PHYSICAL` to the physical ZIP. The timed run uses three parallel simulator processes.

- [External decoder setup](../../census/external/README.md)
- [Runner](run.py)

~~~sh
python3 -B -m experiments.build7.packets.usb.run build/usb-image
python3 -B -m experiments.build7.packets.usb.run build/usb-decode --decode
python3 -B -m experiments.build7.packets.usb.run build/usb-functional --simulate both
python3 -B -m experiments.build7.census.views build/usb-views
python3 -B -m experiments.build7.packets.usb.run build/usb-timed --simulate timed --views build/usb-views
~~~
