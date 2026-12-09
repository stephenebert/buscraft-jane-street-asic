# Current diagnostic-core release and ownership checks

This additive runner binds the existing ownership, STOP, watchdog and released-state
checks to the exact current diagnostic circuit. It preserves the original
`formal_current40`, `formal_watchdog`, `formal_followup` and `formal_ownership`
experiments and their evidence.

Preparation copies source into a new output directory, then changes exactly ten
copied files: six source-identity files, the core abstraction's output interface
for readback, the byte checker's expected core hash, and two copied witness declarations for
the new unused readback outputs. All 37 abstract output
bits remain independent unconstrained values. Properties, SAT scripts, mutation
operators, time limits, witness stimuli and assertions remain unchanged. The byte
trace observer checks the recorded host address while stopped, because diagnostic
readback uses that address instead of the PC. It also requires that address to
remain at the final uploaded word throughout the countdown. The adaptation diff is
part of the evidence; a mismatch fails preparation.

```sh
python3 -B -m experiments.formal_current_diagnostic.run prepare \
  --output build/current-formal-new \
  --yosys /absolute/path/to/yosys \
  --iverilog /absolute/path/to/iverilog \
  --vvp /absolute/path/to/vvp
python3 -B -m experiments.formal_current_diagnostic.run run \
  --output build/current-formal-new
python3 -B -m experiments.formal_current_diagnostic.run verify \
  --output build/current-formal-new
```

Use Python 3.10 or newer and the documented local Yosys/Icarus tools. Source ZIPs
are supported because the runner uses captured bytes and does not require Git.
Do not use Python optimization: inherited assertions remain part of acceptance.
Every attempt needs a new output directory. Keep failed attempts.

Acceptance requires ten proof jobs, thirteen witnesses and twelve mutation-control
executions. The mutation executions include repeated ownership defects in different
proof modes; they are not twelve distinct bugs. Compiler errors, missing cases,
timeouts and absent counterexamples fail the run.

Ownership proofs retain the actual top, loaders, synchronizer and route state,
but abstract core outputs. STOP, expiry, PAUSE/WAIT/WAITPIN countdown, released
closure and byte-operation countdown use the actual current core with full-width
state and memory. These are scoped digital properties, not complete ISA arithmetic
or arbitrary firmware correctness. Only each assertion's stated precondition
limits its universal transition claim. Watchdog expiry requires continuing clocks;
LIMIT can reload or disarm it. Released closure does not claim accumulator preservation.

The inherited core witnesses run at 50 ns; the byte witness separately observes
25 ns. Formal proofs have no physical clock period. No SDF, metastability,
electrical, board or silicon qualification is claimed.
