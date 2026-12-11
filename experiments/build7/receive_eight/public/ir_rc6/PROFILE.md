# RC-6 mode 0 infrared receiver

Pad 0 is the demodulated active-low IR input, held high when idle. Use pad 3 for the common diagnostic UART. Pins 1 and 2 are unused. The 50 MHz chip receives a digital envelope at twenty times the nominal rate. One chip cycle is 20 ns and one accelerated half-symbol T is exactly 1,111 cycles.

The leader is low for 6T and high for 2T. Data starts at its end with a one start bit, three zero mode bits, a zero toggle, address 12h (hexadecimal), and an eight-bit command. Address and command arrive most significant bit first. A one is low then high, and a zero is high then low. Each half lasts T except for the toggle, where each half lasts 2T. The input returns to high idle after the command. Adjacent identical levels merge on the physical wire. Some symbol boundaries therefore have no edge.

Report the command exactly once after the complete last bit, 52T after the falling edge at the start of the leader. Each case occupies 75,000 cycles. A report may start up to 1,250 cycles beyond this interval. Cases have 2,000 cycles of quiet between them. A truncated request consists only of the leader followed by high idle. It receives no report. Accept the subsequent valid command without a reset.
