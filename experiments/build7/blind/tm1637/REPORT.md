# TM1637 display writes at 100 kHz

One 52-word program on engine 0 received five transactions in 855 µs.
After the controller sent a command for fixed-address writes, it wrote
three segment patterns to the first digit. Between the first and second
writes it tried a key read. The target left DIO released for that command
and accepted the next write without a reset, reload or rearm.

| Wire bytes in order (hex) | Ninth clocks | Diagnostic after STOP |
|---|---|---|
| 44 | ACK | None |
| C0 ED | ACK, ACK | ED |
| 42 | No ACK | None |
| C0 C6 | ACK, ACK | C6 |
| C0 12 | ACK, ACK | 12 |

The controller sent each byte least significant bit first. ED and C6 came
from the beacon. The third pattern inverts ED to exercise the opposite
level on every segment. No pattern appears as an operand in the firmware.
UIO0 carries CLK. The target pulls UIO1 (DIO) low only during ACK. After
STOP the target shifts the received byte out on UIO2, least significant
bit first, with eight rising strobes on UIO3. This local diagnostic
allows a separate decoder to compare the target's observation with
the wire data.

The controller released DIO 200 ns after the eighth falling clock edge.
The target enabled its low driver 410–470 ns after that edge, held DIO low
across the ninth rising edge and released it 70 ns after the ninth falling
edge. A half-cycle lasted 5 µs. The controller waited 1 µs after the ninth
falling edge before driving the next bit or setting up STOP.

The initial RTL and routed-gate runs matched. The shared trial runner
repeated both and checked 274 identical pin records, including enables.
The decoder rejected a copy with the first ACK removed. There were no
failed firmware or simulation attempts.

Scope follows the [Titan Micro TM1637 V2.4 data sheet, pages 3–5](https://www.komputer.de/wordpress/wp-content/uploads/2020/05/TM1637-TitanMicro.pdf#page=3).
The target recognizes 44 and C0 directly. It assumes a fixed-address
write sequence and accepts one segment byte per C0 transaction. It does
not enforce prior mode selection or implement a display array, LED
drive or key scanning. Withholding ACK on 42 is a fixture policy. These
are digital functional simulations without propagation delays or pad
models.
