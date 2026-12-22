# Linux recognizes Buscraft as a low-speed USB device

Linux read an 18-byte device descriptor and an 18-byte configuration
descriptor from the simulated chip. It selected configuration 1. The guest
reported 1.5 Mbit/s and `lsusb` showed `Bus 001 Device 002: ID 1209:b707`.
These are illustrative IDs for an isolated simulation. The device has a
single vendor-specific interface with no application endpoints. This study
covers the control exchanges that got it recognized.

The starting point was an earlier [one-byte transmitter](../packets/usb/README.md).
Here the four engines receive packets, validate them, remember an address and
select a reply. The [plan](PLAN.md) predates the tests. The hardware and its
18 qualification inputs stayed frozen. The hosted netlist SHA-256 is
`40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a`.

## Which part did what?

| Engine | Instruction words of 512 | Work done in firmware |
|---|---:|---|
| [0](sampler.py) | 176 | Follow D+ and D−, rephase on transitions, decode NRZI, remove SYNC and stuffed zeros, then present each bit and a strobe. |
| [1](endpoint.py) | 252 | Assemble bytes, recognize packet IDs, check endpoint and current address, calculate token CRC5 and received data CRC16, then publish accepted packets in shared RAM. |
| [2](endpoint.py) | 193 | Interpret the tested requests. Select a descriptor chunk, repeat it until acknowledged and apply an address change after the status ACK. Indicate configuration on UIO6. |
| [3](transmit.py) | 495 | Read the requested response index and generate the two-wire reply, end-of-packet and release. The ten response choices have precomputed payloads, CRCs, stuffing and line levels. |

The device saw only the two USB pins during traffic. UIO0 and UIO1 carried
D+ and D−. UIO2 and UIO3 carried the recovered bit and strobe. UIO4 fed
the transmitter's shift output back to itself. UIO5 signaled a transmit
request and UIO6 marked configuration. The [fixture](usb_tb.sv) used the
public loader before traffic, prohibited host commands during the capture
and checked that all four engines remained active at the end.

The [Linux guest](linux/README.md) ran an unmodified kernel in QEMU with
its USB/IP virtual host controller. The adapter supplied the attachment
and serialized control transfers into packets. Five requests went directly
through USB/IP. The kernel completed SET_ADDRESS locally. The adapter
mirrored those eight bytes from usbmon on the pins, required the status
handshake and sent subsequent requests to address 2. Linux could not
observe a failure of that mirrored transfer. QEMU paused during callbacks.
The adapter did not reproduce physical attach, reset, keep-alive traffic or
wall-clock guest deadlines.

## What was observed?

Each normal Linux session contained six control transfers and 69 packets,
including 23 device replies. The host first asked for up to 64 device bytes.
It received 8, 8 and 2 with DATA1, DATA0 and DATA1 packet identifiers.
After changing address, it requested the device descriptor again, read
the 9-byte configuration header and the full 18 bytes, then selected
configuration 1. The configuration pin rose after the last host ACK.

| Run | Result | Time from host SE0 release to first device K |
|---|---|---|
| RTL | All six completed | 1.887–2.633 µs |
| Functional hosted gates | All six completed | 1.887–2.633 µs |
| Hosted gates with slow delays, 1.08 V, 125 °C | All six completed | 1.887–2.633 µs |

The test window was 2 to 7.5 low-speed bit times, or about 1.333 to 5 µs.
A [separate decoder](audit.py) checked driver ownership, packet boundaries,
stuffing, CRCs and timings from the raw pins. The stacked sigrok decoders
checked packet fields independently. The comparison uses the settled D+/D−
edge for turnaround. The live host starts its timer at the first asserted
output enable. The checker allows up to 5 ns skew in the delay view.

In the main RTL and functional gate pair the bus transitions and times
agreed. Of 8,037 raw rows, 880 on the auxiliary bit and strobe moved by
one 20 ns core clock. Some host changes coincided exactly with a rising
core edge. Scheduling each host packet to start on a falling edge made
all 8,037 rows identical. Neither simulation models metastability.

The [modeled host](host.py) added wrong-address and wrong-endpoint
controls, damaged one token CRC5 and one data CRC16, and tried the old
address after assigning address 2. None elicited an ACK. Withholding
the first descriptor ACK caused a byte-identical retry. Acknowledging
that retry advanced the descriptor. Both models agreed on the full USB
wire history of 83 packets. The separate control run had 1,020 shifted
auxiliary rows out of 10,607. These fault injections were outside Linux.

## Limits and earlier attempts

The first 153-word sampler lost phase on an all-ones stress input in a
software model at a 1.5% slow rate. The final version re-anchors during
SYNC. The saved receiver-only RTL and gate tests cover 16 packets at four
initial phases at the nominal rate. No oscillator tolerance claim is made.
One early fixture ended a capture before the ACK had finished. Another
waited a fixed time before host acknowledgments. The final host watches
the output enables and responds after release.

The program handles the demonstrated zero-string profile and lengths. It
does not validate every setup field or implement arbitrary requests,
interfaces, suspend, remote wakeup or a general reset sequence. The
sampler has no dedicated error flag for a missing terminal stuff bit.
All device measurements are digital simulations. The file contains
62,854 interconnect and 87,969 cell paths. I count [cell delays only](../../timing-runs/)
for this replay. The adapter omits five SRAM timing-check sections and
Icarus skips 3,044 more. No USB electrical or full protocol compliance is claimed.

## Replay

Run these commands from the root of [`buscraft-review-50mhz-r2`](../../../docs/current-release.md#check-the-tagged-checkout) with Python 3.11 or newer. The first
reassembles all images, decodes the [pin records](../../../results/build7/usb_device/captures.zip),
checks the Linux logs and compares [measurements](../../../results/build7/usb_device/receipt.json).
The second repeats external decoding with the existing local
[sigrok image](../census/external/README.md).

~~~sh
python3 -B -m experiments.build7.usb_device.check
python3 -B -m experiments.build7.usb_device.check --decode
~~~

For new simulations use a fresh workspace, Icarus with interconnect
support, the USB [guest build](linux/README.md), the local sigrok image
and [`Buscraft-physical.zip`](../../../docs/current-release.md#get-the-review-package). Set `B7_USB_GUEST` and `B7_PHYSICAL` as
described in the guest guide. The commands below run the actual guest
for each normal session and keep the negative controls separate.

~~~sh
w=$(mktemp -d)
for m in rtl gates
do
  python3 -B -c 'from pathlib import Path
from experiments.build7.usb_device.bench import trial
import sys
trial(Path(sys.argv[1]),sys.argv[2])' "$w/sample-$m" "$m"
  python3 -B -m experiments.build7.usb_device.host "$w/check-$m" "$m"
  python3 -B -m experiments.build7.usb_device.host "$w/guest-$m" "$m" --linux
  python3 -B -m experiments.build7.usb_device.host "$w/aligned-$m" "$m" --linux --phase 0
done
python3 -B -m experiments.build7.usb_device.host "$w/guest-slow" slow --linux
python3 -B -m experiments.build7.usb_device.check --collect "$w" --results "$w/records"
~~~
