# Formal review follow-up

This separate supplement addresses two narrow review questions without changing
Buscraft or rewriting the earlier formal archive.

## Ownership mutation controls use the induction checker

The first experiment applied copied-RTL mutations only to separate directed,
bounded checks. This supplement also runs those same two mutations through the
original ownership assertion set and unconstrained temporal-induction model.
The actual top and loaders remain; core outputs are arbitrary each step. Only an
initial sampled reset is assumed. There are no prescribed host transactions.

All three variants use `-seq 2 -tempinduct -maxsteps 12 -timeout 100 -set-assumes
-prove-asserts`, matching the original induction settings. The baseline uses
`-verify`; mutants use `-falsify` to request an actual failure. Observer output
selection changes only which signals appear in the retained model.

A mutation passes the control only if Yosys finds a real **base-case**
counterexample from reset and the saved model shows the intended defect:

- Removing the conflict gate permits a commit with its conflict flag asserted.
- Updating engine 1 owners from engine 0's shadow breaks owner coherence and
  exclusive ownership.

Induction nonconvergence, solver timeout and elaboration errors are failures,
not successful bug detection. The frozen plan allowed a maximum depth of 32;
the final run needs only the original ceiling of 12.

## Stale commands after STOP or expiry

Two additional pieces establish a limited compositional argument:

1. With the real top and loaders, additional unbounded assertions prove that
   RESUME requires PAUSE and no loader error. TX, PC and COUNT writes also require
   a staged argument; PC's high bit must be clear and COUNT must be nonzero.
   Command framing and reset/enable gates remain checked. STOP cannot coincide
   with START, RESUME or these write strobes. Removing the PAUSE gate or staged
   argument gate must produce a reset-reachable counterexample.
2. A universal binary transition proof uses the actual core, including its full
   program memory and 20-bit watchdog. From a released stopped state
   (`running=paused=0`, `directions=0`), every transition without START remains
   released and stopped, regardless of stale RESUME/TX/PC/COUNT inputs. Outside
   reset, disable, CLEAR and STOP, stale writes also preserve PC, shift register
   and count. A copied core that treats RESUME as START must demonstrably restart
   from that released state.

The earlier core supplement separately proves that STOP and watchdog expiry
enter the released stopped state with the documented reset/CLEAR priorities.
Together, those entry results and this closure proof support continued release
until an explicit START. This is **not** an end-to-end temporal proof of the full
loader, core and firmware together. A new START is intentionally allowed to run
again; this does not provide transaction generation numbers or protect against
an obsolete command arriving during a later, newly started PAUSE.

## Reproduce

Use Python 3 and Yosys with SAT and `chformal -lower` (tested with the recorded
local OSS CAD Suite Yosys 0.69+75). The runner uses no cloud or network services.

The frozen plan binds the original source snapshot, including its documentation.
Restore that snapshot first so later wording changes do not prevent a replay:

```sh
python3 -B experiments/formal_followup/verify.py \
  --output build/formal-followup-inputs
python3 -B experiments/formal_followup/run.py \
  --source build/formal-followup-inputs/final/source \
  --yosys /path/to/oss-cad-suite/bin/yosys \
  --output build/formal-followup-fresh
```

Both output directories must be new. The first command checks archived identities
and outcomes without running a solver. The second performs fresh solver execution
on the exact saved inputs. Every dependency, including the unchanged original
ownership runner and properties, is copied into the new run's source snapshot.
Plan and original source hashes must match. Tool wrapper, underlying executable,
models, exact scripts, logs, VCD and WaveJSON counterexamples are retained.

Success requires three baseline proofs and five mechanism-checked counterexamples.
Each child process has a 120-second wall timeout; warnings are rejected.
For these models Yosys sometimes writes invalid JSON escapes in internal signal
names. Its raw file is preserved. The runner creates a separate normalized JSON
file that escapes only name strings; waveform values remain unchanged. Both the
solver's base-case marker and the observed failing mechanism are checked.

The claims concern sampled binary digital state. They do not establish physical
reset timing, asynchronous CDC safety, analog pad behavior, full-chip liveness,
or absence of other bugs. The chip and previous evidence remain unchanged.

## Audit the archived results without installing a solver

```sh
python3 -B experiments/formal_followup/verify.py \
  --output build/formal-followup-restored
```

This standard-library checker verifies the archive inventory and all retained
files, reconstructs the models from their saved sources, checks solver scripts
and logged outcomes, and repeats the counterexample mechanism audits. It also
checks that the separate saved-source execution used identical inputs and had
matching outcomes. **Restoration does not run Yosys or create a new proof.**
The initial diagnostic attempts remain in the archive with their recorded
limitations. The verifier and this packaging explanation were added after the
final proof run; they are separately bound as auditor sources.
