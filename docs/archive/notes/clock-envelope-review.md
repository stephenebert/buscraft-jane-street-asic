# What the timing margin does and does not tell us

**The routed design has static timing headroom; the qualified release remains
20 MHz.** With the same absolute 10 ns input and output budgets, 30 ns and
25 ns periods pass all recorded timing and electrical checks at three corners.
The smallest setup margin at 25 ns is **+1.681610 ns**. The earlier 20 ns
candidate fails setup at every corner. These results come from actual static
analysis, not an extrapolation from the internal-path summary.

No RTL, netlist, placement, routing or production constraints changed. This
experiment re-analyzes the existing routed block; it is not a new physical
flow, a gate simulation with delays, or a silicon measurement.

## Results

All rows use nominal extracted interconnect RC, propagated clocks, 0.25 ns
clock uncertainty, 5% early/late timing derates and 6 fF output loads.

| Library corner | Setup, 50 ns | Setup, 30 ns | Setup, 25 ns | Setup, 20 ns | Hold, all periods |
| --- | ---: | ---: | ---: | ---: | ---: |
| `nom_fast_1p32V_m40C` | +28.502121 ns | +8.502125 ns | +3.502124 ns | −1.497875 ns | +0.143417 ns |
| `nom_slow_1p08V_125C` | +26.681607 ns | +6.681612 ns | +1.681610 ns | −3.318388 ns | +0.690946 ns |
| `nom_typ_1p20V_25C` | +27.838280 ns | +7.838285 ns | +2.838283 ns | −2.161715 ns | +0.343336 ns |

The original [50/20 ns study](../../../results/clock_envelope.json) and the additive
[30/25 ns study](../../../results/clock_margin.json) each retain six actual OpenSTA
jobs. The latter froze predictions, tolerance and acceptance checks before
execution. Every predicted slack matched within 0.0001 ns; no discrepancies
were discarded. Both new periods have zero setup, hold, slew, capacitance and
fanout violations, with unchanged annotation and constraint coverage.

The control reproduces the original setup/hold values and coverage reports.
The 20 ns candidate has 24 violating output endpoints in each corner, zero
hold violations, and zero slew, capacitance or fanout violations. Its worst
path runs from the reset input to a status output. Those violations are under
the retained block-level I/O contract; they are not evidence that an actual
board has been measured failing at 50 MHz.

The effective SDC files agree byte-for-byte after normalizing only the clock
period. LibreLane normally specifies external delays as a percentage of the
period. Each experiment adjusts that percentage so the absolute delays stay
at **10 ns**, rather than silently tightening the assumed external hardware.
No false paths or multicycle exceptions were added.

## Why the register-only summary was misleading

The retained LibreLane summary reports +48.053226 ns for slow-corner
register-to-register setup slack. It is not safe to subtract this number
from 50 ns and call the result the internal critical path.

The pinned reporting script first requests the worst path to each endpoint
across all startpoints, then filters that list for register-to-register paths.
When an input path is worse at an endpoint, the internal path to that same
endpoint is omitted from that derived summary. We checked the script and
made an explicit query restricted to register launch clocks and register
data endpoints:

```tcl
report_checks -from [all_registers -clock_pins] \
  -to [all_registers -data_pins] -path_delay max \
  -group_path_count 3 -format full_clock_expanded
```

That query finds a worst slow-corner internal setup slack of **+35.951687 ns**
at 50 ns, and **+5.951687 ns** at 20 ns. The reported worst internal path has
15.035667 ns of arrival time including launch-clock delay; slack also depends
on capture-clock delay, setup time, uncertainty and derating. Neither number
is an independent maximum-frequency measurement.

All 1,002 entries in each original worst-setup report do begin at inputs.
That observation is correct, but a truncated list dominated by input paths
does not establish that the omitted internal paths are only 1.95 ns long.
The global timing check is still valid: its conservative input paths are
worse than these internal paths, and the 20 MHz baseline remains closed.

## Reproduce and inspect

The [30/25 ns guide](../../../experiments/clock_margin/README.md) provides fresh
execution and saved-observation commands. Its
archive (`results/clock_margin_evidence.tar.gz`, not included) binds the original input
archive by SHA-256 and retains the new plan, sources, commands, environments,
logs, reports and effective constraints. The
[restoration receipt](../../../results/clock_margin_verification.json) confirms both
packets were restored and re-audited; restoration does not execute OpenSTA.
The six new jobs used the same cached runtime, without network access.

The [runner](../../../experiments/clock_envelope/README.md) uses the same cached
LibreLane image and OpenSTA 2.7.0 as the retained physical run. It snapshots
the netlist, SPEF, six timing libraries, configuration, original reports,
runner and runtime script identities before executing six jobs. Network
access is disabled. The raw jobs, effective constraints and explicit internal
path reports are retained in `build/clock-envelope-01` and the
evidence archive (`results/clock_envelope_evidence.tar.gz`, not included). The
[summary](../../../results/clock_envelope.json) and
[restoration receipt](../../../results/clock_envelope_verification.json) bind its
identities and saved observations.

The [audit script](../../../experiments/clock_envelope/summarize.py) verifies input
and execution hashes, control agreement, unchanged effective constraints,
full job completion and electrical counts. The initial audit comparison
failed because direct OpenSTA output retains metric-marker lines that
LibreLane removes from its split reports. The corrected comparison removes
only those tagged lines; both audit versions and the explanation are saved.
No solver result or acceptance condition was changed.

A faster release would need a specified board-facing timing contract,
appropriate closure and coverage checks, and requalified firmware, adapters
and demonstrations. Passing static analysis at 25 ns (40 MHz) does not by
itself validate protocol rates, watchdog durations or board operation at that
clock. We have not located Fmax or changed those supported limits.
