# SENT fast-channel transmitter

The first RTL and functional gate runs passed. The public loader read back all 155 words and started one engine once. The two 2 ms recordings matched byte for byte across 62 rows, including drive enables.

| Frame | Payload | CRC sent | CRC calculated from pins | Result | Duration |
|---|---|---|---|---|---|
| 1 | `ED5B90` | 4 | 4 | Accepted | 624 µs |
| 2 | `C65B90` | 3 | 2 | Rejected | 594 µs |
| 3 | `C65B90` | 2 | 2 | Accepted | 591 µs |

UIO0 pulls low or releases to a passive high. UIO3 starts the train. At each sync pulse the engine tests UIO3 to continue, UIO1 to select the payload and UIO2 to invert CRC bit zero. The host changes those controls during the preceding frame. The two payloads use digest byte 1 or 2 followed by bytes 3 and 4. All four pulse sequences, including the fault choices, are assembled in advance. The chip selects a sequence live. It does not compute a CRC for arbitrary input data.

At 50 MHz, 150 clocks give one 3 µs tick. Each frame has a 56-tick sync, zero status, six data nibbles and a CRC. Each nibble takes 12 ticks plus its value. There is no pause between frames. A closing pulse marks the end of the third CRC and releases the wire 15 µs later. Across 27 falling-edge intervals and 28 low pulses the largest absolute error was 0 ns in both functional models. The registered tolerance was 20 ns.

[Microchip DS70005145B](https://ww1.microchip.com/downloads/aemDocuments/documents/OTH/ProductDocuments/ReferenceManuals/70005145b.pdf), §3 and Example 4-1, specifies the pulse format and recommended CRC. The assembler uses the example's table with seed 5 and a trailing zero. The independent decoder divides the seed, six recovered data nibbles and four zero bits by the polynomial `0x1D`. Status is excluded. Moving both edges of the closing pulse one tick later made the third CRC wrong, and the decoder rejected the altered recording on both models.

No firmware or timing correction was needed. The decoder also accepts a separately selected test mode that reverses the expected live choices. The original capture fails that reversed expectation. Scope is limited to digital fast-channel transmission with two stored messages. No slow channel, propagation delays, electrical timing or bench measurements were tested.
