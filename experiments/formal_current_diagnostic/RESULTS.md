# Current diagnostic-core proof results

All **10 formal jobs, 13 witnesses and 12 mutation-control executions pass** on
current core `99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5`
and its exact loader/top. The source base is `d61ff593`; captured hashes bind the
new harness independently of that pre-harness commit. Production RTL and the
frozen engineering baseline remain unchanged.

| Group | Passing jobs | Scope |
| --- | ---: | --- |
| Ownership, loader gating and ownership follow-up | 3 formal jobs | Induction over real top/loaders with unconstrained core outputs |
| STOP, expiry and countdown | 5 formal jobs | Actual core; universal binary transitions with explicit preconditions |
| Released-state closure | 1 formal job | Actual core's existing pin/PC/shift/count scope |
| Byte-operation countdown | 1 formal job | Actual core; watchdog decrement during seven valid byte-operation classes |
| Reachability and core execution | 13 witnesses | Six ownership witnesses, six public-core scenarios and one byte scenario |
| Deliberately broken copies | 12 control executions | Required counterexamples; some ownership defects repeat across proof modes |

All inherited formal assertions, SAT scripts, mutation operators, limits and
witness stimuli/assertions remain unchanged. The current output interface and
source identities required exact changes in copied files. The byte trace auditor
checks the new stopped-fetch selector and additionally requires the recorded host
address to remain at the final uploaded address throughout countdown. Every
sample still has an expected instruction value. It never treats a compilation
error as a mutation detection.

The byte witness observes a 25 ns period and exactly 256 watchdog edges. At expiry,
ADD `0x4600` is preempted, directions release, execution stops and faults, and the
accumulator and pin latch remain stable. Once stopped, the diagnostic fetch uses
host program address 11; the recorded word becomes `0x3003`, while PC remains 6.
The inherited witnesses retain their 50 ns period. Formal proofs themselves have
no physical clock frequency.

Twelve focused preparation and trace-control tests pass under Python 3.13.5.
They reject changed source, changed assertions, weakened copied plans, restricted
abstract outputs, reused output directories and Python optimization. Deliberate
corruption of the active instruction, stopped instruction, or the stopped
address and instruction together is rejected. The real recorded trace passes.

## Retained attempts

1. Attempt 01: formal jobs and mutation counterexamples passed, but seven
   historical wildcard-port witnesses failed compilation because they lacked
   names for the current core's two diagnostic outputs.
2. Attempt 02: adding two unused output wires to each copied witness let all
   witnesses execute. The byte witness passed its RTL assertions, but its old
   Python observer expected a PC-based instruction even after the core stopped.
3. Attempt 03: the observer was corrected to the recorded running/stopped fetch
   selector; all checks passed. Negative trace controls reject corrupted data.
4. Attempt 04: the same checks passed from a fresh preparation after correcting
   the wrapper's explanatory docstring. This is the final source-bound run.

The first preparation test invocation also used a mistaken `.vh` fixture suffix;
the failure and corrected tests are retained. The first pytest command selected
an interpreter without pytest; the final tests used an existing local installation.
No circuit defect was found in these runs. Earlier failed observations remain
failed and are included with the final result.

## Interpretation

The older `formal_current40` receipt remains evidence for the preceding
accumulator core. It does not silently qualify this later diagnostic circuit.
This new run supplies the exact-source binding for the inherited properties.
Ownership abstracts core outputs; core transition checks use the real core and
full-width memory. These arguments do not prove complete ISA arithmetic,
instruction-memory validity, every program, or all reachable system histories.
Released closure does not assert accumulator preservation. LIMIT can reload or
disarm a watchdog; expiry requires a continuing clock.

Local tools were reused, not freshly built. No SDF, metastability, electrical,
board or silicon qualification follows. See [the runner instructions](README.md)
and the [combined verification receipt](../../results/current_core_verification_20261105.json)
for commands, hashes and retained logs.
