# Ownership and watchdog checks on the current core

This reruns the existing ownership, watchdog and follow-up checks against the
current 40 MHz core. The original experiment directories and frozen hardware
remain unchanged. Preparation keeps an original source copy, then adjusts only
source identity fields and their digests in six copied plan files. The change
manifest records those exact edits. Assertions, solver scripts, time limits,
mutations and inherited witnesses are reused without modification.

The expected inherited inventory is nine proof jobs, twelve witnesses and eleven
mutation controls. Some controls repeat an ownership defect under different
proof modes; this is not a count of distinct bugs. A separate byte-operation
check adds one transition proof,
one watchdog-disarm mutation and one public-control RTL witness. A timeout,
missing case or missing counterexample fails the run.

From the repository root, provide the local Yosys, Icarus and VVP executables:

```sh
python3 -B -m experiments.formal_current40.run prepare \
  --output build/formal-current40-20261030-01 \
  --yosys /absolute/path/to/yosys \
  --iverilog /absolute/path/to/iverilog \
  --vvp /absolute/path/to/vvp
python3 -B -m experiments.formal_current40.run run \
  --output build/formal-current40-20261030-01
python3 -B -m experiments.formal_current40.run verify \
  --output build/formal-current40-20261030-01
```

Use a new output directory for another attempt. Do not use Python `-O`; the
inherited checkers deliberately use assertions. Preparation does not run the
solvers. Every execution keeps its source snapshot, commands, logs, properties,
mutations and witnesses, including failed attempts.

The formal arguments are about sampled digital transitions, not clock speed.
The inherited watchdog witness retains its original 50 ns clock period even
though it uses the current core. The added byte-operation witness uses and
checks a 25 ns period. Neither observation is a timing signoff. Ownership proofs
abstract core outputs; watchdog assertions concern the actual core. Their
combination is a scoped compositional argument, not a complete ISA or end-to-end
system proof. No SDF, CDC, pad, package, thermal or silicon claim follows.
