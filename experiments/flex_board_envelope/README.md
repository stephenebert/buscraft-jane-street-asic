# Buscraft board-delay replay

This is a bounded check of a proposed connection, using the unchanged Buscraft
chip. It applies declared line delays to the I2C observer while the other engine
transmits UART. It runs the same public startup, route configuration and program
upload on RTL and the previously qualified routed circuit.

The frozen plan has 72 main histories and 72 matched UART references:

- either engine runs the 64-word trigger, using a cross-bank event output;
- three placements relative to the free-running 20 MHz clock;
- a complete read, or a short read followed by a complete read;
- 100 pF nominal loading, 200 pF loading with selected conservative delays,
  and a deliberate 400 pF rise-time rejection control;
- RTL and the exact routed netlist, with functional cell models.

The reference loads both programs, leaves the trigger stopped and starts the
UART with equal transport work. Its complete UART latch/output-enable edges,
START acknowledgement, clock origin and end time must match the active-trigger
case exactly. The observer also decodes complete 8-N-1 frames. There is no
best-fit alignment or ignored leading interval.

The main observer reconstructs acknowledged program uploads and route readbacks,
checks the actual receiver views against the declared delays, and decodes both
I2C views. It requires one event in the selected data-bit window, no event during
the preceding short read, and no drive on shared SDA/SCL. GPIO and interrupt
timing are bounded projections, separate from event observation.

The 400 pF profile retains the legacy name `over_capacitance`, but 400 pF is not
above the cited capacitance maximum. Its chosen resistance times capacitance
produces a rise time over the one-microsecond limit. It must be rejected even if
the trigger still works. Functional success and the declared electrical screen
are reported separately.

## Run

Use the local Icarus runtime from the existing reviewer setup. The runner accepts
explicit executable paths; defaults are the Linux runtime paths. It restores
the physical inputs from the repository's retained SPI routed-evidence archive
and checks their qualified hashes. It does not fetch assets or run placement
and routing again.

```sh
python3 -B experiments/flex_board_envelope/run.py \
  --output build/flex-board-envelope-new \
  --iverilog /path/to/iverilog --vvp /path/to/vvp --jobs 4
python3 -B experiments/flex_board_envelope/audit.py build/flex-board-envelope-new
python3 -B experiments/flex_board_envelope/audit_v2.py build/flex-board-envelope-new
python3 -B experiments/flex_board_envelope/test_audit.py build/flex-board-envelope-new
```

With the documented local Linux reviewer image already installed, the default
executable paths can be used directly:

```sh
docker run --rm --network none --read-only --tmpfs /tmp --cpus 4 --memory 3g \
  -v "$PWD:/work" -w /work protocol-linux-integration:20261004 \
  python -B experiments/flex_board_envelope/run.py \
  --output build/flex-board-envelope-new --jobs 4
```

This reuses the installed runtime; it does not establish a fresh image build.
The native run's tool hashes and version logs identify the actual local tools
used for that run.

Choose a fresh output directory. The runner refuses to overwrite prior work.
Gate simulation is substantially slower than RTL and can take over an hour on
a laptop. Each simulation has a ten-minute limit; failed or interrupted attempts
remain in the output directory.

`audit.py` is the observer frozen before the first execution. `audit_v2.py` is a
separate review supplement: it strengthens exact case identity, provenance,
ownership during startup, stable host inputs and UART epoch matching. It does
not change the simulation, matrix or acceptance thresholds. The copied-evidence
controls exercise missing/unintended drive, a lost delayed edge, absent/early
events, UART corruption and a falsely labeled engine.

## What this can establish

The replay can expose a wiring-map mistake, driven shared input, firmware
timing sensitivity, missed short-read recovery or interference with the UART
under these declared conditions. RTL/routed agreement tests the same public
behavior through the mapped circuit.

It is **not** a physical board simulation or a guarantee that manufactured
hardware works. The single-pole RC model and selected ASIC thresholds/delays
are sensitivity assumptions. The extra 3.45 microsecond target intention delay
plus RC is synthetic stress, not a manufacturer composite limit. There is no
SDF, transistor/pad model, package, analog behavior, metastability, supply model,
Linux scheduling, USB link or MicroPython execution in this fixture. The earlier
physical-design timing checks and controller/Linux tests remain separate.

Final pad thresholds, pull-ups and total capacitance must be checked against
the delivered board. Power, reset, actual clock and bus waveforms still require
measurement during bring-up. See the [connection contract](../../docs/archive/notes/board-integration-contract.md)
and [source review of the timing model](../../docs/archive/notes/board-delay-envelope-sources.md).
