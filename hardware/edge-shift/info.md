## How it works

This 8×4 Buscraft build has two 128-word engines and a 40 MHz clock target. Firmware can prepare a transmit byte, then execute EDGE_SHIFT to drive its least significant bit on a chosen synchronized clock edge. The instruction shifts once after observing the opposite level followed by the requested level. Pin output enables and route ownership remain under the usual direction and routing controls.

## How to test

Use the configurable eight-pin board profile with the board controller's UIO output enable set to zero. Select the intended engine and read its diagnostic registers before replacing its program. Commands 0x20 through 0x25 return magic 0xBCF1, loader ABI 0x0100, ISA 3, features 0x003F, 128 words and build 4. Feature bit 0x0020 identifies EDGE_SHIFT. The chip reports the same identity from either engine. The controller supplies and verifies the operating clock separately.

To use EDGE_SHIFT, configure a read-only source pin and a writable destination. Set direction and load the transmit register, then arm the instruction while the source is at the opposite level. A held active level cannot consume a bit. The engine's watchdog and STOP remain effective while it waits.

## External hardware

The protocol pins depend on the loaded program. The HX711 digital demonstration uses UIO0 for the reader's clock and UIO1 for the response. The host loader occupies the eight dedicated input and output pins.
