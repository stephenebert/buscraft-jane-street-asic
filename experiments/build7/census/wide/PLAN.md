# Two-engine output checks

This is an unscored extension with known values. Each capture starts two engines
once through the public loader. Pin 0 synchronizes the second engine. Use the
frozen Build 7 models at 50 MHz and the unmodified external decoders. Require
matching raw pin records on RTL and gates, both expected values in order,
rejection with their order swapped and no active host stimulus.

* AUD must produce destination 0x123456A5 and then 0x1234563C via a low-byte
  update in the external AUD decoder.
* LPC must show I/O reads from port 0x03f8 returning 0xa5 and 0x3c, with
  both turnaround releases. Check all 13 rising clocks per read against
  [Intel LPC 1.1, Table 9](https://www.intel.com/content/dam/www/program/design/us/en/documents/low-pin-count-interface-specification.pdf#page=27).
  Use a slow digital composite with both sides preassembled.
* The seven-segment decoder must see 2 then 5, both halves changing on the
  same core cycles without intermediate visible codes.

Only these digital fields and timing are tested. No independent LPC peripheral,
electrical compliance, at-speed LPC, live debugger, LED electronics or SDF.
