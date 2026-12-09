# Low-speed control endpoint on the frozen machine

Before running, retain the 50 MHz hardware, 512 words per engine, assembler,
public loader and hosted gates. The starting point is local ed8b4e4. Use
[USB 2.0](https://www.usb.org/document-library/usb-20-specification), chapters
7 through 9, and the [Linux USB/IP protocol](https://www.kernel.org/doc/html/latest/usb/usbip_protocol.html).
Use an ideal two-wire digital peer with no physical transceiver.

1. Recover SETUP and an eight-byte DATA0 request from the 1.5 Mbit/s wire.
   Test changes of initial phase and payload including stuffed bits. Keep
   sampling under 300 words. Stop on unresolved loss of phase at nominal speed.
2. Validate the packet on chip. Only a valid, addressed setup transaction
   should earn ACK. Require no reply to wrong address, broken CRC5 or CRC16.
   Time the response from SE0 release to the first K. Aim for 2 to 7.5 bit
   times. The reply must reach the wire without host or loader intervention.
3. With the same images on RTL and hosted gates, read the 18 device bytes in
   8/8/2 chunks. Verify toggles, checksums, stuffing, address change and
   configuration. Withhold an ACK and require a repeated packet. Independently
   decode pin traces. Track failures and any narrowed scope.
4. Attempt enumeration using an unmodified guest kernel. Identify anything
   emulated or intercepted by the host adapter. Require Linux to read the
   actual device and configuration descriptors and select configuration 1.
   Replay a successful exchange with slow-corner propagation delays. Report
   separately if only a modeled host works. No compliance or bench claim.

Then check a whole-chip transition against independent equations including
routing, arbitration, synchronization, loader and engine bindings. Keep
memory responses symbolic and distinguish this scope from analog timing,
SRAM correctness, liveness and general correctness of USB firmware.
