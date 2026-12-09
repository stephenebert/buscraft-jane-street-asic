# Replay SPI recovery and UART on the qualified circuit

Acceptance plan recorded on 2026-10-10, before routed experiment execution.
The engineering baseline is flex-v3 `39baefd6d366a2acd9d109141b951e8599530738`;
the SPI firmware supplement is `1344345a4bc08b3b7bd05571d2e3127c7087167e`.
Preserve both, their evidence and the baseline release ZIP. The repository
remains private. This work changes no RTL, firmware, physical constraints or
qualified layout.

## Question and fixed inputs

Does the exact qualified routed circuit reproduce the SPI recovery and
simultaneous UART observations from the same programs and external stimulus
on RTL, including the original unfavorable controls and timing observations?

- Use the final `tt_um_stephen_ebert_flex.nl.v` export with SHA-256
  `a2e9e592a68e114d3f5daf34e1c95585e80f6bb964d04e5b526b6b6575c2d061`.
  Verify it against the baseline physical qualification record; verify the
  complete functional cell-model set against the retained model identities.
- Compile the unchanged public-port fixture separately with baseline RTL and
  with the netlist plus cell models. The gate compile must contain no RTL
  implementation. Record compilation inputs, flags, commands and hashes.
- Use the unchanged SPI firmware, UART generator, stimulus schedule and auditor
  from the SPI supplement. The new orchestration and this plan are separately
  snapshotted and hashed. Use a fresh output directory; keep failed attempts.
- The original [plan](plan.md) and 32-clock timing contract stay in force.
  A development subset is not qualification and must be labeled accordingly.

## Full comparison

Run the same 55 simulations on each implementation: eight full accepted
SPI/UART runs (both engine assignments, phases 1/13/27/49 ns), eight isolated
UART references, the original program's supported-frame positive control,
two release-failure controls, and 36 timing-characterization runs. The smaller
timing sweep does not establish a faster supported rate.

Require all accepted cases to pass the existing public-pin auditor. Compare
concurrent UART with its isolated reference separately for RTL and gates,
including decoded framing and the entire output-latch/output-enable waveform.
The original one-shot program must retain its correct supported reply and
expected PAUSE status. Both release-failure controls must still fail the
release bound. Retain timing-sweep failures instead of removing them from the
report. Classify these outcomes separately from qualification failures.

For every RTL/gate pair, require equal program images, stimulus and schedule,
observation epoch, observation end and final status. Compare all recorded
public signals (`pins`, `oe`, `ext`, `inputs`, `status`) at exact recorded
timestamps throughout the observation interval. Record raw byte equality.
If the event simulators emit redundant consecutive rows with identical signal
states, those rows alone may be coalesced, retaining the first state and
checking the interval endpoints separately. Record the row counts and the
exact comparison used. No tolerance, time shifting, prefix-only comparison,
unknown-value substitution or suppression of changed states is permitted.
Unknowns in the captured post-initialization interval reject the comparison.
Require the independent SPI audits to agree as well as the traces.

Reject qualification on a missing run, failed accepted case, vanished negative
control, mismatched trace/audit, input drift or wrong netlist/model identity.
Keep the discrepancy and its raw observations; any repair needs a new attempt.

## Scope

This is functional gate simulation without SDF. The monitor records settled
public changes with the existing 1 ns observation delay. The experiment starts
its trace after initialization; it is not a new arbitrary-power-up test.
Passing supports execution of these programs on this mapped circuit under the
declared digital contract. It does not re-run placement, routing, static timing
or precheck, establish electrical timing, or guarantee manufactured hardware.

Retain an independently restorable supplement with source, raw observations,
audit results, comparison results, tool identities and reproduction commands.
Keep the original release archive unchanged and identify the supplement
separately in the project documentation.
