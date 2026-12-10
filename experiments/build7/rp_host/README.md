# Booting the loader on an emulated Raspberry Pi Pico

Can the production MicroPython host identify the chip and load all four engines
before a sensor experiment? I booted the official Pico MicroPython v1.20.0
image in RP2040js, once against RTL and again against the hosted functional
gates. In each run the host talked to the live simulator through GPIO.
The [console](../../../results/build7/rp_host/normal-pico.txt) and
[decoded results](../../../results/build7/rp_host/result.json) come from
these two independent boots.

| What the host checked | Result on each chip model |
|---|---|
| Identity | Signature BCF1, ABI 0101, ISA 0007, features 03FF, 512 slots per engine and profile 0701. |
| Rejected route | Engine 1 tried to claim pad 0 while engine 0 owned it. The host saw the loader error and cleared it with STOP. |
| Four verified uploads | 53, 72, 54 and 31 words. The host read back 210 valid words and 1,838 invalid slots, including the upper half of each store. |
| Wrong expected image | Flipping the first expected bit caused verification to fail at address zero. The programmed word stayed intact. |
| Status and shutdown | All four engines were running after the application. The host stopped all four and the testbench checked that the outputs were released. |

The host completed 5,692 commands and 29,916 acknowledged nibble transfers.
All 119,665 GPIO exchanges and 60,550 application samples matched between RTL
and gates. I also repeated both boots with the ACK return wire clamped low.
The chip asserted ACK on the third polling edge. The
[host timed out](../../../results/build7/rp_host/drop-pico.txt) after
16 polls on the first transfer. No application ran in either of these controls.

## What happened on the wires?

I loaded the [existing four programs](../../../examples/build7/bridge/firmware.py)
for a one-shot stale HX711 reading and an SPI-to-UART bridge. The
[pin decoder](../../../examples/build7/bridge/decode.py) saw seven HX711
words. The first B reading (frame 4) was A's 923456 in hexadecimal. The
checker signaled once. Frame 5 returned the correct 61C387. In parallel,
each of 14 incoming SPI bytes received its CRC-8. UART transmitted all 14
byte/checksum pairs. Four SPI reply samples fell within both the alarm and
a UART frame. This reruns the earlier workload with a different host.

## Where the simulation stops

The Pico executes the original [WideLink](../../../demo/asic-bringup/diagnostic_host.py)
and its three supporting modules from a LittleFS image. The [Pico entry
point](pico_main.py) uses the RP2040 SIO registers. GP0–7 drive the eight UI
pins, and GP8–15 sample UO. The [emulator adapter](emulator.cjs) connects to
the [public-port bench](pico_tb.sv) with local named pipes.

GP16 and GP17 request one or two 20 ns clock cycles in the simulator. GP18
triggers the application stimulus. These three pins belong to the fixture.
The simulator pauses between requests, then runs continuously during the
application. The testbench supplies reset, the 50 MHz simulation clock,
HX711 read pulses and SPI transactions. The Pico handles the loader and
status. This tests MicroPython execution, GPIO transactions and program
verification. It leaves the Tiny Tapeout SDK, a physical pin map, independently
running clocks, electrical timing and the board itself untested. The gates
use behavioral SRAM with no propagation delays.

## Check the recordings offline

From the root of [`buscraft-review-50mhz-r2`](../../../docs/current-release.md#check-the-tagged-checkout), use Python 3.11 or later to check the four recordings.

~~~sh
python3 -B -m experiments.build7.rp_host.check
~~~

The [checker](check.py) reconstructs the expected nibble sequence from the
[loader contract](../../../docs/isa.md#loading-a-program) and assembled words
without calling the host. It checks the stored file hashes, decodes the
applications and rejects four altered loader observations plus two altered
application traces. The [results folder](../../../results/build7/rp_host/)
retains one lossless copy of each matching pair with both SHA-256 digests.
Each exchanges row contains the strobe number in decimal, UI in hexadecimal
and ASIC UO in hexadecimal. Strobe 3 is the application interval. In the ACK
control the logged UO is the chip response before the clamp.

## Reproduce the four boots

Use a POSIX system, Python 3.11+, Node.js 18+ and Icarus Verilog. The pinned
dependencies and their SHA-256 digests are in [run.py](run.py). With
[Buscraft-physical.zip](../../../docs/current-release.md) downloaded, use an
empty output directory name.

~~~sh
python3 -m venv build/pico-env
build/pico-env/bin/python -m pip install littlefs-python==0.19.2
build/pico-env/bin/python -B -m experiments.build7.rp_host.run --fetch \
    --physical Buscraft-physical.zip --out build/pico-first
build/pico-env/bin/python -B -m experiments.build7.rp_host.check --fresh build/pico-first
~~~

For a subsequent run, replace `--fetch` with `--cache build/pico-first/runtime`
and use a new output path. No listener, network service or physical board is
needed during simulation. Runtime downloads remain outside the repository.

* [RP2040js](https://github.com/wokwi/rp2040js/tree/a4068f7b65aafd313a9bf41c1256252f7a0df0c6) by Uri Shaked and contributors provides the processor, SIO and USB CDC emulation. The driver follows its MicroPython demo. The npm package is 1.4.3.
* The [Pico B1 boot ROM](https://github.com/raspberrypi/pico-bootrom/tree/00a4a19114195e20fb817bdfbca1165e157eef37) is read as data from the pinned RP2040js demo.
* [MicroPython for Raspberry Pi Pico](https://micropython.org/download/RPI_PICO/) supplies the stock 2023-04-26 UF2. [littlefs-python](https://github.com/jrast/littlefs-python) creates a format 2.0 disk to match this release.
