# MCP23017 application replay on the final ASIC netlist

This closes a specific coverage gap: the source-grounded Linux diagnostic-read
demonstration previously ran through behavioral RTL, while the final CMOS5L
netlist had the general protocol suite. This runner applies the existing
17-scenario application workload to the exact October 1 final routed netlist.
It does not change the production design, firmware, native Linux excerpts,
host/control behavior, pin harness, workload, or application assertions.

Run from the repository with the existing local Python environment and saved
offline evidence:

```sh
.venv/bin/python experiments/mcp23017_gate_replay/run.py \
  --output build/mcp23017-gate-replay-01
```

Use a new numbered output on every attempt. The runner refuses existing outputs
and leaves unsuccessful attempts inspectable. It requires the downloaded
October 1 physical evidence, the original MCP23017 RTL evidence, three pinned
CMOS5L cell-model files, Icarus/cocotb, and the cached Linux excerpts/license.
It neither downloads sources nor accesses hardware.

Before simulation it validates the current production inputs against the hosted
physical audit, binds the final netlist to the identical submission export, and
checks the original passing RTL receipt and its input/artifact hashes. Only the
three PDK models, mapped netlist, and ordinary pin testbench enter compilation;
behavioral production RTL is never compiled in this replay. Source snapshots,
commands, tool hashes/versions, plan, native build and raw traces are retained.
The original RTL run predates a launcher-only `--icarus-bin` option. The replay
pins both complete checker versions and checks that its reused workload,
assessment and program-description functions are AST-identical. All other
application inputs must remain byte-identical to that RTL run.

Acceptance is fixed before execution: all 17 scenarios and 469 existing checks
must pass; observations and full parsed traces must equal the saved RTL run.
Byte identity of each trace is reported separately. The existing independent
receipt auditor then checks the new evidence and its 16 deliberate corruptions.
Both `report.json` and `validation.json` must say `passed`. The first report is
kept immutable during the independent audit so its recorded hash remains useful.

The result is **functional mapped-cell evidence without SDF**. The clock and
external pins use the same ideal digital timing as the RTL experiment. This is
not extracted-delay simulation, transistor/pad or board modeling, a complete
Linux kernel test, general RTL/netlist equivalence, a hardware measurement, or
proof of comparative debugging advantage. The saved place-and-route/static
timing evidence remains the separate source for timing and layout claims.
