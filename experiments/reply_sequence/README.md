# Autonomous replies fit existing firmware

Three changing MAX31855 frames fit the unchanged 128-word byte-ops-v1 engine.
The [production API and CLI](PRODUCTION.md) now generate these same images with
an explicit 40 MHz default; historical experiment defaults remain unchanged.
The healthy → open-circuit fault → recovered negative-temperature sequence uses
84 words with hold-last exhaustion or 86 words with cyclic wrap. Three arbitrary
32-bit words need at most 92/94 words. The existing constant-frame baseline uses
53 words. This bounded experiment does not justify adding a hardware FIFO.

The demonstration words are `01941400`, `01951401`, and `ff5c1400`: thermocouple
25.25°C, open-circuit fault, then −10.25°C; the cold junction is 20°C throughout.
These are preloaded digital replies, with no sensor/conversion model. No host
commands occur between autonomous reads. RX holds a sequence index, conditional
immediate LOADs select byte contents, and ordinary shared loops serialize them.

## Transaction and exhaustion policy

* Exactly 32 rising SCLK edges followed by CS deselection commit one step.
  A final falling SCLK edge is optional. The last bit stays driven until CS rises.
* Fewer than 32 rising edges retry the current index automatically after CS rises.
* A 33rd rising edge invalidates the selection. Further clocks hold D0; CS
  deselection releases SO and the next read retries the current index. This is
  an explicit strict-length policy, not a claim of the original MAX firmware's
  permissive extra-clock behavior. Extra clocks never advance twice.
* `hold_last` repeats the recovered final frame indefinitely; `cycle` wraps to
  healthy after the recovered frame. These are separate generated images.
* START with CS low waits for deselection. START always resets index to zero.
* A stalled transaction that exhausts LIMIT faults/releases and stays faulted
  through later CS activity. Public host START is needed; the restart replay
  observes the first healthy frame again. This differs from automatic recovery
  after an ordinary partial deselection before timeout.

The historical 20 MHz timing contract uses a 20 MHz core, at least 64 core clocks per low/high SCLK
phase, first-bit CS setup, CS-high gap, and final rising-edge-to-CS hold. This is
156.25 kHz SCLK at the minimum half-period. SO must release within 16 core clocks.
A 64-unit watchdog is 16,384 core clocks, 819.2 µs. As in the original guarded MAX
program, automatic abort recovery requires at least 16 watchdog clocks remaining.
Simultaneous CS/SCLK changes or narrow pulses outside these bounds are not
qualified. The original RTL matrix makes no electrical, board, SDF, Linux, or
application claim. The extensions below carry their own explicit scope/evidence.

## Evidence and independent checks

`receipt.json` binds the commands, source hashes, tool paths, result hashes and
counts. `plan.md` was written before execution. Raw evidence remains locally in
`evidence/` and is deliberately ignored by Git; the runner regenerates it without
network access or new dependencies. Existing locally installed Icarus was found
through repository receipts.

The definitive `baseline-full-01` run compiles RTL fetched with `git show` from
unchanged revision `9c9ca33e41893ab51810c647d0118c54be37b3cf`. No production source
is edited. The earlier `full-01` run also passes against a snapshot containing
concurrent identity/readback work; its hashes are retained separately.

Each full run passes 89 simulations: 42 busy/isolated pairs and five deliberately
wrong firmware images. The 42 busy runs cover 1,080 transactions and 27,456 sampled
bits across both engines and 1/27/49 ns stimulus phases. Exact peer UART output and
enable transitions match in all 42 pairs, with 3,204 decoded busy-run UART frames.
There are 24 additional real public-START replay captures after watchdog faults.
The worst observed release is 298 ns against the 800 ns limit; watchdog faults occur
at 819,374–819,398 ns from CS assertion.

Coverage includes startup CS-low, all 0..31 rising-edge abort positions (both final
clock levels where possible), retries, complete reads with and without final
falling edges, repeated cycles, finite hold-last exhaustion, arbitrary-byte
patterns, 33/40 clocks, temporary clock stalls, idle beyond the watchdog duration,
and selected watchdog stalls after 0/8/31/32 samples. After expiry another read is
attempted without START and is correctly undriven; subsequent actual START resets
the sequence. All firmware controls are rejected: no advancement, advancing on
partial abort, wrong byte, advancing on an extra-clock selection, and no watchdog.

`audit.py` does not import the sequence generator or an ISA model. It derives
transaction boundaries and sample counts from captured public pins, checks bit
values and whole high-phase stability, verifies release/fault timing, binds all
external stimulus events, checks output ownership and resolved pins, and requires
constant host UI during each autonomous capture. It reuses the existing MAX
trace parser and independent peer UART decoder. The Verilog fixture reuses the
public loader/pin fixture, adding only a public START and second capture for the
explicit watchdog restart test; no internal DUT hierarchy is inspected.

Four unit tests cover invalid values/policies/watchdogs, empty and oversized
sequences, bounded handling of an infinite iterable, explicit byte-ISA validation,
word counts, and single-frame generation. The host API intentionally limits this
experiment to three frames. Rejecting a fourth is host input validation before
download, not hardware queue overflow. The architectural maximum sequence length
has not been measured; 94 words leaves 34 words unused in the worst tested case.

The first retained attempt failed only `stimulus_binding`: the observer omitted a
final external-pin event at the exact capture-end boundary. Including the monitor
row at end+1ns corrected that false failure. The same firmware and captured pin
results had otherwise passed, including UART comparison. `attempt-01` remains
intact; `attempt-02`, `attempt-03`, and both full runs remain intact too.

## Reproduce

From the source-tree root, with `iverilog` and `vvp` on `PATH` (or explicit
`--iverilog` and `--vvp` paths):

```sh
python3 -B -m unittest experiments.reply_sequence.test_program -v
python3 -B experiments/reply_sequence/run.py \
  --output experiments/reply_sequence/evidence/reproduction-01
```

The runner refuses an existing output directory. `--quick` exercises engine 0 at
phase 1 with the full abort sequence and one watchdog position. The default RTL
revision is the frozen starting revision above. Its separately retained,
hash-pinned RTL is included for source-ZIP reproduction; arbitrary other git
revisions require a clone with those objects available. `--rtl-revision worktree` instead
snapshots the current integration RTL; `--iverilog` and `--vvp` accept alternative
existing local installations. No controller traffic is inserted during reads.


## 40 MHz extension

The full unchanged-RTL matrix also passes at 25 ns per core clock, using
`--clock 40mhz`. SPI half-period/setup/hold/gap counts double to 128; UART bit
period doubles to 256 clocks; LIMIT doubles to 128 units. Physical durations
remain 3.2 µs, 6.4 µs, and 819.2 µs. The release deadline stays 16 core clocks,
now 400 ns. All valid sensor images differ from the 20 MHz baseline at only one
instruction: LIMIT changes from E040 to E080. Sequence word counts stay unchanged.

`clock40_receipt.json` binds the explicit profile, source snapshots, compiler
clock parameter, image hashes, and independent timing audit. Actual fixture
posedge captures use picoseconds and verify exactly 25,000 ps between edges,
including the 12.5 ns half-period. All 42 busy captures independently satisfy
the 3.2 µs minimum SPI phases and CS gaps. Three timing mutation controls are
rejected: incorrect clock metadata, a 24 ns truncated clock trace, and an incorrect
profile half-period. The original 20 MHz receipt and evidence remain untouched;
a new 20 MHz profile quick regression also passes.

The 40 MHz full run passes 89 simulations, 1,080 transactions, 27,456 sampled bits,
42 exact peer UART comparisons (3,228 decoded frames), 24 watchdog START replays,
and five wrong-firmware controls. Worst observed SO release is 150 ns against
400 ns; watchdog faults occur at 819,287–819,300 ns. Phases are 1/13/24 ns across
both engines. This demonstrates flexible firmware on the existing byte-ops
hardware, without a hardware queue. A later bounded Linux integration uses a separate autonomous adapter and
independent application capture audit; see the [Linux supplement](linux/README.md).

```sh
python3 -B experiments/reply_sequence/run.py --clock 40mhz \
  --output experiments/reply_sequence/evidence/reproduction-40mhz
python3 -B experiments/reply_sequence/check_timing.py \
  --evidence experiments/reply_sequence/evidence/reproduction-40mhz \
  --baseline experiments/reply_sequence/evidence/baseline-full-01
```

The same full 40 MHz matrix also passes against the combined identity/readback
worktree candidate (`99caff` core, `6767da` loader, `5b23fa` top); see
`candidate40_receipt.json`. This provides direct combined-feature RTL coverage.
The unchanged `9c9ca33` matrix remains the primary firmware-feasibility comparison.

## Bounded real Linux application extension

The separate `linux/` adapter now demonstrates three actual buffered Linux reads
from one preloaded 84-word healthy/fault/recovery image on candidate 40 MHz RTL.
The autonomous acquisition has 0 reloads and constant host UI; the normal reload
comparator has 2 necessary between-read reloads and identical application rows. A no-advance firmware
control produces healthy-only rows and is rejected through the same real Linux
application. See the [Linux supplement](linux/README.md) for the explicit
buffered-stream-only guest derivation, shared binary and boot-payload binding,
independent pin/UART/application observations, and time-frozen IPC limitations.
