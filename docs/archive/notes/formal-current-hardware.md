# Ownership and watchdog checks on the current hardware

The adopted 40 MHz core passes the ownership and watchdog checks at hardware
source `70a83593471526f08ad9c439b912162fde2e211c`. This is new solver execution
on the accumulator core, not an extension of the old core's proof by inference.
The production RTL, physical constraints and frozen engineering release are
unchanged by this work.

## Results

| Check | Result | What it establishes |
| --- | --- | --- |
| Ownership and loader gates | Three induction jobs passed, including the repeated ownership check used to challenge the mutants. | Exclusive logical pin ownership, atomic route changes and command gating in the real top and loaders, with arbitrary core outputs. |
| Core transitions | Seven universal binary transition jobs passed. | STOP release, expiry priority, countdown through PAUSE/WAIT/WAITPIN, released-state closure and countdown during the seven valid byte-operation classes. |
| Reachability and execution witnesses | Six bounded routing witnesses and seven actual-core RTL witnesses passed. | The retained routing examples and release paths are exercised; the added byte witness runs at an observed 25 ns period. |
| Deliberately broken copies | All twelve mutation-control executions detected the intended defect. | These include repeated ownership defects through different checkers, not twelve distinct bugs. The new control disables the watchdog during an accumulator load. |

The new byte witness uses public reset, program-write and START controls. It
loads a twelve-word loop, drives P2 low, executes all seven byte-operation
classes and consumes exactly 256 watchdog edges over 6.4 microseconds. ADD is
selected on the expiry edge. The core releases its directions, keeps the pin
latch stable, stops and faults without executing that ADD.

The corresponding mutation produces a concrete counterexample with its
assertion monitor active: an accumulator load changes a watchdog value of
2,049 to zero. That is an intentionally broken copy, not a defect found in
the production core.

## What changed in the test setup

The three inherited experiments bind an earlier source revision. The new
runner preserves their original files, then changes only source identities
and checksums in six copied plan files. Assertions, solver commands, time
limits and inherited controls remain unchanged. A prospective plan binds
the current RTL and the additional byte-operation check. Six preparation
tests reject changed source, changed assertions, weakened limits, reused
output directories and Python optimization that disables inherited assertions.

Attempt 01 passed the inherited checks and the new RTL witness, but its two
new SAT commands could not display an observation register removed by Yosys.
Attempt 02 adds a `keep` attribute to that register. The assertions and
acceptance criteria are identical. Both attempts, their exact inputs and the
failed logs are retained. See the [qualification notes](../../../experiments/formal_current40/qualification.md).

The [result receipt](../../../results/formal_current40_20261030.json) binds the raw
archive and independent review. Follow the [experiment instructions](../../../experiments/formal_current40/README.md)
to execute the checks with local Yosys and Icarus tools. Those tools were reused
for this run; no hosted build or fresh dependency installation was involved.

To inspect the retained run without executing a solver, first check the archive
SHA-256 against the result receipt, then use a new directory:

```sh
mkdir -p build
mkdir build/formal-current40-archive
tar -xzf results/formal_current40_20261030_evidence.tar.gz \
  -C build/formal-current40-archive
python3 -B -m experiments.formal_current40.run verify \
  --output build/formal-current40-archive/attempt-02
```

This verifies saved observations. The experiment's separate `prepare` and `run`
commands perform fresh solver and simulator execution.

## Limits

Formal transitions have no physical clock period. Ownership abstracts the
core's outputs; the watchdog checks use the actual core and full-width state.
Their combination is a scoped compositional argument, not a complete proof of
the chip, ISA arithmetic or arbitrary firmware. LIMIT can reload or disarm the
watchdog, and expiry requires a continuing clock.

The six inherited core witnesses retain their 50 ns simulation period. Only
the added byte witness uses 25 ns. Neither is SDF simulation or timing signoff.
The stopped-core closure preserves its existing pin/PC/shift/count scope; it
does not claim accumulator preservation. Pad behavior, CDC/metastability,
assembled hardware and silicon remain outside these checks.

The original [frozen-core formal report](formal-safety-review.md) and its
archives remain unchanged evidence for that earlier circuit. The
[current review guide](../../current-release.md) identifies the additive formal
supplement and updated write-up. The original 40 MHz package at `70a8359`
remains available with its matching Linux reproduction inputs.
