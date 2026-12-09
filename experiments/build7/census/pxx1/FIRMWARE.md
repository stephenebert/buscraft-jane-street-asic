# How one engine sends a PXX1 pulse frame

The same 445-word program accepts a new 16-byte body for each frame. It computes
the checksum, inserts the flags and stuffed zeros, and generates every pulse.
The external peer supplies packed bytes, including flags and channel fields.
The test covers the pulse transport. Channel scaling and packing, a radio link
and receiver behavior are outside its scope.

## Inputs and timing

One START arms engine 0. Pad 0 idles high. Pad 1 carries each byte most
significant bit first, sampled on rising edges of pad 2 at 1 MHz. The first
edge is 20 µs into the recording. Pad 3 is an output read back through its own
pad input. It exposes intermediate values and must be free of external drivers.
The program uses shared SRAM words 0 through 22 for its queue and scratch data.

The peer begins each 128-bit input block 9 ms after the previous one. The
firmware waits for input between frames, so the peer sets the cadence. It
cannot accept a second block during transmission. An interrupted input block
leaves the engine waiting for the remaining clocks. The input interface has
no timeout, length field or automatic resynchronization.

## Checksum

The PXX1 byte step uses the high byte of the running checksum XOR the incoming
byte as a table index. The table is linear over XOR. Each set bit in the
index selects one of eight 16-bit constants. The assembler derives these
constants from the reflected polynomial 0x8408. It sees no payload.

At run time W holds the prior checksum. The program shifts the index through
pad 3 twice. The first pass XORs selected high-byte constants into the prior
low byte. The second XORs selected low-byte constants into zero. Equal-length
branches keep the delay to the opening flag independent of the body. Sixteen
rotations of the fixed-address queue restore the original bytes. The program
appends the two computed bytes in high-first order.
[OpenTX PXX1 checksum and framing](https://github.com/opentx/opentx/blob/2.3/radio/src/pulses/pxx1.h)

## Pulse generation and development checks

Each bit starts with 400 clocks low. Zero adds 400 high clocks and one adds
800. After five consecutive ones in the body or checksum, the program sends
an extra zero. The two 0x7E delimiters bypass stuffing. Engine 0 has one SRAM
slot every four clocks. Aligning the opening flag to a store anchors subsequent
slots because both symbol lengths are multiples of four clocks.
[OpenTX PWM transport](https://github.com/opentx/opentx/blob/2.3/radio/src/pulses/pxx.h)

An initial RTL test with input 01 through 10 hexadecimal produced the correct
A062 checksum, but one path reached the rising edge a clock early and a byte
boundary could shorten a symbol by 80 ns. Increasing the ordinary one-bit
wait operand from 381 to 382 aligned it with the fixed memory schedule.

In the corrected functional RTL series, the four distinct bodies yielded
0000, 21A3, 0D76 and FC87, with 0, 0, 2 and 26 stuffed zeros respectively.
The first body then repeated. The five starts were 9 ms apart and every
measurable symbol period was exactly 16 or 24 µs. DSView decoded four complete
frames plus the repeat through its CRC. Its decoder needs another falling edge
to classify the last delimiter bit. The capture ends at idle. These timing
figures assume zero propagation delay.
