# Shorter-clock static analysis

This isolated supplement checks a specific review suggestion: whether the
existing routed block supports a shorter clock period under the same I/O
contract. It preserves Buscraft and keeps the unfavorable result: **20 ns
fails setup with the original absolute 10 ns input/output delays**.

Read [the findings](../../docs/archive/notes/clock-envelope-review.md) first. This is a
static re-analysis of an existing layout, not a fresh placement/routing run,
new operating-frequency rating, delayed gate simulation, or hardware test.

## Execute

Requirements: Python 3, Docker with the cached physical-flow image, the
retained pin-routing physical run, and its pinned CMOS5L PDK. Nothing is
installed or downloaded. The image must already be available:

```
sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a
```

From the repository root, replace the two asset paths with the retained local
paths. The output directory must not exist:

```sh
python3 -B experiments/clock_envelope/run.py \
  --physical-run /path/to/pin-routing-physical-02/runs/candidate \
  --pdk /path/to/pdk/ihp-sg13cmos5l \
  --output build/clock-envelope-fresh
python3 -B experiments/clock_envelope/summarize.py \
  build/clock-envelope-fresh \
  --output build/clock-envelope-fresh/audit.json
```

The 50 ns replay is the control. It must reproduce the retained setup/hold
results and constraint/annotation reports before interpreting the 20 ns
candidate. Both use all three original library corners and nominal SPEF RC.
External delays remain 10 ns, loads 6 fF, uncertainty 0.25 ns and timing
derates ±5%. The audit checks the effective SDC differs only in clock period.

`candidate_20ns_closed: false` is the observed experiment result, not a runner
error. Preserve it. `status: completed` means the audit completed; it does
not mean that both clock periods meet timing.

Each job retains its full log, command, environment, effective SDC, timing
reports and hashes. `explicit-register-paths.rpt` supplies a direct internal
path query because the inherited register-only summary can omit paths whose
endpoints have a worse input path. A `CLOCK_ENVELOPE_COMPLETE` marker and a
clean process return are both required. An execution error stops the runner
and leaves its partial output in place.

## Recorded run and licenses

`build/clock-envelope-01` used the cached LibreLane image, OpenSTA 2.7.0 and
unchanged routed assets. Runtime identity includes the OpenSTA executable
SHA256 and the exact LibreLane reporting/constraint scripts. These tools were
reused; this does not verify installation from newly downloaded dependencies.

The snapshot includes project-generated netlist/SPEF, unmodified CMOS5L timing
libraries from IHP-Open-PDK (Apache-2.0), and unmodified LibreLane scripts
(Apache-2.0, with embedded BSD notices where applicable). Keep their source
headers and the included license texts when distributing the evidence.
OpenSTA and the container binary layers are external prerequisites, not
bundled source artifacts. No simulator, placement or routing executable is
run by this experiment.

## Restore saved observations without physical-flow tools

This checkout includes the [six-job summary](../../results/clock_envelope.json)
and [restoration check](../../results/clock_envelope_verification.json). To run
the command below, supply the original `results/clock_envelope_evidence.tar.gz`
from the engineering workspace. It contains the inputs, scripts and reports.

```sh
python3 -B experiments/clock_envelope/restore.py \
  --output build/clock-envelope-restored
```

This checks archive identities and re-evaluates the saved measurements. It
does not rerun OpenSTA. The receipt says `solver_executed: false`. Actual fresh
solver execution uses the runner above with the cached runtime and recorded
physical assets; this supplement makes no fresh-dependency-install claim.
