# A complete sensor reply on unchanged Buscraft hardware

The MAX31855 firmware feasibility gate passes. One **53-word program** supplies
repeated 32-bit sensor replies, recovers from truncated reads, and releases a
stalled transaction on a deadline. It leaves **75 of 128 words free**; a
20-word UART program runs independently on the other engine.

The production RTL remains byte-identical to engineering baseline
`39baefd6d366a2acd9d109141b951e8599530738`. The experiment adds firmware and
verification only. The existing release and its physical evidence are preserved.

## What this adds

The previous recovering SPI example accepted a command byte and echoed it.
This program instead supplies a complete, read-only sensor frame, with the
first data bit ready before the first rising clock edge and continuous data
across all four bytes. It needs no host service during sensor traffic.

Eight profiles cover positive and negative temperatures, zero, and three
fault indications: open thermocouple, short to ground and short to supply.
Their literal expected values follow the manufacturer's
[MAX31855 Rev. 5 datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/MAX31855.pdf).
Payload temperatures in a fault-marked frame are not valid measurements.
Two additional complementary raw patterns test transport independently of
sensor semantics; their reserved bits do not represent valid sensor data.

This firmware gate is separate from the later
[Linux acquisition experiment](max31855-linux.md), which runs the real driver
and official example application. Its 64 reads verify fault preservation in
raw scans and fault omission from the converted display; seven unexpected
ambient-scale discrepancies remain explicit prediction failures. Each firmware
image returns one supplied word repeatedly; profiles change between runs.
Analog sensing, conversion timing and dynamically changing temperatures are
outside both experiments.

## Recorded results

The [acceptance plan](../experiments/max31855/plan.md) was frozen before
implementation. The complete run contains 120 active sensor/UART simulations,
120 matching isolated UART references, and four expected-failing controls:
**244 simulations** in total, over both engine assignments, nondefault pin
maps, and four input phases.

| Observation | Result |
| --- | --- |
| Complete 32-bit reads | 2,072 passed, including all eight sensor profiles |
| Interrupted reads | 1,808 passed; every interruption followed by a correct complete read |
| Startup with CS already low | 120 cases remained undriven until deselection |
| Deselected idle beyond the deadline | 16 cases remained available without fault |
| Selected stalls | 40 cases faulted and released SO as required |
| Concurrent UART | 10,704 complete UART byte frames, alternating `B` and `C`; all 120 full output/enable traces match their isolated references |
| Wrong firmware | Cleared fault flag, reversed bit order, removed CS checks and disabled watchdog all detected for their intended reasons |
| Unit tests | 6 firmware/API tests and 25 independent observer tests pass |

The observer first matches the actual external pin transitions to the
requested stimulus, including abort position and offset. It independently
checks bits, sensor fields, output ownership, clock/framing intervals, data
setup/hold, release, deadline, host inactivity and UART framing. It imports
neither the firmware generator nor an instruction interpreter. A failed
watchdog timeout is not accepted as successful short-read recovery.

Observed release latency is at most **299 ns**, including the observer's
1 ns reporting delay, against the fixed **800 ns acceptance bound**.
The 40 watchdog faults occur **819.363–819.399 us after external CS assertion**.
The programmed budget is 819.2 us after firmware arming; the remaining time
is the observed selection/arming latency. These extrema describe this matrix,
not every asynchronous phase or a manufactured chip.

The first development subset also passed. Review then added host UI to the
trace monitor's sensitivity list, ensuring that host inactivity is observed
directly rather than relying on an unrelated output transition to capture it.
The full run uses that corrected monitor. The original subset is retained.
A 12-simulation smoke replay from the full run's captured source passes;
that replay is explicitly a subset, not a second full qualification.

## Timing and scope

The core runs at the existing **20 MHz** target. This demonstration uses
**156.25 kHz SPI mode 0**, with 3.2 us clock high/low phases, CS setup, final
clock hold and deselected intervals. SO must be driven and stable for at least
50 ns before and after each sample. The selected-frame watchdog arms once,
is not renewed by progress, and expires after 16,384 clocks. After expiry the
engine needs host restart; restarting a faulted sensor is not tested here.

This deliberately slower digital contract does **not** meet the real
MAX31855's 40 ns output-disable specification or establish its 5 MHz rating.
The bus must be exclusive or accommodate Buscraft's documented release
interval before another device drives SO. There is no claim of drop-in
electrical compatibility, analog accuracy or physical fault detection.

All new executions are RTL simulations with installed local tools. There is
no new placement/routing run, SDF annotation, board or silicon measurement.
The four input phases are representative digital phases, not metastability
coverage. No novelty, superiority or competition selection claim follows
from this gate.

## Reproduce and inspect

The [firmware README](../experiments/max31855/README.md) gives the complete
execution command and dependency requirements. Use a fresh output directory.
The [result index](../results/max31855_feasibility.json) binds the full source
snapshot, program images, evidence archive and observed counts.

To inspect the saved observations without executing RTL:

```sh
mkdir -p build/max31855-restored
tar -xzf results/max31855_feasibility_evidence.tar.gz -C build/max31855-restored
python3 experiments/max31855/check_evidence.py \
  --input build/max31855-restored/full \
  --output build/max31855-restored-audit.json
```

The checker verifies the declared full matrix, exact baseline/source/HEX/trace
identities and re-evaluates the retained pin observations. It is evidence
restoration, not a fresh simulator run. The archive's inventory and SHA-256
are recorded in the result index; `full/source` contains the executed sources.
Re-execution from that snapshot uses the README's `--replay-source` option and
still requires installed Icarus Verilog executables.
