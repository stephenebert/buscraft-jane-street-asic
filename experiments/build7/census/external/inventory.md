# External decoder inventory

49 of 60 raw logic decoders are candidates on eight pads. Eligibility is a pin-count screen. It does not establish working firmware, timing, or even a useful decode for a particular trace.

The first channel column follows the decoder's declared inputs. The second adds runtime alternatives. In the parallel mode of ieee488 the decoder checks for all eight data bits, DAV and ATN. Its other mode reads the same serial IEC bus listed separately. The gpib decoder requires all 16 lines. Optional channels and decoder hashes are in [inventory.json](inventory.json).

| Decoder | Required by declaration | Also supply one of | Screen |
|---|---|---|---|
| `ac97` | sync, clk | out or in | eligible |
| `am230x` | sda | — | eligible |
| `aud` | audck, naudsync, audata3, audata2, audata1, audata0 | — | eligible |
| `avr_pdi` | reset, data | — | eligible |
| `can` | can_rx | — | eligible |
| `cec` | cec | — | eligible |
| `counter` | data | — | measurement or generic bus |
| `dali` | dali | — | eligible |
| `dcf77` | data | — | eligible |
| `dmx512` | dmx | — | eligible |
| `dsi` | dsi | — | eligible |
| `em4100` | data | — | eligible |
| `em4305` | data | — | eligible |
| `flexray` | channel | — | eligible |
| `gpib` | dio1, dio2, dio3, dio4, dio5, dio6, dio7, dio8, eoi, dav, nrfd, ndac, ifc, srq, atn, ren | — | requires 16 pins |
| `graycode` | — | — | measurement or generic bus |
| `guess_bitrate` | data | — | measurement or generic bus |
| `i2c` | scl, sda | — | eligible |
| `i2s` | sck, ws, sd | — | eligible |
| `iec` | data, clk, atn | — | eligible |
| `ieee488` | dio1 | — | parallel requires 10 pins, serial duplicates iec |
| `ir_nec` | ir | — | eligible |
| `ir_rc5` | ir | — | eligible |
| `ir_rc6` | ir | — | eligible |
| `jitter` | clk, sig | — | measurement or generic bus |
| `jtag` | tdi, tdo, tck, tms | — | eligible |
| `lpc` | lframe, lclk, lad0, lad1, lad2, lad3 | — | eligible |
| `maple_bus` | sdcka, sdckb | — | eligible |
| `mcs48` | ale, psen, d0, d1, d2, d3, d4, d5, d6, d7, a8, a9, a10, a11 | — | requires 14 pins |
| `mdio` | mdc, mdio | — | eligible |
| `microwire` | cs, sk, si, so | — | eligible |
| `miller` | data | — | eligible |
| `morse` | data | — | eligible |
| `onewire_link` | owr | — | eligible |
| `ook` | data | — | eligible |
| `parallel` | — | — | measurement or generic bus |
| `ps2` | clk, data | — | eligible |
| `pwm` | data | — | eligible |
| `qi` | qi | — | eligible |
| `rc_encode` | data | — | eligible |
| `rgb_led_ws281x` | din | — | eligible |
| `sda2506` | clk, d, ce | — | eligible |
| `sdcard_sd` | cmd, clk | — | eligible |
| `seven_segment` | a, b, c, d, e, f, g | — | eligible |
| `signature` | start, stop, clk, data | — | measurement or generic bus |
| `spdif` | data | — | eligible |
| `spi` | clk | miso or mosi | eligible |
| `st7735` | cs, clk, mosi, dc | — | eligible |
| `stepper_motor` | step, dir | — | eligible |
| `swd` | swclk, swdio | — | eligible |
| `swim` | swim | — | eligible |
| `t55xx` | data | — | eligible |
| `tdm_audio` | clock, frame, data | — | eligible |
| `timing` | data | — | measurement or generic bus |
| `tlc5620` | clk, data | — | eligible |
| `uart` | — | rx or tx | eligible |
| `usb_power_delivery` | cc1 | — | eligible |
| `usb_signalling` | dp, dm | — | eligible |
| `wiegand` | d0, d1 | — | eligible |
| `z80` | d0, d1, d2, d3, d4, d5, d6, d7, m1, rd, wr | — | requires 11 pins |
