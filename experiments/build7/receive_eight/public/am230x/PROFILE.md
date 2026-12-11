# AM230x humidity reader

Receive the composite host-and-sensor waveform on logical pad 0. The external peer owns this line throughout and holds it high when idle. Use pad 3 for the diagnostic UART in the common instructions. Pins 1 and 2 are unused. The chip runs at 50 MHz. One cycle is 20 ns. This is a digital receiver at four times the nominal AM230x wire speed.

| Portion | Incoming signal in chip cycles |
| --- | --- |
| Host start | Low 15,000, high 375 |
| Sensor response | Low 1,000, high 1,000 |
| Each data bit | Low 625, high 350 for zero or 875 for one |
| End | Low 625, then high idle |

Receive five bytes, most significant bit first in each. The first four are 01h, the varying humidity low byte, 00h and E1h. The fifth is the low eight bits of their sum. Validate all 40 bits and the checksum. Send the humidity low byte exactly once. The report may start on or after the falling edge ending the checksum's final high. Each case occupies 73,500 cycles. The latest allowed report start is 1,250 cycles after that interval. Consecutive cases have another 2,000 cycles of quiet between them.

The incomplete case contains the host's full low start followed by high idle. The sensor never begins its response. Stay silent and accept the next complete transaction without a reset. The initial phase varies. The two signal sources are represented by the external peer on the same line. This task checks reception and a diagnostic answer.
