# Fast-mode register read on the existing chip

Use the frozen 50 MHz Build 7 inputs and production assembler. No hardware edits.
Run one image on one engine against the same open-drain peripheral as the earlier
98.81 kHz study. Accept a write to 48 (hex), pointer 12, repeated START, read from
48, ACK two bytes, NACK the third, STOP. Recover 69 A3 5C through the loader,
then 00 FF 87 when only target data changes. Repeat with a stretch on the first
returned bit. Reject each of the three target ACKs in separate trials. Require
STOP, released pins and a fault on every rejection. Compare RTL with functional
hosted gates byte for byte, check program readback, decode both drives, check
a third-party decoder, and replay a normal transaction with propagation delays.

Target 125 clocks per ordinary bit (2,500 ns), never faster. Separate the
repeated START and the deliberately stretched interval. Check the digital
Fast-mode bounds in NXP UM10204 rev. 7.0 table 11. Record exceptions and
differences, including sub-cycle deviations at delayed gates. An ideal digital
pull-up cannot measure electrical rise or fall times. A failed boundary stays
in the record if a more conservative firmware variant is needed.

## Follow-up after the first RTL run

The first 166-word image gave a 2,497 ns interval immediately after a
stretched clock. Keep that result. Try a fixed one-clock guard and a second
repair that extends the high phase only when synchronized SCL remains low.
Check both against the original timing limits. Sweep the release phase over
one 20 ns engine clock on RTL, including a coincident edge for diagnosis.
