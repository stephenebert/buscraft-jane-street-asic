# Qualification attempts

Attempt 01 is retained at `build/formal-current40-20261030-01/attempt-01`.
The inherited ownership, watchdog and follow-up groups passed. The new byte
witness also passed, including its observed 25 ns clock and expiry edge.

Both new SAT jobs stopped before solving with:

```
ERROR: Failed to parse show expression `byte_previous_instruction'.
```

Yosys had removed that observation-only register because no assertion consumed
it. This was a harness trace-selection failure. It produced no counterexample
and establishes no chip defect or successful proof for those two jobs.

Attempt 02 preserves the register with a `keep` attribute so the unchanged
trace command can show the instruction in the mutation counterexample. No
assertion, assumption, solver command, mutation, time limit or acceptance rule
changes. The production core and original experiment files remain unchanged.
The new prospective plan records the changed observer hash. Attempt 01 keeps
its original plan, observer, logs and failed result.
