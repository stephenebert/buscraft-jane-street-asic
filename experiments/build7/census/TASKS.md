# What did each program send?

Each link in the first column opens the exact submitted generator. Its opening comment describes the signaling rate, pins, precomputation and limits. The last column opens the full model recordings and outside annotations. The factor expands captured times **before** decoding. A value of 1 leaves them unchanged. The two input bytes appear in hexadecimal. Some roles use a subset of their bits or a specified transformation. See the [registered tasks](roles.tsv) and [returning roles](returning.tsv).

## First submissions in draw order

| Program | Task | Bytes | Words | Factor | Result |
|---|---|---|---:|---:|---|
| [avr_pdi](avr_pdi.py) | Send a legal PDI STCS data value x or equivalent decoded data byte, with framing and parity. | `67 DE` | 106 | 1 | [2/2](../../../results/build7/census/tasks/avr_pdi/) |
| [usb_signalling](usb_signalling.py) | Send a low-speed USB data packet containing x with SYNC, PID, bit stuffing, CRC16 and EOP. | `9B CC` | 122 | 1 | [2/2](../../../results/build7/census/tasks/usb_signalling/) |
| [dmx512](dmx512.py) | Send a break, mark, null start code, slot x and a following slot. | `B7 64` | 72 | 1 | [2/2](../../../results/build7/census/tasks/dmx512/) |
| [spdif](spdif.py) | Send a biphase-mark audio subframe containing x as a sample byte with preamble and parity. Provide synchronization. | `BF E6` | 424 | 1 | [2/2](../../../results/build7/census/tasks/spdif/) |
| [am230x](am230x.py) | Show one host start and one AM230x response with x in humidity low byte, correct sum. Composite single-wire trace. | `41 70` | 358 | 4 | [2/2](../../../results/build7/census/tasks/am230x/) |
| [ir_rc6](ir_rc6.py) | Send demodulated RC6 mode 0 with command x and a double-width trailer bit. | `36 8F` | 190 | 20 | [2/2](../../../results/build7/census/tasks/ir_rc6/) |
| [qi](qi.py) | Send a Qi packet containing x, with parity, checksum and preamble. | `07 49` | 282 | 20 | [2/2](../../../results/build7/census/tasks/qi/) |
| [rc_encode](rc_encode.py) | Send a complete 12-symbol encoded remote message containing the eight bits of x as binary trits. | `F5 F9` | 218 | 20 | [2/2](../../../results/build7/census/tasks/rc_encode/) |
| [pwm](pwm.py) | Show three or more periods with high duty (20 + x modulo 61) percent. | `43 FC` | 20 | 1 | [2/2](../../../results/build7/census/tasks/pwm/) |
| [ac97](ac97.py) | Send a TAG and at least one valid PCM slot carrying x in its upper byte, repeat. Report the chosen bit clock. | `EC 08` | 460 | 1 | [2/2](../../../results/build7/census/tasks/ac97/) |
| [st7735](st7735.py) | Emit a display command and a data byte x such as pixel data after RAMWR. | `8F 82` | 88 | 1 | [2/2](../../../results/build7/census/tasks/st7735/) |
| [sda2506](sda2506.py) | Send an SDA2506 operation with x as a data byte or address field. | `93 98` | 104 | 1 | [2/2](../../../results/build7/census/tasks/sda2506/) |
| [dali](dali.py) | Send a forward frame with x in its second byte, including a stop interval. | `B8 AA` | 140 | 10 | [2/2](../../../results/build7/census/tasks/dali/) |
| [ir_nec](ir_nec.py) | Send a demodulated NEC command x with inverse bytes and lead-in. | `42 6F` | 330 | 40 | [2/2](../../../results/build7/census/tasks/ir_nec/) |
| [microwire](microwire.py) | Send a complete command/data transaction with x in the data. A composite exchange is permitted. | `5F 68` | 114 | 1 | [2/2](../../../results/build7/census/tasks/microwire/) |
| [ir_rc5](ir_rc5.py) | Send demodulated RC5, command x modulo 64, with start, toggle and address. | `C0 BB` | 124 | 25 | [2/2](../../../results/build7/census/tasks/ir_rc5/) |
| [maple_bus](maple_bus.py) | Send a Maple packet including x as a data byte and a correct checksum. | `56 ED` | 478 | 1 | [2/2](../../../results/build7/census/tasks/maple_bus/) |
| [tlc5620](tlc5620.py) | Send a DAC-address and range bit plus an eight-bit code x and a load pulse. | `D8 77` | 60 | 1 | [2/2](../../../results/build7/census/tasks/tlc5620/) |
| [rgb_led_ws281x](rgb_led_ws281x.py) | Send a GRB pixel with green x and a latch gap. Include extra synchronization as needed. | `AD C2` | 202 | 1 | [2/2](../../../results/build7/census/tasks/rgb_led_ws281x/) |
| [i2s](i2s.py) | Emit stereo samples with x as one byte of the left channel, plus enough clocks for decoding. | `F3 2A` | 278 | 1 | [2/2](../../../results/build7/census/tasks/i2s/) |
| [swim](swim.py) | Emit a SWIM sequence containing x as data, with synchronization, parity and ACK as applicable. | `AB 7E` | 297 | 1 | [2/2](../../../results/build7/census/tasks/swim/) |
| [flexray](flexray.py) | Send one base frame containing x, including valid header and frame checksums, at a decoder-supported rate. | `8D 93` | 194 | 1 | [2/2](../../../results/build7/census/tasks/flexray/) |
| [usb_power_delivery](usb_power_delivery.py) | Emit a BMC-coded USB PD message with x in a data object, including framing and CRC32. | `E2 23` | 490 | 1 | [2/2](../../../results/build7/census/tasks/usb_power_delivery/) |
| [stepper_motor](stepper_motor.py) | Generate 3 + x modulo 8 rising steps in one direction and a direction change with two trailing steps. | `53 B4` | 82 | 1 | [2/2](../../../results/build7/census/tasks/stepper_motor/) |
| [em4305](em4305.py) | Emit an EM4305 command and data or address field containing x or its low nibble, including required parity. | `75 72` | 329 | 10 | [2/2](../../../results/build7/census/tasks/em4305/) |
| [cec](cec.py) | Broadcast a CEC header, opcode and operand x. Include EOM and broadcast ACK slots. | `EC 3B` | 258 | 40 | [2/2](../../../results/build7/census/tasks/cec/) |
| [sdcard_sd](sdcard_sd.py) | Emit a native SD command carrying x in its argument, correct CRC7 and end bit. No response required. | `5F EE` | 458 | 1 | [2/2](../../../results/build7/census/tasks/sdcard_sd/) |
| [em4100](em4100.py) | Send a complete ID containing x with header, row/column parity and stop, repeat for synchronization. | `01 DF` | 376 | 20 | [2/2](../../../results/build7/census/tasks/em4100/) |
| [tdm_audio](tdm_audio.py) | Send a multichannel audio frame containing x in a sample. Repeat to delimit slots. | `96 13` | 186 | 1 | [2/2](../../../results/build7/census/tasks/tdm_audio/) |
| [ook](ook.py) | Send x in a delimited OOK transmission with a preamble and declare the symbol convention. | `90 21` | 134 | 1 | [2/2](../../../results/build7/census/tasks/ook/) |

## Undrawn tasks

| Program | Task | Bytes | Words | Factor | Result |
|---|---|---|---:|---:|---|
| [iec](iec.py) | Send a serial IEC byte x including the listener transitions. This is a composite trace. | `E9 74` | 72 | 2 | [2/2](../../../results/build7/census/tasks/iec/) |
| [dsi](dsi.py) | Send a biphase lighting value x with start and idle. | `80 7E` | 118 | 10 | [2/2](../../../results/build7/census/tasks/dsi/) |
| [morse](morse.py) | Send one decimal Morse numeral x modulo 10 including termination. Choose a short unit and declare it. | `48 EA` | 50 | 1 | [2/2](../../../results/build7/census/tasks/morse/) |
| [t55xx](t55xx.py) | Send one standard write command carrying x within the data field. No tag needed. | `A0 31` | 376 | 10 | [2/2](../../../results/build7/census/tasks/t55xx/) |
| [miller](miller.py) | Send x as eight Miller-encoded bits, with explicit leading and trailing symbols to delimit it. | `A5 CA` | 34 | 1 | [2/2](../../../results/build7/census/tasks/miller/) |

## Prior work checked again

| Program | Task | Bytes | Words | Factor | Result |
|---|---|---|---:|---:|---|
| [can](can.py) | Classical 11-bit frame carrying x, CRC, ACK and EOF | `95 2C` | 114 | 1 | [2/2](../../../results/build7/census/tasks/can/) |
| [i2c](i2c.py) | Write x after an address and ACK both bytes, STOP | `25 56` | 240 | 1 | [2/2](../../../results/build7/census/tasks/i2c/) |
| [jtag](jtag.py) | Shift x on TDI in Shift-DR and update | `DD F7` | 170 | 1 | [2/2](../../../results/build7/census/tasks/jtag/) |
| [mdio](mdio.py) | Clause 22 write with data x | `D1 C6` | 170 | 1 | [2/2](../../../results/build7/census/tasks/mdio/) |
| [onewire_link](onewire_link.py) | Reset, presence, then 8 slots carrying x | `02 47` | 112 | 1 | [2/2](../../../results/build7/census/tasks/onewire_link/) |
| [ps2](ps2.py) | Send x with odd parity and stop | `75 59` | 152 | 1 | [2/2](../../../results/build7/census/tasks/ps2/) |
| [spi](spi.py) | One MOSI byte x under CS | `17 0A` | 36 | 1 | [2/2](../../../results/build7/census/tasks/spi/) |
| [swd](swd.py) | DP register write with x as low data byte, parity and ACK | `83 92` | 224 | 1 | [2/2](../../../results/build7/census/tasks/swd/) |
| [uart](uart.py) | 8N1 x 115200 baud | `1A 9E` | 28 | 1 | [2/2](../../../results/build7/census/tasks/uart/) |
| [wiegand](wiegand.py) | 26 bit Wiegand with x as low ID byte and parity | `77 9C` | 270 | 10 | [2/2](../../../results/build7/census/tasks/wiegand/) |

The remaining four examples are separate. [AUD, LPC and seven-segment](wide/README.md) used two engines. [DCF77](dcf77.py) sent two preset times with a 100,000× expansion. See [the captured minutes](../../../results/build7/census/clock/).
