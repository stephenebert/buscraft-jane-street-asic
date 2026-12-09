# Functional gate replay on the 40 MHz two-engine SRAM design

Both engines ran the archived images through the public loader at 40 MHz. 70 of 70 cases met their declared decoder verdicts, including 38 nominal cases and 32 deliberate fault controls. 70 of 70 digital pin captures matched the original frozen 8×4 capture byte for byte.

Final logical netlist SHA-256 `992dd80c7b8d66cc4a1c4513c858c0a2f91a613fb0bf03e1e7a0276a458f2fb8`. Run identifier `47580951758`. This netlist came from the private hosted Tiny Tapeout workflow.

| Profile | Words | Nominal / deliberate fault cases | Matched verdicts | Captures identical to frozen | Scope |
| --- | ---: | ---: | ---: | ---: | --- |
| WS2812B | 106 | 2 / 2 | 4/4 | 4/4 | One 24-bit GRB pixel and reset. The decoder rejects a short high pulse. |
| MIDI | 59 | 2 / 2 | 4/4 | 4/4 | Channel 1 Note On and Note Off at 31.25 kbaud, with a status byte inserted into a data field as the control. |
| DMX512-A | 109 | 2 / 2 | 4/4 | 4/4 | Two digital 250 kbit/s packets with four slots. The control shortens the mark after break. |
| Manchester encoding | 71 | 2 / 2 | 4/4 | 4/4 | One 16-bit line-coded word. The control removes a mid-bit transition. |
| SPI modes 0–3 | 66 | 8 / 8 | 16/16 | 16/16 | One full-duplex byte per mode, synthetic MISO and public RX readback. A shortened half-clock is checked in each mode. |
| 1-Wire Read ROM | 57 | 2 / 2 | 4/4 | 4/4 | Synthetic presence and an eight-byte ROM with last-byte readback. The external decoder checks the ROM CRC. |
| SWD DPIDR | 26 | 2 / 2 | 4/4 | 4/4 | One read against a synthetic debug port already in SWD mode. The peer supplies an OK ACK and either correct or wrong parity. |
| NEC infrared envelope | 113 | 2 / 2 | 4/4 | 4/4 | One address and command with complements. The control corrupts a complement. The waveform omits the optical carrier and repeats. |
| USB low-speed DATA0 | 49, 51 | 2 / 2 | 4/4 | 4/4 | One preloaded NRZI data packet with stuffing, CRC-16 and EOP. The control changes the CRC. Enumeration and host-token response are outside the fixture. |
| Classical CAN | 52 | 2 / 2 | 4/4 | 4/4 | One 11-bit-ID, one-byte frame with stuffing and CRC-15. The control changes the CRC. The sender samples a recessive ACK slot. Arbitration, active peer acknowledgement and retransmission are outside the fixture. |
| PPP HDLC-like framing | 93 | 4 / 2 | 6/6 | 6/6 | Two bit-synchronous frames at 100 kbit/s on data and clock pins, plus a changed FCS. No IP parsing. |
| CRSF device ping | 61, 65, 69 | 4 / 2 | 6/6 | 6/6 | Two extended device-ping destination/address pairs, plus a changed CRC. |
| DShot150 | 69 | 4 / 2 | 6/6 | 6/6 | Throttle values 48 and 321 plus a changed checksum, with telemetry off. |

The historical beacon selected PPP framing, CRSF ping and DShot150 before their original implementation. This replay uses that draw and its archived firmware. The other ten profiles include one encoding and four SPI modes counted together. The decoders inspect pin changes. Several fault controls rely on a cooperating synthetic peer or an external decoder.

These are functional simulations without SDF or pad models. The four NEC cases kept their 75 ms simulated horizon with a longer wall-clock allowance. Each simulator build changes the DUT module name in its archived bench and supplies the foundry SRAM and standard-cell models. The digital observations cover only the operations listed above.

[Run the offline pin decoders](current-release.md).
