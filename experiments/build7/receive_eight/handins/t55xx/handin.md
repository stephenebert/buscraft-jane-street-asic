# ATA5577C firmware

The 179-word image decodes pin 0 in a powered, password-free page 0 session. It accepts direct reads of blocks 2–6 and returns the selected block number XOR 0xA5 as a zero-extended, MSB-first Manchester word. If the command stops after the three-bit prefix 100, it returns the all-zero block 1 word. It releases pin 1 after one word or when a new start gap interrupts the reply, then remains running to receive the next command. Pins 0, 2 and 3 stay inputs.

The decoder uses fixed thresholds for the supplied field timing. Its malformed-frame behavior covers the specified three-bit truncation and does not validate every pulse width. Repeated reads, other opcodes, other blocks, passwords, EEPROM writes and analog RF behavior are outside this implementation.

The public Python model produced 0x000000A0, 0x000000A1, 0x00000000 and 0x000000A3 in order, with acquisition about 88 field clocks after each final gap. I checked the middle six eighths of every Manchester half, pin ownership and downlink quiescence. A separate local model trace exercised all five addresses, consecutive truncations and a new start gap during an active reply. RTL and hardware were not tested.
