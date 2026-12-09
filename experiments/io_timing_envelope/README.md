# I/O load and transition study

This experiment reuses the qualified routed Buscraft block at 20 MHz. It varies
block output capacitance and the non-clock input source model; it does not
model the shuttle pad ring, package or a circuit board.

The five frozen cases at each of three retained library corners are:

| Case | Output load | Non-clock input source |
| --- | ---: | --- |
| Control | 6 fF | Original `sg13cmos5l_buf_4` driving cell |
| Load | 20 fF | Original driving cell |
| Slew | 6 fF | Fixed 0.5 ns transition |
| Combined | 20 fF | Fixed 0.5 ns transition |
| Capacitance control | 500 fF | Original driving cell |

The final row deliberately exceeds the 300 fF limit/table range of 18 output
drivers. It checks that electrical rejection works. Its extrapolated timing
values are not an operating envelope. Six other output drivers have a 600 fF
limit. All values are **internal block loads**, not allowable board loads.

The 0.5 ns slew is a 20–80% transition. It replaces the source-cell model on
18 non-clock inputs; it is not a controlled change to only one analog driver
parameter. `clk` retains its original driver, 0.15 ns clock transition,
0.25 ns uncertainty and propagated tree. Every case retains a 50 ns clock,
absolute 10 ns input/output budgets, 5% timing derates and nominal extracted RC.

`derive.py` obtains actual port receivers and output drivers from the retained
netlist and reads local table axes from their Liberty cells. `plan.json` and
`plan.sha256` freeze the points, predictions, acceptance and input hashes before
execution. The study records endpoint slews and total output capacitances.
Some original driving-cell input slews are below the library table minimum;
these exceptions remain visible. We do not claim that every internal arc stays
within a characterized table.

## Inspect saved observations

From a full-history repository checkout, use Python 3.9 or later with its standard library and Git:

```sh
python3 -B experiments/io_timing_envelope/restore.py --output build/io-timing-restored
```

The command verifies the original I/O and clock archives and the small
[verdict follow-up](../../results/io_timing_envelope_followup.json), then
re-audits the saved raw reports using the corrected auditor. It reports
`integrity_status` and `engineering_verdict` separately. This restoration
command requires exact agreement with the fixed historical observations:
exit 0 confirms that agreement and their accepted verdict; exit 1 means the
evidence could not be verified or the observations changed. An altered verdict
cannot reach exit 2 through this fixed packet. The standalone auditor used
below for a new study returns exit 2 for intact but unfavorable results.
Available observations remain in the output directory after a failure.

The restoration wrapper's maintenance revision is bound by
`results/evidence_source_policy.json`. Named documentation edits are reported
with their archived and current hashes rather than invalidating the experiment.
Every archived file and all other executable source bindings remain checked;
the original and verdict-correction packets are preserved.

The command also checks current production RTL and physical settings with the
existing qualification checker, verifies the plan's baseline and source Git
objects locally, and binds the study's netlist and nominal SPEF to qualified
exports. The historical packet did not capture production RTL/config bytes;
this new binding does not imply it did. A shallow checkout without the recorded
Git objects fails with an instruction to use full history; nothing is fetched.

No simulator or OpenSTA is launched. Use a fresh output directory. Python
optimization is rejected because the retained reference archive's own auditor
uses assertions.

## Execute the same study

The original cached LibreLane runtime is required:

```text
sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a
OpenSTA 2.7.0
```

The runner verifies the exact executable and timing-script hashes against the
retained run. It never downloads a substitute image. Dependency acquisition
from a clean machine was not tested in this experiment; the original physical
build instructions describe the pinned toolchain.

```sh
python3 -B experiments/io_timing_envelope/run.py --output build/io-timing-new
python3 -B experiments/io_timing_envelope/audit.py build/io-timing-new \
  --reference build/io-timing-new/reference-restoration/evidence \
  --output build/io-timing-new/audit.json
```

There are 15 sequential jobs, with no network, at most four CPUs and 6 GiB per
container, and a five-minute limit per job. A timeout stops only the uniquely
named container belonging to that job. Failures and logs remain in the output
directory. The runner stops after a tool failure; it does not retry or alter
acceptance. The auditor saves unfavorable engineering results and returns exit 2;
inspect `engineering_verdict`, `prediction_discrepancies` and the individual
rows. Its explicit `--integrity-only` option permits exit 0 for intact
unfavorable results while retaining their rejected verdict. The diagnostic
capacitance cases must fail electrically for the study
to be accepted. The original observations, parser versions and receipts remain
unchanged in the historical archive; the follow-up contains corrected checking
code and new verification records, not replacement measurements.

The packet retains exact commands, tool/source identities, raw solver logs,
all split reports, effective constraints and endpoint measurements. Original
physical evidence and production RTL/configuration are unchanged. Cell models
and original runtime scripts retain their respective license notices; the
experiment code is Apache-2.0.
