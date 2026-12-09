# Reply-sequence decision checks

This experiment keeps the production circuit and firmware generator unchanged.
The fixed 84-word, three-frame hold-last image is generated from the current
production source. The actual `flex_core` executes it in all checks.

## Claim before execution

Prove conditional decision lemmas, not arbitrary complete SPI transactions:

1. With this fixed image and no host writes, the committed index (`received`)
   can change only at its restart or commit instruction.
2. Every firmware CS-abort branch reaches the released wait state without
   changing any valid initial index (0, 1 or 2).
3. From the final-bit decision checkpoints, bounded, explicitly chosen event schedules complete
   exactly once, preserve the index on an extra clock, and hold the final frame.
4. START on a stopped core clears the index and reaches the released wait state.

The branch and tail checks initialize the core at explicitly stated internal
checkpoints. Their correctness is conditional on reaching those checkpoints with
consistent state. They do not prove that every arbitrary external pin history
reaches the right checkpoint. A core-port RTL witness uploads the same
image and exercises real 31-, 32- and 33-edge transactions, abort, hold-last and
restart, making checkpoint reachability visible without forcing internal state.

## Scope and sensitivity

Use constant program storage in the formal environment, preserving the original
core's execution logic. Formal program initialization, serial-loader behavior, peer-engine
isolation and physical timing are outside these lemmas. Binary SAT semantics do
not model metastability. Formal steps have no nanosecond interpretation. The core-port witness bypasses the serial loader and top-level pin routing. It
uses 25 ns clocks and the documented 3.2 us SPI half-period.

Each positive bounded assertion job also needs a satisfying completion witness;
missing witnesses fail acceptance. Three deliberately incorrect firmware images
must fail the same relevant properties: abort jumps to commit, commit increments
by zero, and extra-clock exit jumps to commit. Retain counterexample traces.

Plan: prepare the exact source snapshot and tool hashes first; run the solver jobs only after the full Linux acquisition experiment completes.
Individual solver jobs have a 120-second timeout, with no automatic retries.
Every failed attempt remains in its own directory. No physical flow, hosted
workflow, spending, repository visibility or original evidence is changed.
