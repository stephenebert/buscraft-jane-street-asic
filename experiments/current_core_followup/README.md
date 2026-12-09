# Current-core boundary follow-up

This small check addresses four gaps left by the earlier instruction replay:
RX copying and reversal, a disabled watchdog, individual paused-host strobes,
and attempted program writes during execution or PAUSE. The unchanged production
core is compared with the same independent numeric instruction model used by
the earlier replay. The earlier runner, plan, sources and evidence are preserved.

| Additional check | Count | Scope |
| --- | ---: | --- |
| RX copy and reversed copy | 512 instruction transitions | Every RX byte through both operations; TX and accumulator start with distinct values. |
| Disabled-watchdog controls | 6 clocked cases | Executing ADD, waiting, PAUSE, stalled WAITPIN, LIMIT zero and explicit LIMIT rearming. |
| Individual host strobes | 6 clocked cases | TX, PC and loop-counter strobes separately, both paused and executing; the other registers must retain the expected values. |
| Active program-write guards | 4 clocked cases | Running or paused, against valid and invalid target slots; both data and validity must remain unchanged. |
| Stopped readback observations | 4 combinational cases | Observe those target slots after constructing a stopped state, without another clock edge. |
| Deliberate circuit defects | 8 rejected variants | Watchdog wrap from zero, three crossed host strobes, two removed write guards, and two RX bit swaps. |
| Disabled-watchdog property | 1 proof, 1 counterexample execution | Universal binary transition with zero budget, excluding a LIMIT that actually executes. |

The twenty controls comprise sixteen clocked cases and four combinational checks.
The formal counterexample reuses the watchdog-wrap variant, so it is not a ninth
mutant. All defects must compile and then fail through the intended state or
property mismatch. A failed compiler, solver warning, crash or timeout never
counts as defect detection.

## Run

Use Python 3.10+, Icarus Verilog/VVP and Yosys with SAT support. An exported source
tree is sufficient; Git, network access, Docker and private artifacts are not
required. From the repository root, use a new output directory:

```sh
python3 -B experiments/current_core_followup/run.py \
  --output build/current-core-followup-new \
  --iverilog /absolute/path/to/iverilog \
  --vvp /absolute/path/to/vvp \
  --yosys /absolute/path/to/yosys
```

A passing report requires 512 RX transitions, twenty controls, eight compiled
and rejected variants, one successful property proof and an enabled property
counterexample from the watchdog-wrap variant. `report.json` binds the copied
inputs, commands, logs, compiled executables and tool identities. The pinned
plan fixes acceptance and source hashes; it is not independent authentication
of itself. Compiler and runtime wrappers and version output are recorded, not
all transitive tool dependencies.

## What the proof says

If the sampled binary core state is running with a zero watchdog, the next
watchdog is still zero unless an instruction can execute and that instruction
is LIMIT. A paused or waiting engine cannot execute LIMIT. Reset, disable,
CLEAR and STOP are outside the antecedent. There are no added input assumptions,
and the assertion observes the unchanged core statements. The counterexample
must show the property enabled, a previous watchdog of zero and a nonzero next
watchdog; its JSON and VCD traces are retained.

This is one transition property, not a proof that arbitrary programs terminate
or a reset-reachability claim. The simulation starts from constructed states,
including internal synchronized inputs. It does not exercise the serial loader,
pin router, synchronizer metastability or every input history. Its 10 ns clock
is a scheduling choice, not an operating-frequency qualification. No SDF, board
or silicon measurement is added.

The [preceding current-core report](../../docs/archive/notes/current-core-verification.md)
retains its separate 1,311,232 instruction transitions, 32 controls and twelve
mutants. Some scopes overlap, so the counts are not a combined coverage total.
