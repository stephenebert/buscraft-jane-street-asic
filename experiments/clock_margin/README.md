# Static margin at 30 ns and 25 ns

This additive experiment checks two points between the existing 50 ns pass and
20 ns failure. It reuses the same routed Buscraft block and the **same absolute
10 ns input/output budgets**. Production RTL, layout, constraints, firmware,
adapters and the supported **20 MHz** release are unchanged.

The plan freezes the two periods, all three original library corners, expected
slacks, 0.0001 ns comparison tolerance and acceptance checks before execution.
Predictions come from shifting the retained 50 ns setup requirement by the
period difference. Six new OpenSTA jobs test those predictions; they are not
substituted for measurements. The experiment stops after those six jobs and
keeps discrepancies and failed timing checks.

## Observed result

All six jobs meet the recorded static constraints. Effective SDC comparison
confirms that only the period changed; hold and electrical checks remain clean,
and annotation/constraint coverage matches the reference. The same 128
unannotated `clkload` drivers remain, with zero partially unannotated drivers;
this is not a claim of zero raw unannotated drivers. The predictions match within the frozen 0.0001 ns tolerance.

| Corner | Setup at 30 ns | Setup at 25 ns | Hold at either period |
| --- | ---: | ---: | ---: |
| `nom_fast_1p32V_m40C` | +8.502125 ns | +3.502124 ns | +0.143417 ns |
| `nom_slow_1p08V_125C` | +6.681612 ns | +1.681610 ns | +0.690946 ns |
| `nom_typ_1p20V_25C` | +7.838285 ns | +2.838283 ns | +0.343336 ns |

The [summary](../../results/clock_margin.json) records full precision and
retains the earlier 20 ns failures as comparison evidence. Positive margin at
25 ns does **not** promote the supported release to 40 MHz. Firmware and board
workflows remain qualified at 20 MHz.

## Fresh execution

Requirements: Python 3, Docker with the original physical-flow image already
cached, and the tracked original clock-envelope summary/archive/restorer.
No network access, downloaded dependencies or original development PDK cache is
needed. Inputs are restored from the archived physical evidence and mounted
read-only. The required image is:

```
sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a
```

Run from the repository root into a new directory:

```sh
python3 -B experiments/clock_margin/run.py --output build/clock-margin-fresh
python3 -B experiments/clock_margin/audit.py build/clock-margin-fresh \
  --reference build/clock-margin-fresh/reference-restoration/evidence \
  --output build/clock-margin-fresh/audit.json
```

The runner first restores and audits the original 50/20 ns observations. It
checks the fresh OpenSTA executable and LibreLane script identities against
that packet. For the new jobs, only clock period and its equivalent I/O-delay
percentage change in the environment; the effective SDC must differ solely in
clock period. I/O delay stays 10 ns rather than scaling with the clock.

Each job retains its command, environment, script, raw log, split reports and
effective SDC. Checks cover setup, hold, slew, fanout, capacitance, propagated
clocks, the exact unannotated-driver set and constraint coverage. The original
flow's register-only summary is not used to infer an internal critical path;
the explicit register-startpoint query is retained from the previous audit.

## Restore saved observations

```sh
python3 -B experiments/clock_margin/restore.py \
  --output build/clock-margin-restored
```

This requires both tracked archives. The new packet binds the exact original
archive SHA256 instead of duplicating its netlist, SPEF, six IHP timing
libraries and LibreLane source files. Their complete licenses and source
notices remain in that original packet. The new source is project-authored
Apache-2.0, with root LICENSE/NOTICE copied into its snapshot. No runtime image
or OpenSTA executable is redistributed.

Restoration reruns only the saved-observation audits; its receipt explicitly
says `solver_executed: false`. Fresh execution uses the command above. Cached
tool reuse does not establish a fresh dependency installation.

The result covers three PVT library corners with nominal extracted RC. It is
static re-analysis of an existing layout, not a fresh placement/routing flow,
SDF-annotated simulation, board measurement, maximum-frequency rating or a
higher-frequency release qualification. Adapter timeouts and instruction
recipes have not been rescaled or validated for those shorter periods.

The current README clarifies the annotation wording after the run. The archived
README retains its original wording; no evidence bytes, execution sources,
acceptance checks or saved measurements were changed for this editorial fix.
