# SPI recovery and UART on the routed circuit

This supplement compares the unchanged SPI recovery experiment on Buscraft RTL
and its exact qualified routed netlist. It uses the 34-word SPI recovery
program and 101-word looping UART from firmware supplement `1344345`, with
the original timing contract. The baseline release `39baefd` and its ZIP are
preserved. The [acceptance plan](routed-plan.md) fixes the comparison before
execution.

## Measured result

The full run from execution source `b667371` **passed**. These are the same
stimuli repeated on each implementation, not twice as many distinct cases.

| Check | Result |
| --- | --- |
| Full matrix | 55 experiments on RTL and 55 on the routed netlist; 110 simulations completed. |
| Public traces | All 55 pairs byte-identical: 401,732 recorded rows per implementation, with no rows removed. |
| Recovery cases | 3,072 per implementation, including 496 interrupted selections and 2,552 complete replies. |
| Concurrent UART | 3,184 correctly decoded frames per implementation; all 16 busy/isolated comparisons pass. |
| MISO release | Maximum 399 ns including the 1 ns observation delay, within the original 800 ns bound. |
| Controls | Original supported frame retained; both abort controls fail as expected. The same eight faster-clock cases fail in each implementation. |
| Restoration | A fresh extraction verified all 1,366 archived files and repeated all SPI, UART and RTL/gate comparisons. |

An independent audit also compared all 55 new RTL traces directly with the
original retained SPI archive: every trace and per-run audit agrees. The
original baseline ZIP, firmware evidence archive, circuit and program images
are unchanged.

## Evidence and limits

The [restoration receipt](../../results/spi_recovery_routed_verification.json)
records a fresh extraction and re-audit of the observations. It includes
hashes of the original summary and evidence archive, both retained in the
engineering workspace.

Every comparison covers the complete recorded public output, output-enable,
external input, resolved input and status waveforms. The capture starts after
reset and loading; endpoints and timestamps are checked explicitly. The SPI
auditor checks the actual external events, replies, setup/hold, release and
watchdog behavior. UART is decoded and compared with its isolated reference
separately in both implementations.

The two compiles use the same fixture and program images. The gate compile
contains the qualified netlist and pinned IHP functional models, without the
RTL implementation. Inputs and source snapshots are hashed before and after
the experiment. Independent comparator controls alter output enable, timing,
unknown values and capture completeness; these must be rejected. Only a
redundant consecutive row with unchanged complete public state may be removed.

These are **functional gate simulations without SDF**. They add execution
evidence for the firmware on the mapped circuit. They do not rerun placement,
routing, static timing or precheck, characterize pads or board loading, or
measure a manufactured chip. The 312.5 kHz SPI contract at a 20 MHz core and
its watchdog/release limits remain those in the [firmware README](README.md).
The deliberately failing controls and faster-clock failures remain evidence;
they do not imply a faster supported interface.

## Reproduce with the retained netlist and models

Use a full-history checkout containing this supplement, Python 3.9 or newer,
and Icarus Verilog/VVP with SystemVerilog support. The recorded execution uses
the native Apple-silicon simulator identified in the summary. No Docker,
physical-design tools, external machine or hardware purchase is required for
this replay. Other hosts and tool versions have not been qualified by this run.

The archive includes the exact netlist and the three required functional
models, with the project and IHP license notices. Read the archive from current
`main`, but execute the fixture from its exact source
`b667371f8bf3fc248be1da058fca8c1e2b7ac96b`. That historical commit predates the
published archive. Later generator changes on `main` do not match the fixture's
frozen input checks.

From the current repository root, use new directories:

```sh
mkdir -p build
python3 -B experiments/spi_recovery/check_routed_evidence.py
mkdir build/spi-routed-retained
tar -xzf results/spi_recovery_routed_evidence.tar.gz \
  -C build/spi-routed-retained
git clone --no-hardlinks . build/spi-routed-source
git -C build/spi-routed-source checkout --detach b667371f8bf3fc248be1da058fca8c1e2b7ac96b
python3 -B build/spi-routed-source/experiments/spi_recovery/run_routed.py \
  --output "$PWD/build/spi-routed-reproduction" \
  --netlist "$PWD/build/spi-routed-retained/full/physical/tt_um_stephen_ebert_flex.nl.v" \
  --pdk-root "$PWD/build/spi-routed-retained/full/physical/pdk" \
  --iverilog /absolute/path/to/iverilog \
  --vvp /absolute/path/to/vvp \
  --jobs 4
```

The first Python command audits saved observations. The final command executes
new simulations from the pinned checkout; it does not change current `main`.

Use a fresh output directory. `--jobs` accepts 1–8 independent pairs and does
not change the matrix; gate replay can be slow and parallel speedup varies.
`--quick` is a development subset and cannot qualify the result. A full
`report.json` must have `status: passed`, `qualification: true`, 110 simulations,
55 successful RTL/gate comparisons and 16 successful UART comparisons. The
original one-shot positive control is evaluated against its documented frame
and PAUSE behavior; abort controls must fail the new recovery contract.

To verify the retained archive and re-audit every observation without executing
any simulator:

```sh
python3 -B experiments/spi_recovery/check_routed_evidence.py
```

This checks archive membership and hashes, the frozen RTL and firmware,
physical source bindings, program images, compiler commands and the full
matrix. It regenerates the original stimuli and repeats all 94 SPI audits,
16 UART comparisons and 55 RTL/gate public-trace comparisons. Hashes provide
integrity, not an independent signature or proof of arbitrary program behavior.

The archive also retains the passing smoke run, comparator controls and an
earlier development run rejected because the runner changed during execution.
None is counted as full qualification. Compiled `test.vvp` files are omitted;
the recorded commands regenerate them. Neither the baseline ZIP nor earlier
SPI evidence is replaced.
