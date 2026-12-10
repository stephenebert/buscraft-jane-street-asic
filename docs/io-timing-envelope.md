# I/O loading and input-speed margin at 20 MHz

**Historical 20 MHz study.** The margins below belong to the earlier layout. For the submitted four-engine chip, see the [50 MHz timing results and layout checks](current-release.md#physical-implementation).

**The retained routed block passes all twelve main load/transition checks.**
The most demanding sampled combination (20 fF specified block output load and 0.5 ns
non-clock input transition) has at least **+26.492413 ns setup** and
**+0.143417 ns hold** margin across three library corners. There are no setup,
hold, slew, capacitance or fanout violations in these twelve cases.

This is static timing analysis of the existing block, with its nominal
extracted RC. It is not an external pin rating, a new layout qualification,
a delay-annotated simulation or a physical measurement.

## What changed

The control uses the original 6 fF output load and a modeled standard-cell
input driver. The study independently raises output load to 20 fF, replaces
18 non-clock input drivers with a fixed 0.5 ns transition, then combines the
two. The 20 fF setting replaces the original 6 fF external block load;
extracted wiring capacitance remains in addition. All three retained PVT corners run all four cases, plus one deliberately
excessive-load control. The 15 jobs used the same cached OpenSTA 2.7.0 runtime,
with network access disabled.

| Library corner | Original setup | 20 fF load | 0.5 ns input transition | Both | Hold, all cases |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fast, 1.32 V, −40°C | +28.502121 ns | +28.485407 ns | +28.415017 ns | +28.398301 ns | +0.143417 ns |
| Slow, 1.08 V, 125°C | +26.681607 ns | +26.643184 ns | +26.530835 ns | +26.492413 ns | +0.690946 ns |
| Typical, 1.20 V, 25°C | +27.838280 ns | +27.813145 ns | +27.722298 ns | +27.697163 ns | +0.343336 ns |

Every job retains the 50 ns clock, absolute 10 ns input/output budgets,
0.25 ns uncertainty, 5% timing derates and propagated clock tree. The clock
input retains its original driving cell and 0.15 ns clock-transition constraint.
The audit compares the effective SDC, exact port identities, raw reports and
clock observations. Annotation and constraint coverage reproduce the original
control, including its 128 unannotated clock loads; no timing exceptions were
added to make the cases pass.

The plan and source hashes were frozen before execution. Original control
slack reproduced within 0.0001 ns. All predictions matched. A report-parser correction described below did not
change the recorded outcomes; none of the solver jobs was rerun.

## Bounds and deliberate failure

The endpoint-cell tables use 1 ns and 1 pF units. Their input-transition axis
spans 0.0186–2.5074 ns. Eighteen output drivers have 0.001–0.3 pF load tables;
six have 0.001–0.6 pF tables. The main 20 fF stimulus produces **20.804–59.841 fF
total load**, including retained wiring capacitance. With 0.5 ns specified at
the ports, actual first-receiver transitions are **0.500183–0.500366 ns**.
Those changed interface points remain inside their table bounds.

A separate **500 fF block-load control** produces 18 capacitance violations
at every corner, plus 9, 18 and 9 slew violations at the fast, slow and typical
corners. It still reports positive setup slack. This is a useful rejection
control: positive setup slack alone is insufficient. That excessive load is
outside eighteen drivers' characterized tables, so its extrapolated timing
numbers are not used as a margin or an allowable operating point.

There is also a retained baseline limitation. All eighteen first input
receivers have at least one transition below the table minimum at the fast
and typical corners. The control and load-only cases retain these exceptions.
The explicit 0.5 ns cases have no exceptions among the measured first-input
receivers, output-driver input transitions and output loads. This is not a
claim that every internal timing arc avoids extrapolation. Replacing an input
source cell with a fixed transition also changes the source model; the slack
difference cannot be attributed solely to slowing a physical driver.

## Evidence and reproduction

The [experiment guide](../experiments/io_timing_envelope/README.md) contains
execution and restoration commands. The [result](../results/io_timing_envelope.json)
binds the frozen plan, all raw observations and the
separate archive `io_timing_envelope_evidence.tar.gz`, which is absent from
this checkout. The
[original restoration receipt](../results/io_timing_envelope_verification.json)
is retained for history. The [verdict follow-up](../results/io_timing_envelope_followup.json)
and [correction restoration receipt](../results/io_timing_envelope_followup_verification.json)
separate evidence integrity from engineering acceptance. They recheck the same
15 observations without executing OpenSTA.

One audit defect was found and retained: `report_net` separates positive
capacitance interval endpoints with a hyphen. The first parser treated that
separator as a minus sign. The affected clock/input capacitance ranges did
not enter the acceptance decision; output total loads were scalar values,
and the initial and corrected audits have identical results apart from the
auditor hash. Both versions and the correction are retained. The corrected
parser accepts only nonnegative ordered intervals. Eight guard tests
passed, including rejection of a changed clock, added false path, hidden raw
warning, enabled network, changed reference, missing endpoint report and
inconsistent metrics. Acceptance criteria and solver observations were unchanged.

A later review found a separate reporting weakness: the original restore
command returned success whenever the archived observations matched, even if
an experiment's engineering verdict was unfavorable. The standalone auditor
returns exit 2 for unmet engineering acceptance while keeping the results.
An explicit `--integrity-only` mode verifies intact evidence without claiming
engineering success. Regression controls include intact negative-slack data,
an intact missed capacitance control, prediction discrepancies and changed
RTL or clock settings. The original 39 MB archive and its receipts are unchanged.
The additive follow-up binds the current qualified source and the recorded Git
revisions; it does not pretend production RTL/config bytes were captured in
the original I/O run. All twelve original main cases still pass, and all three
excessive-load controls still reject as intended.

The restoration command additionally requires the exact historical observations.
It returns exit 0 for their verified, accepted result, or exit 1 for an integrity
or observation mismatch. The standalone auditor's exit-2 path is not reachable
through this fixed historical packet. New study outcomes belong in a separate
packet; they must not replace the original observations.

The later [source policy](../results/evidence_source_policy.json) records the
restoration wrapper's maintenance revision. Live documentation can change
without replacing an archive; the command reports its difference from the
retained prose. Archived bytes and executable source bindings are still checked.

The study gives additional evidence of margin for specified **internal block
interfaces**. It cannot establish pad/package drive capability, board signal
integrity, power integrity, metastability behavior or manufactured-chip
operation. Those still require appropriate models or eventual measurements.
The clock constraint for this historical run was 50 ns (20 MHz).
