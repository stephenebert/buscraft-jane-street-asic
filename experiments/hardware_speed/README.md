# A 40 MHz speed screen on the frozen circuit

The existing hardware has useful speed headroom. This experiment runs the
unchanged Buscraft RTL at 20 MHz and 40 MHz, uploads ordinary SPI and UART
programs through the public loader, and measures the resulting pins. It also
reruns static timing on the existing routed layout. No production source,
release clock, board adapter or instruction semantics changes.

## Results

Each row ran on both engines, with UART continuously active on the peer.
The public-pin decoder checked 24 full-duplex SPI transfers and 52 complete
UART frames, including uninterrupted spacing between frames. Six deliberately
corrupted MOSI observations were rejected by the same decoder.

| Recipe | Core clock | SPI clock measured at pins | UART measured at pins | Watchdog budget |
| --- | ---: | ---: | ---: | ---: |
| Original cycle counts | 20 MHz | 312.5 kHz | 156,250 baud | 102.4 us |
| Same cycle counts | 40 MHz | 625 kHz | 312,500 baud | 51.2 us |
| Twice the timing counts | 40 MHz | 312.5 kHz | 156,250 baud | 102.4 us |

The unchanged recipe doubles both wire rates, but also halves the watchdog
duration. After a 75 us host pause, the engine remains paused with its output
held at 20 MHz and with the rescaled 40 MHz recipe; the unscaled 40 MHz recipe
has already faulted and released its outputs. Both early-expiry cases are expected observations, not discarded
failures. UART continues through upload, SPI readback and watchdog expiry.

The watchdog marker occurs one instruction after LIMIT. Measured marker-to-
release time is consequently one core cycle shorter than the loaded budget.
Doubling timing counts preserves bit rates and the watchdog budget, not every
fixed instruction overhead or total session duration.

The fresh six-job static replay covers 30 ns and 25 ns periods at all three
retained PVT corners. At **25 ns / 40 MHz**, worst setup slack is
**+1.681610 ns**, hold slack remains positive, and setup/hold/slew/capacitance/
fanout violation counts are zero. The same absolute 10 ns input and output
budgets, 6 fF loads, clock uncertainty, timing derates and nominal extracted
RC remain in force. Annotation coverage is unchanged, including the same
128 unannotated `clkload` drivers. The older 20 ns failure remains retained.

The static input netlist and SPEF are restored from the original hashed
clock-envelope packet. The original physical preparation record identifies
the same three RTL source hashes as the frozen source used here. These
results do not cover the separate accumulator/CRC hardware extension.

## Reproduce

Use installed Icarus Verilog and VVP, with Python 3. No Python packages or
network calls are needed for the functional screen. `--tools` names the
directory containing both simulator launchers. A new output directory is
required; failed runs remain in place.

```sh
python3 -B experiments/hardware_speed/run.py \
  --tools /path/to/oss-cad-suite/bin \
  --output build/hardware-speed-fresh
```

The runner checks the RTL bytes against frozen commit
`39baefd6d366a2acd9d109141b951e8599530738`, snapshots the inputs and records
tool hashes, commands, pin samples and readbacks. The decoder measures actual
clock and bit intervals; it does not infer rates solely from clock metadata.

The saved-observation checker tests have four methods covering all six
scenarios. They retain passing decoding and reject changed clock metadata,
corrupted UART data and an incorrect watchdog interpretation:

```sh
python3 -B -m unittest discover -s test -p 'test_hardware_speed_screen.py' -v
```

These checker controls replay saved observations. The command above them runs
fresh RTL simulation.

For a fresh static replay, use the already-cached LibreLane image documented
in [the clock-margin experiment](../clock_margin/README.md). This reruns
OpenSTA, not placement or routing:

```sh
python3 -B experiments/clock_margin/run.py \
  --output build/hardware-speed-static-fresh
python3 -B experiments/clock_margin/audit.py build/hardware-speed-static-fresh \
  --reference build/hardware-speed-static-fresh/reference-restoration/evidence \
  --output build/hardware-speed-static-fresh/audit.json
```

The engineering workspace’s `results/hardware_speed_20261028.json` binds
the functional observations, the fresh static audit and the original physical
source identity. Full local outputs remain under `build/hardware-speed-02`
and `build/hardware-speed-static-01`; the first successful functional screen
remains under `build/hardware-speed-01`.

## Decision and limits

This is evidence for continuing a **40 MHz qualification candidate**, not a
new supported operating point. It demonstrates ideal digital SPI/UART behavior
and actual static timing analysis on the frozen block. It adds no SDF delays,
pad/package/wiring model, board or silicon measurement, full Linux replay or
board-controller qualification. It does not establish maximum protocol speed.

Before changing the release clock, requalify the application recipes and
controllers with an explicit timing contract. In particular, account for
the reduced maximum watchdog duration: 52.416 ms at 20 MHz becomes 26.208 ms
at 40 MHz unless the hardware deadline representation changes. Faster clocking
alone does not solve that limit. Any changed hardware needs its own physical
flow and cannot inherit this layout's timing result.
