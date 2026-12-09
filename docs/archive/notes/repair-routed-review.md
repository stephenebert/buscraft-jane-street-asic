# Current repaired firmware on the routed circuit

The current 64-word MCP23017 trigger passes the declared public-wire workload
on the exact October CMOS5L routed netlist. This closes the gap between the
new firmware repair and our older functional circuit evidence. Production RTL,
physical inputs, the repaired compiler and the existing wire oracle are unchanged.

The original 61-word program is retained as a known defective control. Its
short-read behavior still fails through the actual mapped circuit; the repaired
program handles those same transactions correctly.

| Loaded program | Fresh RTL cases qualifying | Routed cases qualifying |
|---|---:|---:|
| Current repaired program, 64 words | 120 / 120 | 120 / 120 |
| Original control, 61 words | 96 / 120 | 96 / 120 |

All **240 RTL/routed trace pairs are byte-identical**, including the 24 failing
control histories. There are **480 actual simulated case executions** across
the two programs and two circuit representations. The old program's failures
are expected controls, not hidden as passing qualification results.

The plan was saved and hashed before any DUT execution. Each group exercises
84 recognition histories and 36 transaction-lifetime histories: seven traffic
prefixes, presence/absence of the intended transaction, legal one-byte NACK
termination, subsequent target/unrelated traffic, STOP and repeated START, two
bus rates, and three phases relative to the 20 MHz core.

The bench loads every program through the public host handshake for every case.
It does not read or change internal DUT state. For the routed execution the
compiler receives only the exact routed netlist, three pinned IHP cell models
and the pin wrapper. RTL sources are compiled in separate reference executions.
The independent observer decodes raw public pins and reconstructs the valid
trigger window; expectations are not taken from the stimulus generator or from
the compiler.

## Reproduce or inspect

The [experiment README](../../../experiments/repair_routed/README.md) describes the
inner-container command and independent audit. Its [physical input bundle](../../../experiments/repair_routed/physical_inputs/manifest.json)
contains the exact circuit and cell models, with their license and provenance.
The final reviewer launcher runs this chapter in the same offline runtime as
the other demonstrations, and its evidence page links the commands, raw CSV
files, source hashes, full case results and successful historical physical audit.

The netlist SHA-256 is
`54b9607839f302b6cd075b8f638a54decf3c5d0062532b8bc0339e8d1264ec30`.
The repaired program digest is
`2871ad9dde2a1f9d5f7771623e27d781a74b24905dd3aa0786b17ae79aeb0dd6`.
The experiment checks that all ten audited production/configuration/test inputs
still match the successful October physical build. The saved report must equal
an independent reconstruction, including its deterministic evidence page. Nine
evidence checks passed: genuine report reconstruction plus rejection/detection
of a substituted netlist, a behavioral-RTL replacement in the routed compile,
a missing raw case, a removed event, changed loaded firmware, an overstated
viewer, a missing license binding, and a falsified saved summary. The event
control changes the public wire fields consistently, so its failure comes from
the decoded trigger requirement rather than a broken alias alone.

## What this establishes

The repaired image uses all 64 available instruction words. It can be loaded and
executed by this synthesized, placed and routed circuit, producing the expected
public-pin behavior in the declared workload. The known defective image does
not accidentally pass the same observer.

This is **functional mapped-cell simulation without SDF back-annotation**.
The IHP models use `FUNCTIONAL` and `SIM`. No sequential extracted-delay,
metastability, analog-pad, board or manufactured-silicon claim follows from
these results. The existing placement/routing/static-timing audit is separate
evidence and has not been rerun or expanded by this experiment. Finite trace
equality does not establish general equivalence or superiority over another
project's debugging tools.
