# Which bits did the engine compute?

These three follow-ups are separate from the [30 stored-message tasks](../census/README.md). The USB and Ethernet programs ran on the same 50 MHz RTL and [routed netlist](../../../results/build7/README.md). Each used one engine. All observations come from digital models.

| Experiment | Input available at startup | What the check establishes |
|---|---|---|
| [USB DATA0](usb/) | No payload bytes | After a single start, a 392-word program took all 256 values and one repeat through auxiliary pins. The engine computed the checksum and stuffed the bits. All 257 packets decoded. Nine more decoded per delay corner. For Linux enumeration see the [four-engine device](../usb_device/). |
| [Ethernet transmitter](ethernet/) | Frame and checksum | A prepared 64-byte frame plus preamble and delimiter took 57.6 µs at a nominal 10 Mbit/s. The decoder rejected both bad checksums. The receiver knew the bit period and frame length. No electrical link. |
| [RP2040 PIO](pio/) | One repeating HX711 word | Ten emulated instructions reproduced all 3,750 sampled bits. This test used assumed delays and omitted the independent checker. It cannot establish a speed advantage. |

From the repository root, check the saved evidence with Python 3.11 or later.

~~~sh
python3 -B experiments/build7/packets/usb/check.py
python3 -B experiments/build7/packets/ethernet/check.py
python3 -B experiments/build7/packets/pio/check.py
~~~

The [quick review kit](../../../docs/current-release.md) runs the same checks offline. Each linked directory above explains how to regenerate the observations, including any additional tools required.
