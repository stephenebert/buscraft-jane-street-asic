# Repaired trigger on the routed circuit

This experiment loads the current **64-word MCP23017 trigger** into the exact
October CMOS5L routed netlist and independently checks its public wires. The
unchanged RTL runs the same histories as a fresh reference. The former 61-word
program runs as a known defective control on both implementations.

The plan is frozen before simulation in `plan.json` and `plan-freeze.json`.
There are 120 histories per firmware/implementation pair, or 480 executions:
84 recognition histories plus 36 short-read/transaction-lifetime histories,
at two bus rates and three phases relative to the 20 MHz core. This does not
repeat the native Linux driver demonstration or claim a new discovered bug.

## Reproduction

The ordinary reviewer package invokes this experiment in its existing offline
runtime. For a direct run **inside that runtime**, with repository source at
`/work` and a writable output mount at `/output`:

```sh
python -B experiments/repair_routed/run.py \
  --physical-inputs /work/experiments/repair_routed/physical_inputs \
  --output /output/repair-routed-01
python -B experiments/repair_routed/audit.py /output/repair-routed-01 \
  --output /output/repair-routed-01-independent-audit.json
```

Use a new output directory for each attempt. The runner refuses to replace
existing output and preserves failed attempts. It never starts Docker itself,
fetches dependencies, accesses hardware, or reads prior simulator results.
The reviewer runtime supplies Python and Icarus from the pinned OSS CAD Suite.

`run(physical_inputs, output)` is also a Python API. `audit(output)` independently
reloads all raw CSV files, verifies the actual loader, firmware and compile
inputs, then applies the existing recipe-preflight wire oracle without changing
that oracle. Invalid or missing evidence raises an error. A completed experiment
returns `status: passed` only when repaired RTL and routed cases all qualify,
all matching RTL/routed traces are byte-identical, and the known control fails
at least one lifetime case on each implementation.

## Physical inputs

`physical_inputs/` contains the exact final netlist, three IHP cell-model files,
the saved successful physical audit, a list of relative source paths and hashes,
and the IHP model license. It is approximately 3.6 MB. No private credentials or
runtime downloads are needed. The circuit and model bytes are pinned in the
independent auditor; a rebuilt but different netlist is rejected, even if it has
the same module name. The ten source/config/test inputs in the physical audit
must match the current source snapshot.

The netlist is byte-identical to both the audited flow output and submission
export. Only this netlist, the three standard-cell/I/O model files and the public
pin wrapper are compiled for routed runs. Behavioral production RTL is compiled
only in the separate reference runs. The testbench uses the public host loader,
with no hierarchical reads or writes of internal circuit state.

The IHP model files retain their original copyright headers and are redistributed
under Apache-2.0; see `physical_inputs/LICENSE-IHP`. The saved audit records
IHP-Open-PDK revision `2bbec755dc67ca3db0261c3d6163e15735d66710` and
LibreLane `3.1.0.dev3`. The netlist is generated from this project's Apache-2.0
production RTL. Retain these notices when copying the evidence bundle.

## Interpretation

This is **functional mapped-cell simulation without SDF**. The cell models use
`FUNCTIONAL` and `SIM`; ideal clock and input histories do not model extracted
wire delays, analog pads, physical wiring, power integrity or manufactured
silicon. The existing placement, routing and static timing audit is separate
support for those engineering constraints. Equality on this finite workload
is not a general circuit equivalence proof or a claim of debugging superiority.
