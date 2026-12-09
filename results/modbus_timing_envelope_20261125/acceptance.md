# E64 timing envelope on frozen Buscraft

Declared before implementing this sweep. Use the existing 40 MHz 8×4 RTL
from 7618e9259abf21a20e74d1504e342b2a3f5e75df and final Tiny Tapeout
run 45102735164 functional netlist
c317725c4ce3e4a1f6edc17c7be701c05ed2a07f5564078b03c6fd2144cc5680.
Use the same existing persistent simulator fixture, checked cell models and
reset alias, pin ownership and armed E64 images. The two images use 85 and 128
words, with SHA-256 values
56049761eccc4ccde3b986ea2aca5f239f7a3cb2d4f1607d24334e3c6edcdc5d and
bdd605cf258e361f261b1568ed2167df846cdf57b77a255004aadefce8bd7d10.

Apply the existing narrow RTU profile from E64/E65, one holding register
read of address 0x0120 at unit 0x11, function 03, 8N2. Nominal input and
output periods are 2,083 core clocks per bit. First run a nominal read at
0x0120 and a nominal cross-check at 0x0121. Then vary one sender variable
at a time, keeping CRC valid and using the same request in all swept cases.

- Faster contiguous UART. Sender clocks per bit, in order away from
  nominal, 2082, 2081, 2080, 2073, 2069, 2068, 2067, 2066, 2065, 2062.
- Slower contiguous UART. Sender clocks per bit, in order away from
  nominal, 2084, 2085, 2086, 2087, 2093, 2104.
- Gap. At nominal bit period insert exactly one idle gap after the sixth
  byte's stop bits and before the first CRC byte. Gap lengths in clocks,
  80, 160, 190, 198, 200, 202, 204, 206, 210, 220, 400 and 45,826.
  The final point is two nominal 11-bit characters and is a frame-break
  negative control.

Put four nominal character times of quiet at the start of every window and
observe 19 nominal character times after the sender's last stop bit.
An independent receiver uses each declared sender period when decoding RX
from the capture. Decode TX at the unchanged nominal period. Verify every
requested byte and its live CRC from actual RX, exact start times across the
one inserted gap, the checksum engine verdict, output ownership and raw TX.
Record the send and reply data, frame delays, TX errors and case status.

A reply pass requires the exact 7-byte E64 reply with matching CRC, correct
start and two stop bits, and one fresh positive checksum verdict after the
request and before TX. The reply begins at least 3.5 sender character times
after request end and by ten nominal character times. Adjacent reply
characters remain separated by less than 1.5 nominal character times.
For TX silence, distinguish whether the CRC engine raised its verdict.
Malformed TX, wrong data or other active TX is a separate failure outcome.
The two-character gap control must remain silent. After each swept case
without a passing reply, issue an unchanged nominal follow-up at 0x0120
in the same armed session and require a correct reply. Terminate and
preserve evidence if nominal traffic or recovery fails.

Run the complete grid once on RTL. For each sweep axis, find the first
point away from nominal without a passing reply and the adjacent previously
passing point in that tested order. If all cases pass, retain the furthest
passing point as a tested floor. Replay the selected points, with nominal
controls and explicit recovery after each boundary failure, in one fresh
persistent session on each model. Both replay models receive exactly the
same endpoint schedules. Require identical raw pin files and outcome
agreement with primary RTL. Unselected points are reported as RTL-only.
One grid and one bounded replay exhaust experiment scope.

The [Modbus serial guide, section 2.5.1](https://www.modbus.org/file/secure/modbusoverserial.pdf)
defines the RTU character stream and inter-frame guard. This test measures
the discrete 19,200 profile with source-clock offsets and one chosen gap
location in a digital fixture. There is no physical clock tolerance,
metastability, arbitrary gaps, RS-485 transceiver, SDF, maximum-performance
or full conformance claim. The sweep peer generates bytes directly and
does not claim additional live Linux client cases.
