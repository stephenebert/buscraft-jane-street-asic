# Early SPI requests on the routed bridge

The [original mailbox example](../../mailbox/README.md) lost the second
request at one gap and forwarded the wrong byte with a valid CRC at another.
This regression runs the [repaired firmware](../firmware.py) on engines 2
and 3 of the same 50 MHz netlist. Engines 0 and 1 stay stopped.
There is no BUSY wire, reset or reload between requests.

**All six pairs passed.** At both gaps and all three corners, SPI returned
`5B` then `8B` and UART sent `C7 5B 35 8B`. Across the four transfers per
corner, the delay from chip-select release to MISO output disable was
71.84 ns at fast, 72.79 ns at typical and 74.48 ns at slow. All nine
altered traces failed the corresponding check.

Each timing simulation sends `C7` then `35` twice. The first pair has
0.5 µs between chip-select release and the next assertion. The second pair
has 5 µs. Each 1 MHz mode 0 transfer has eight request clocks, an extra
1 µs for turnaround and eight reply clocks. The fixture leaves 40 µs idle
after each pair. This tests two short bursts at one launch phase. Continuous
traffic can still fill the mailbox.

[The decoder](check.py) reads the [recordings](pins/) without importing
the assembler or either firmware program. Each row gives elapsed picoseconds,
host outputs, chip outputs and chip output enables, with the last three
fields in hex. The decoder checks the clocks and select windows, samples
MOSI and MISO, computes CRC-8 by polynomial division, times the MISO driver
and checks every edge of the 1 Mbaud 8N1 output. It also rejects three
altered traces per corner. One replaces the final UART pair with `40 C7`
while leaving the request at `35`. The others invert the SPI reply or
leave MISO driven.

## Reproduce

Run from the checkout root. The first command uses just the Python standard
library and compares the pin checks and file hashes with [the record](results.json).

~~~sh
python3 -B -m examples.build7.bridge.timed_fix.check
~~~

For fresh simulations, use Icarus with interconnect support and set
`B7_PHYSICAL` to the path of `Buscraft-physical.zip`. Choose a new output
directory. These commands run all three corners in parallel and compare the
decoded results to the saved copy.

~~~sh
python3 -B -m examples.build7.bridge.timed_fix.run --out build/timed-fix
python3 -B -m examples.build7.bridge.timed_fix.check build/timed-fix > build/timed-fix/results.json
diff examples/build7/bridge/timed_fix/results.json build/timed-fix/results.json
~~~

The [delay adapter](../../../../experiments/build7/census/TIMING.md) checks
the physical archive and reconstructed views against frozen hashes. Each
view retains 62,854 interconnects and 87,969 cell paths at nominal parasitics.
The adapter omits five unsupported SRAM timing-check sections and Icarus
skips another 3,044 timing-check sections per view. These simulations cover
digital propagation delays. Setup, hold and electrical margins require
separate checks.
