# Core STOP and watchdog checks

This supplement checks the unchanged Buscraft core. It does not change the chip or
claim unconditional termination of an arbitrary program.

Five SAT jobs prove a single transition for **every binary core state and input**:

- STOP releases this core's directions, stops execution, clears status/counter,
  and preserves the output latch.
- At watchdog value 1, active execution releases directions, preserves the latch,
  stops, unpauses and faults. This takes priority over RESUME and host writes.
- Values greater than 1 decrement through PAUSE, WAIT and valid WAITPIN, including
  unconstrained host write/resume controls. WAITPIN may be satisfied or blocked.

Reset, disable and CLEAR precede STOP. All four precede watchdog expiry. The
assertions state those priorities in their preconditions. No assumptions constrain
core inputs. Arbitrary binary initial state is used, including the actual 128x16
program memory; the watchdog remains 20 bits. These are universal transition
proofs, not reset-reachable state proofs or full-ISA verification.

The harness adds observational registers and combinational assertions. Yosys
checks two frames: frame 1 supplies arbitrary defined binary core state; frame 2
checks its successor with the saved condition and values. Only the monitor-valid
bit is initialized. No design register is forced to zero. Each generated model,
instrumentation diff and exact solver script is retained.

Four separate source-copy mutations must produce counterexamples with the monitor
enabled in frame 2. Mutation is applied to a uniquely matched site in the pristine
core **before** adding the identical monitor. Controls change the STOP latch,
retain directions on fault, skip PAUSE decrement, or let RESUME bypass expiry.

Six deterministic RTL witnesses additionally load programs through public core
controls after reset, drive P2 low and exercise STOP; PAUSE, WAIT and WAITPIN expiry;
RESUME at the expiry edge; and repeated LIMIT reloading. The expiry traces must
show all 257 counter values from 256 down to 0 across exactly 256 edges. These are
RTL simulation witnesses, not formal reachability proofs. The simultaneous paused
host-write strobes deliberately stress the core interface; they do not model one
serial-loader transaction. A final witness keeps reloading LIMIT for 700 execution
cycles, showing why the proof makes no unconditional eventual-expiry claim.

## Reproduce

Use Python 3, Yosys with `chformal -lower` and SAT support, and Icarus Verilog.
The recorded run binds wrapper and `libexec` tool hashes, versions, source hashes,
raw logs, counterexample VCD/WaveJSON and witness VCD/CSV. Each child process has a
120-second timeout. Supply explicit executable paths; this runner does not install
tools or use cloud services.

```sh
python3 experiments/formal_watchdog/run.py \
  --yosys /path/to/oss-cad-suite/bin/yosys \
  --iverilog /path/to/oss-cad-suite/bin/iverilog \
  --vvp /path/to/oss-cad-suite/bin/vvp \
  --output build/formal-watchdog-fresh
```

The output must be new. To rerun a retained source snapshot, run its saved
`experiments/formal_watchdog/run.py` with `--source /path/to/run/source` and a new
output directory. The runner validates the frozen plan and core hash and executes
only copies in its newly saved snapshot.

Yosys structural checks must also pass, with no warnings.
Success requires five proof passes, four expected mutation counterexamples and
six passing RTL witnesses. The record's `result.json` reports failures as well as
successes. See `qualification.md` for the preliminary harness checks and mistakes.

The claims concern sampled digital state. They do not prove pad timing, analog
behavior, startup without reset clocks, continued clock delivery, whole-system
liveness, or release of the other engine's pads. LIMIT can reload or disarm the
watchdog. Clock stopping, reset, disable, CLEAR and STOP change the premise.
