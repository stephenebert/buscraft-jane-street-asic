# Build 7 application trial

Frozen scope before implementation. Compare the E64 two-engine 8N2 read
exercise with one Build 7 engine using two pads, RX 0 and TX 1. Upload
once through the public port, read the program back, arm once and leave
the loader idle. Repeat with the 40 and 50 MHz RTL clocks. The peer runs
at 19,200 baud. The clock change is a simulation setting.

Retain the original nine requests in order. Require five correct replies
for unit 11 (hex), function 03, one register at 0120 or 0121, and four
quiet windows for bad CRC, unsupported 0122, missing trailer and an extra
zero preserving the CRC residue. Follow each rejection with a valid read.
Recheck the formerly silent 4.75 us gap before the trailer. Compare with
a deliberately excessive 22-bit gap followed by a nominal request.

Add register 0123 as a live incrementing word starting from 00FE. The
first valid read must return 00FF. A bad CRC must stay silent and leave
the counter unchanged. The next valid read must return 0100, and another
valid read must return 0101. Compute both request and reply CRC in the
engine and transmit fresh values. Check reply starts between 3.5 and 10
character times after a valid request, payloads and CRCs, two stop bits,
idle TX during rejects, absence of any other driven pins and final running
state. Decode both directions from the captured changes alone, including
an independently generated expected CRC and a deliberate capture mutation.

This bounds one implementation, one register per read and selected sender
timings. Silence replaces exceptions. No claims about full Modbus, RS-485,
board behavior or a higher physically realizable clock follow from RTL.
