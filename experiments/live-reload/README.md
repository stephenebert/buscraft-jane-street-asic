# Would a reload interrupt the other three engines?

I started replacing engine 0’s I²C program while engine 2 was partway through an SPI reply. Engine 1 kept toggling a pin and engine 3 kept sending bytes over UART. I ran the same traffic again and left engine 0 alone. I wanted to know if even one edge had moved.

![The SPI reply and UART byte span the start of the reload. The mismatch trace stays low for all 1,000 clocks.](reload.svg)

At 586.2 µs the I²C host sent STOP. Five microseconds later I sent the loader’s STOP command to engine 0. The dashes show when the SPI target released its pin. The [plot](waveform.py) shows 20 µs from the first RTL run. The bottom trace goes high if any level or output enable on pins 2–7 differs from the run without a reload.

**The other six pins and their output enables matched the control at every clock in all 64 runs.** The RTL and functional gate recordings agreed on all eight pins, including the two that switched from I²C to Modbus. I also checked [what happened between clocks](timing/) at three delay corners.

## Check the recordings

Run these at the repository root with Python 3.11 or later. They use the standard library. The third checks the saved proof result and the files it covers. To run the actual solver see [the proof](formal/).

~~~sh
python3 -B experiments/live-reload/check.py
python3 -B experiments/live-reload/timing/verify.py
python3 -B experiments/live-reload/formal/run.py
~~~

[check.py](check.py) reads the [saved pad samples and loader logs](captures.zip). Each binary file has two bytes per rising edge, resolved levels then output enables, with bit 0 corresponding to pin 0. The checker decodes the control’s SPI and UART traffic, checks every other run against those pins and decodes both protocols on pins 0 and 1. It rejects a marker edge shifted by one clock, an enable flip with no level change, a duplicated start and a wrong final word.

## Why the other engines kept their timing

Each engine owns its instruction memory. Each gets its turn at data SRAM every fourth clock, even when engine 0 is stopped. I kept all routes fixed and used the loader only on engine 0. The other three never sample pins 0 or 1. The bridge uses words 257 and 511. Both programs I loaded into engine 0 use only addresses in the range 0–11.

I checked [one inductive step](formal/) for each choice of engine to reload. Start from the same active chip state with synchronous memories. Keep the routes fixed, give the other engines the same pin inputs and leave the words they read alone. Under those conditions the other three engines stay in the same state in both runs, clock for clock. Their output values and enables agree outside the chosen engine’s pins.

**What breaks that argument?** I changed instruction 6 of the UART program in both runs from `4D01` to `4C08`. Now it loads word 8 in place of the bridge data word. The first 89 transfers still agreed. On transfer 90 UART sent `BA` in the reload run and `52` in the control. The first differing sample was 143,129, counting from zero. Both RTL and gates showed it. The UART frame times still matched. The data had changed.

## What happened on pins 0 and 1

1. I wrote `52` and `D3` to addresses 8 and 9 in the RAM portion of the DS1307 example at 100 kHz.
2. I stopped engine 0, invalidated its program, loaded and read back 290 words, started the Modbus responder and waited 32 clocks. This took 505.04 µs.
3. The first register read returned `52D3`. A write with a bad CRC got no reply. The next read still gave `52D3`. A valid write of `BA17` got the expected echo.
4. I put back the 121-word I²C program in 207.54 µs including readback and restart. The last two I²C reads returned `BA` and `17`.

I used the [two existing images](../../evidence/README.md#twelve-programs) unchanged. Both use the low bytes of SRAM words 8 and 9. Clearing program validity leaves data SRAM alone. The host never copied the register value through the loader. Other programs may lay out their data differently.

## What varied

I moved the start of the first reload within a 1,600-clock SPI period. I chose one offset from each 25-clock interval. The offsets cover all 50 clock positions in a UART bit period and all four memory slots. The return reload follows the last Modbus reply. Its 63 distinct positions in the SPI period fall in just one memory slot. I did not sweep it independently.

| Loader procedure | Clocks at 50 MHz | Whole SPI transfers during the procedure | Whole UART bytes |
|---|---:|---:|---:|
| I²C to Modbus | 25,252 | 15–16 | 30–32 |
| Modbus to I²C | 10,377 | 5–6 | 12–13 |

Each 4.482 ms recording spans 224,100 clocks, 140 SPI transfers, 280 UART bytes and 4,438 marker transitions. The single idle control per model has the same two I²C writes and the same [paced SPI traffic](../../examples/build7/bridge/). The control leaves pins 0 and 1 idle after the writes. The shared-word counterexample has its own control at offset zero.

These are digital simulations. The testbench changes the external connection on an idle bus. Engine 0 stops serving requests while it reloads. The DS1307 example covers four RAM bytes. The Modbus example uses functions 03 and 06 at 500 kbaud, 8N1 with fixed gaps. I did not test electrical switching, continuous traffic on the changed port or full device compliance.

## Run it again

Use Icarus Verilog and a fresh output directory. I used Icarus 14. The first command runs offset zero, its control and the shared-word pair on RTL. The second runs the full sweep on both models using the [physical kit](../../docs/current-release.md#get-the-review-package). Omit `--physical` and its argument for RTL alone. Adjust `--jobs` for your machine.

~~~sh
python3 -B experiments/live-reload/run.py --out build/reload
python3 -B experiments/live-reload/run.py --sweep --jobs 4 --physical /path/to/Buscraft-physical.zip --out build/reload-all
~~~

[run.py](run.py) checks the images, literal memory addresses, routes and, for gates, the kit and netlist hashes. The [bench](pilot.sv) uses the [public loader](../hx711_timing/loader_tasks.vh). It checks every uploaded word before starting engine 0. Each command writes a new `captures.zip` and checks it. The [three-corner replay](timing/) has separate instructions.
