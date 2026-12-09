# Ownership invariants from reset

This supplement proves the ownership rules in the unchanged Buscraft top and both
loaders. It closes a gap in the earlier routing-cone checks, which assumed valid
ownership at their inputs. It does not replace the core, watchdog, electrical or
physical-design tests.

Run with Python 3 and Yosys (tested with the local OSS CAD Suite Yosys 0.69+75):

```sh
python3 -B experiments/formal_ownership/run.py \
  --yosys /path/to/oss-cad-suite/bin/yosys \
  --output build/formal-ownership-fresh
```

The output directory must be new. To reproduce an archived source snapshot, use
its copy of this runner and pass `--source /path/to/saved/source`. This reads the
saved RTL and harness rather than the current checkout. Each run checks the
frozen plan digest and baseline RTL hashes, snapshots all inputs, records the
Yosys wrapper and underlying executable hashes, and retains generated models,
scripts, logs, witness vectors and counterexamples. Unexpected Yosys warnings or
an attempt exceeding 120 seconds fail the run. `--mode proof` runs just induction;
only the default `--mode all` includes witnesses and mutation controls.

## What is proved

The actual top, two loaders, request synchronizer, engine selection, reset
qualification, route registers and owner registers remain in the model. The two
cores are replaced with unconstrained outputs: their status, data and direction
bits may change independently every step. This overapproximation excludes no
real core behavior; no assumption of valid ownership is supplied.

The sole environmental assumption for induction is an asserted reset on the
initial sampled step. After that, reset, enable and all host fields are arbitrary.
The host need not hold a well-formed transaction. Yosys treats each time step as a
clocked transition; `async2sync` converts asynchronous reset for this sampled
digital model. These are not claims about metastability, transient pad glitches,
reset recovery/removal timing or physical reset pulse widths.

The assertions are proved together by temporal induction, with a checked base
case. Passing is an unbounded result in this model, not a finite trace sweep.
The invariant covers:

- At most one logical owner of each physical pad, including reservations within
  the same engine.
- Registered owners equal an independently written decode of active descriptors.
- Reset or disable restores the default descriptors and owners. Otherwise they
  stay stable unless the selected loader accepts an atomic commit.
- Only one engine can commit in a cycle; a commit requires the complete selected
  command, a stopped engine, no loader error and no descriptor conflict.
- Rejected conflicting/running/error commits retain active descriptors and set
  the loader error.
- Input-only mappings have no owner bits and contribute no output enable, even
  under arbitrary core direction values. Inactive public outputs are masked.

## Nonvacuous examples and bug controls

Six bounded witnesses use explicit request toggles through the real host
synchronizer and both loaders: remap each engine, reject a peer reservation with
its DIR bits zero, reject an intra-engine duplicate, accept shared input-only
aliases, and transfer pad 4 from engine 1 to engine 0 after engine 1 releases it.
Their vectors and SAT models are retained. These demonstrate reachability in the
routing/loader abstraction. The shared-alias case also sets every abstract DIR
bit while core status is stopped: that deliberately conservative mask stress is
not claimed to be a state reachable by actual core firmware.

Two copied-RTL defects must produce ownership/decode counterexamples: removing
conflict rejection in the loader and updating engine 1's owner flops from engine
0's shadow descriptor. The same host vectors must pass on unmodified RTL.
The original source files are never edited. A counterexample is success only for
these explicitly labeled controls, not for the baseline.

## Development attempts retained

- `formal-ownership-01`: a harness error used unsupported hierarchical loader
  references. Yosys made them implicit undriven wires and found a counterexample.
  Observer-only loader ports fixed the harness; no design change was made.
- `formal-ownership-02`: corrected joint induction passed at length 2.
- `formal-ownership-03`: induction passed, but cover/control query wires were
  removed as unused after assertion removal. The bounded checks failed to parse
  their targets. `keep` attributes preserve those observer wires.
- `formal-ownership-04`: induction, five witnesses and two paired bug controls
  passed. The final run adds an explicit cross-engine ownership handoff and this
  documentation, retaining the earlier attempts.

The evidence is a small formal supplement to the existing engineering record.
It is not a proof of the complete chip, all firmware or physical operation.
