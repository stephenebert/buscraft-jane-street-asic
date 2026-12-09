# Firmware for the 512-word engines

> These are the original 40 MHz images. The [50 MHz three-bus replay](../build7/buses/README.md) includes the adjusted CAN and LIN firmware.

From the repository root, assemble the three beacon-drawn protocols and the eight-command SMBus capacity example with the production assembler. Python 3 is the only dependency.

```sh
python3 -m examples.sram512.assemble --output build/sram512-examples
```

The command checks the word count and SHA-256 of each image against the firmware used in the recorded gate tests. The HEX files contain one 16-bit instruction per line. Each example runs with a 40 MHz core clock. Load each file at address zero on its designated engine and configure the route shown below before arming it.

| Firmware | Engine and image | Public pins and route | What it does |
| --- | --- | --- | --- |
| [Classical CAN](can_ack.py) | E0 `can-sampler.hex` (284 words), E1 `can-crc.hex` (140) | E0 `0x3A98`, E1 `0xBC21`. UIO0 is the dominant-low bus. UIO1 strobes an unstuffed bit on UIO2. E1 uses UIO4 for CRC feedback and UIO3 for serial scratch and the result. | Samples one-byte, standard-ID data frames at 125 kbit/s. E0 checks stuffing and frame fields, E1 checks CRC-15, and E0 acknowledges a valid frame. The test uses an ideal digital bus. Arbitration, error flags and retransmission are outside this role. |
| [SD in SPI mode](sd_spi.py) | E0 `sd-spi.hex` (217) | Default E0 route `0xBA98`. UIO0 MOSI, UIO1 MISO with pull-up, UIO2 clock, UIO3 active-low select. | Handles idle-state CMD0 and CMD8 on a 400 kHz mode-0 bus. Checks CMD8 CRC7, echoes the live check byte in R7 and returns a CRC error for a corrupted request. Block access and later card initialization are outside this role. |
| [LIN](lin.py) | E0 `lin.hex` (132) | Default E0 route `0xBA98`. UIO0 is the dominant-low bus. | At 19,200 bit/s, checks break, sync and two assigned protected IDs. Returns two bytes and a computed enhanced checksum. The fixture models a digital wire at a fixed baud rate. |
| [SMBus Process Call](smbus.py) | E0 `smbus.hex` (132) | E0 `0xBA90`. UIO0 is SCL and UIO1 is open-drain SDA. | Address `0x2A` accepts eight commands. Each adds a command-specific offset to the incoming low byte modulo 256 and returns the high byte unchanged after a repeated START. This profile omits packet error checking. |

CAN uses both engines. The other examples run with engine 1 parked. The [public-loader walkthrough](../../experiments/sram512/check_loader.py) shows how to exercise the SRAM profile from reset through upload and readback.
