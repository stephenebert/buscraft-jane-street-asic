# Can programmable I/O send the same prepared HX711 word?

Yes. One RP2040 PIO state machine reproduced the expected bit at all **3,750 recorded positions** in the 50 MHz HX711 timing test. That limits what this example establishes about the need for custom silicon. This comparison gives no evidence of a speed advantage for either implementation.

The [ten instructions](hx.pio) repeat a single preloaded FIFO word. GPIO1 receives the reader clock. GPIO0 sends the 24 bits of `AAAAAA` followed by a high bit on pulse 25. No CPU intervention is needed after startup in this model. The test omits channel selection, Linux, stale readings and the independent alarm.

## Check the recordings offline

Run `python3 -B check.py` in this folder. The [checker](check.py) uses only the standard library. It checks the saved records and reports that it skipped fresh emulation.

The [archive](samples.zip) includes the original [HX711 timing record](../../../../results/build7/hx711-sdf.json), the six nominal `out10` files under `build7/`, their paired emulator outputs under `pio/` and a one-bit control in `control.csv`. The timing record fixes the six input hashes. The [original summary](checked.json) identifies the emulator and counts.

Each Buscraft corner contributed two sweeps of 25 frames with 25 pulses per frame. The six files contain four distinct absolute clock schedules. The same PIO model ran on all six. The checker compares both sets of bits against the expected sequence at 100 ns and 390 ns after each edge. On the slow-corner uniform schedule, changing the PIO preload to `AAAAAB` produced exactly 25 mismatches, all on pulse 24.

## Repeat the emulation

From this folder, use a Python 3.11 or newer environment and [rp2040-pio-emulator 0.88.0](https://pypi.org/project/rp2040-pio-emulator/0.88.0/).

~~~sh
python3 -m pip install rp2040-pio-emulator==0.88.0
python3 -B check.py --emulate
~~~

The [replay harness](replay.py) executes the [saved opcodes](hx.hex), checks the low ready level before each frame and compares every OUT instruction and both samples to the archived observations. To check the assembly separately, use `pioasm` from Pico SDK revision `079c6f39023649b154152db30f1d781e884879bc`.

~~~sh
pioasm -o hex hx.pio | diff - hx.hex
~~~

The reader clock is replayed open loop with a 200 ns high interval. The emulator uses 125 MHz and a divider of one. The harness assumes 10 ns of travel each way, three input stages before WAIT sees GPIO1 and one output stage after OUT. See the [RP2040 datasheet, sections 3.5.6.1–3](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf) for the pin mapping and synchronization discussion. These assumptions do not characterize a routed RP2040, board wiring or physical silicon.
