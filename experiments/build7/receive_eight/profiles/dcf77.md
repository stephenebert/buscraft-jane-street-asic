# DCF77 minute receiver

Pad 0 is the active-high demodulated time signal, idle low. Use pad 3 for the common diagnostic UART. Pins 1 and 2 are unused. A nominal second lasts 500 chip cycles, or 10 µs at 50 MHz. The test runs 100,000 times faster than broadcast time.

A zero pulse is high for 50 cycles and a one for 100. Pulses normally begin 500 cycles apart. Each transaction starts with one 50-cycle priming pulse, representing second 58 of the prior minute. Second 59 has no pulse. The next rising edge, 1,000 cycles after the priming rise, is bit 0 of the minute under test. Receive 59 pulses, numbered 0 through 58. The following second 59 is silent. A final 50-cycle pulse starts the next minute, 1,000 cycles after bit 58's rising edge. This closing marker is also the earliest permitted report time. A later case starts afresh with another priming pulse after a longer idle.

| Bit numbers | Contents |
| --- | --- |
| 0 through 20 | Fixed control bits. Bits 18 and 20 are one and the others are zero. |
| 21 through 27, then 28 | Minute and its even parity bit P1 |
| 29 through 34, then 35 | Hour 14 and even parity P2 |
| 36 through 41, 42 through 44, 45 through 49, 50 through 57, then 58 | Day 6, weekday 7, month 12, year 26 and even parity over bits 36 through 58 |

For each BCD field, bit weights in transmission order are 1, 2, 4, 8, 10, 20, 40 and 80, truncated to the field width. Validate the framing and all three parity groups. Report the minute as an ordinary binary number from 0 through 59 exactly once, on or after the closing rising edge. A case occupies 32,000 cycles. The report may start up to 1,250 cycles beyond that interval. The peer leaves 2,000 quiet cycles before the next case. In the invalid minute the peer inverts P1 alone and retains both minute markers, all data and the other two correct parity bits. Suppress its report and recover on the next valid minute.
