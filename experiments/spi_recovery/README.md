# Recover from an interrupted SPI transfer while UART continues

The new **34-word firmware** abandons a partial mode-0 SPI transaction when
chip select rises, releases MISO, and answers the next transaction without a
host restart. The other Buscraft engine keeps transmitting `IRQ READY\r\n`.
This is an optional firmware addition to the unchanged chip. The verified
engineering release `39baefd` and its ZIP remain the submission baseline.

The practical improvement is recovery after a controller cancels a transfer
or stops clocking it. The original example waits for the next SCLK level and
can retain its output enable after deselection. The new program checks CS in
each clock-wait loop. It also rearms after complete transfers; the original
example pauses after one transaction.

## What was executed

The [plan](plan.md) fixes the acceptance limits. The original RTL
[summary](../../results/spi_recovery.json) and the raw evidence archive
identify the sources, programs, simulator and observations. The archive
includes a list of file hashes.

A separate [routed replay](routed-README.md), execution source `b667371`, repeats
all 55 experiments on both RTL and the qualified netlist: **110 simulations
and 55 matching public traces**, including the original failing controls and
timing observations. The results below hold in each implementation; these are
the same stimuli repeated, not additional distinct test cases. The
[restoration receipt](../../results/spi_recovery_routed_verification.json) records
the routed results separately from the original firmware evidence at `1344345`.

| Check | Observed result |
| --- | --- |
| Capacity | 34 of 128 SPI words; 94 remain. The looping UART uses 101 words. |
| Qualified matrix | 3,072 cases: both engine assignments, two recorded nondefault maps and four external clock alignments. All pass. |
| Replies | 2,552 complete replies checked, including every possible command byte and replies following aborted transfers. |
| Abort/recovery | 496 interrupted selections, including command/reply boundaries, parked SCLK and short selections with no clocks. All subsequent valid replies pass without host recovery. |
| MISO release | Maximum recorded delay 399 ns, including the fixture's 1 ns observation delay; the declared bound is 800 ns at 20 MHz. |
| Concurrent UART | 3,184 complete frames decoded across eight runs. Each run's 2,758 output-latch/output-enable transitions exactly match its isolated reference over the same duration. |
| Long idle | Deselecting and waiting beyond the frame-watchdog budget leaves the target ready for another valid command. |
| Selected stall | Holding CS low without clocks expires the full watchdog budget, releases MISO and leaves UART running. This fault needs host restart. |

Each accepted run lasts about 25.55 ms of simulated stimulus and contains
384 cases: 319 valid transfers, 62 aborted selections, startup with CS already
low, long deselected idle, and a selected watchdog timeout. The entire run
uses one START per engine. There is no host STOP, reload, resume or reset
between cases. All observations come from public pins and status outputs.

The SPI pin maps (MOSI, MISO, SCLK, CS) are `(2,5,0,7)` on engine 0 and
`(6,1,4,3)` on engine 1, with writable mask `2`. Their UART peers drive UIO1
and UIO7 respectively. The fixture first releases the reset-default output
reservations, configures the maps and reads them back. The external controller
supplies MOSI, SCLK and CS; only MISO and UART are ASIC-driven.

## Timing and protocol limits

This target receives one MSB-first command byte and echoes it during the next
eight clocks, under the same low CS. It is mode 0, not a general register bank
or streaming SPI peripheral. Additional clocks after the reply are ignored
until CS rises. Eight new command bits replace any previous partial RX value.

At a 20 MHz core clock, the qualified contract requires:

- SCLK high and low phases of at least **32 core clocks**, giving a maximum
  uniform SCLK rate of **312.5 kHz** for this contract.
- At least 32 clocks of CS-low setup before the first SCLK rise, with SCLK
  initially low, and 32 clocks of CS-high time between transactions.
- MISO release within 16 core clocks after CS rises. Reserve this release
  interval before another device drives the shared wire; release is firmware
  controlled, not an asynchronous CS gate.
- Enough watchdog budget for the whole selected transaction. Automatic abort
  recovery needs at least 16 clocks remaining at deselection. Expiry has
  priority over firmware execution and requires host intervention.

The watchdog is armed once per selection and disarmed in released idle. Its
default budget is 65,536 clocks (3.2768 ms at 20 MHz), plus arming latency from
the external CS assertion. A continuous project clock is required.

A separate timing sweep retained failures at four- and six-clock half-periods.
For example, a six-clock run echoed `A5` as `E4`; another returned the right
byte but missed the required 50 ns setup. Tested points from eight through
32 clocks passed their smaller sampled matrix. **Those passes do not lower
the supported 32-clock contract.** The full all-byte/both-engine matrix was
run only at the declared rate.

## Controls and evidence boundaries

The preserved 22-word original target still returns `A5` correctly in its
supported single-frame test, then pauses as designed. It fails the new
release/rearm contract on interrupted traffic. Removing the new firmware's
CS checks also produces a measured release failure. The raw reports retain
these failures; they are comparisons with our earlier example, not evidence
of superiority over other SPI implementations.

The independent auditor checks actual external edge placement, data and
output-enable ownership, reply setup/hold, stable release through deselection,
public execution status and watchdog timing. It decodes UART and compares
complete-duration output/OE traces with an isolated run. It uses no internal
register reads, firmware model or hierarchical DUT access.

RTL, the original generators, physical constraints and the archived release
are unchanged. The additional replay is **functional gate simulation without
SDF**; it adds no physical-design run, electrical test or manufactured-chip
measurement. The 34-word program also fits the old instruction capacity;
its contribution is better firmware behavior and demonstrated coexistence on Buscraft, not a new
instruction or verification method. The eight-chapter release package is
unchanged; this evidence is a separately identified supplement.

## Reproduce

Use Python 3 and an installed Icarus Verilog/VVP with SystemVerilog support.
The receipt records the exact native simulator version and executable hashes
used on this Apple-silicon laptop. Supply executable paths explicitly if they
are not on `PATH`:

The experiment pins its firmware generators as well as the RTL. Later software
repairs on `main` deliberately fail that source check. From the repository root,
make a separate full-history checkout at execution source
`b667371f8bf3fc248be1da058fca8c1e2b7ac96b`:

```sh
mkdir -p build
git clone --no-hardlinks . build/spi-recovery-source
git -C build/spi-recovery-source checkout --detach b667371f8bf3fc248be1da058fca8c1e2b7ac96b
python3 -B build/spi-recovery-source/experiments/spi_recovery/run.py \
  --output "$PWD/build/spi-recovery-new" \
  --iverilog /absolute/path/to/iverilog \
  --vvp /absolute/path/to/vvp
```

This re-executes the recorded experiment; it is not a test of later generator
changes. The current checkout and its repaired controller remain untouched.

The runner refuses existing output directories, snapshots all inputs, verifies
baseline source identities, and retains failed timing/control observations.
Only a top-level `status: passed` with `qualification: true` records the full
55-run experiment. `--quick` is a development subset and is not qualification.
The first development smoke run is retained separately; its checker was
subsequently strengthened before the full run, without changing the firmware
words or the frozen timing limits.

To restore and re-audit the retained raw observations without running another
simulation:

```sh
python3 -B experiments/spi_recovery/check_evidence.py
```

This checks every archived file, the executed source snapshots, all raw SPI
audits and all eight UART/reference pairs. It requires Python 3.9 or newer.

To obtain the tested words for the existing Buscraft loader:

```python
from experiments.spi_recovery.program import spi_recovery_program
words = spi_recovery_program()  # 34 words; P0=MOSI, P1=MISO, P2=SCLK, P3=CS
```

Follow the normal stopped-engine route configuration, ownership, load and
START contract. The raw evidence includes `candidate.hex` and `uart.hex`.
No hardware purchase, external machine, publication or paid CI is required.
