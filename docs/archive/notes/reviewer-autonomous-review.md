# Autonomous race: routed replay and reviewer handoff

October 3, 2026. Both tasks in the [declared plan](reviewer-autonomous-plan.md)
passed. The [completion receipt](../../../results/mcp23017_autonomous_handoff.json)
binds the executed sources, artifacts, independent reviews and preservation
checks. These are implementation and reproduction results; no comparative
superiority or measured silicon result follows from them.

## Routed circuit

The exact netlist from the passed October CMOS5L flow reproduced all 36 frozen
autonomous MCP23017 cases. An independent auditor decoded 136 register reads
from 13,560 public-port states and rejected six corrupted receipts. The entire
observations file is byte-identical to the original RTL experiment:
`1baaa3439f317d61aeb337839bac5a76b4cd82443a49a58c89d816f21396860c`.

Compilation used only the audited routed netlist, three pinned IHP cell models
and a public-port wrapper. Behavioral production RTL was not a simulation input.
The netlist SHA-256 is
`54b9607839f302b6cd075b8f638a54decf3c5d0062532b8bc0339e8d1264ec30`.
Current production and physical-flow inputs match their recorded identities.

This is zero-delay functional cell-model simulation with `FUNCTIONAL`/`SIM`,
without SDF. It does not validate analog pads, metastability, physical MCP23017
behavior or fabricated silicon. The same bounded digital peer and native Linux
handler excerpts retain their transport, mutex and service shims.

Authoritative completion is `build/mcp-autonomous-mapped-01/completion.json`.
It binds `audit.json`; the immutable `report.json` records the earlier
simulation/equality stage. Keep all three, source snapshots, compiled inputs,
native corresponding source and notices together.

Five original launcher guards reject incorrect inputs or an existing output.
A subsequent notice-packaging fix makes future runs automatically copy the
full pinned IHP Apache license and cell-model attribution. Run01 already has
the same material in `supplemental-notices/`. The update passed six negative
guards and four packaging checks; an AST comparison verifies unchanged
simulation functions after removing the three notice-related additions.
Run01 used launcher `722a66d0…`; current launcher `23ef25bc…` was **not** given a
new simulation claim. The separate update receipt preserves both versions.

## Fresh reviewer command

The normal command passed all five demonstrations:

| Application | Result |
| --- | --- |
| Autonomous MCP23017 race | 36 cases; 136 independently decoded reads; observations identical to original RTL and mapped replay |
| EEPROM breakpoint | 18 cases and source/pin audits |
| MCP23017 interrupt-effect breakpoint | 17 cases and 16 rejected receipt corruptions |
| SPI | Existing capability, firmware-repair and altered-input checks retained |
| UART | Existing 51,536-observation study and negative controls retained |

The executed command was `./demo/reviewer/run.sh --output` followed by the
absolute path to `build/reviewer-autonomous-clean-01`. Its working directory
was the isolated private preparation clone at
`build/reviewer-autonomous-preparation-01/source`, commit
`1bc1275bc4f63eac54ada1e2a1ec7922292c4ad7`.

That commit contains a declared 23-file overlay on main commit `57e7800`.
The wrapper made another clean, full-history checkout with no Git remote.
Historical declarations `c8b3645` and `4c62b91` are present. This explicit local
snapshot lets the full reproduction run without committing unrelated changes
or modifying the main checkout's HEAD/index. Later documentation and the
mapped-only notice fix are distinct from that tested runtime snapshot.

The runtime is pinned Linux ARM64 on the Apple-silicon laptop. Image preparation
can download pinned dependencies; the actual demonstrations ran without network
access, with read-only source/root filesystems and earlier build products hidden.
The full upstream Linux files, unchanged excerpts, transport shim, compile logs,
native executables, attribution and complete GPL text accompany the output.
No SSH, GPU, purchased hardware or publication was used.

Open `build/reviewer-autonomous-clean-01/result/index.html` for the combined
report. The autonomous application is first, with its actual recorded waveforms
and all 36 outcomes. Browser checks covered navigation, the input zoom, the case
table and absence of console errors. The independent review checked 72 local
HTML links, the exact source selection, runtime isolation and evidence hashes.

All 58 selected prior trace/observation files are byte-identical: 18 EEPROM,
17 held-MCP traces, 16 held-MCP corruption-control traces and seven SPI/UART
JSONL files. The old MCP observations ledger is also unchanged. All 22 reviewer
acceptance tests pass. An attempted reuse of the output directory was rejected
before simulation; all 2,919 retained evidence files kept their size/mtime and
the aggregate report hash was unchanged.

The 58-check independent review and its supplement are under
`build/reviewer-autonomous-independent-01/`. The normal reviewer command runs
the five RTL applications; it does not rerun the physical flow or the separate
mapped replay. Mapped reproduction needs the original RTL reference, audited
physical artifacts and pinned PDK as documented in the
[application README](../../../experiments/mcp23017_autonomous/README.md).

## Release state

The main checkout retains its pre-existing work. Nothing was pushed or made
public. Existing release archives and experiment receipts were preserved; this
new application is not retroactively included in them. Before a public release,
commit the intended runtime and documentation selection and preserve its full
history. The reviewer command deliberately refuses dirty runtime inputs.

Our demonstrated contribution remains a compact, source-grounded driver
regression with independent wire evidence. The current trigger is a one-shot
for the first expected transfer; unrelated transactions cause a fault. Reliable
rearming amid normal traffic is a possible next product improvement, not a
capability established by these 36 cases. Comparing that workflow with capable
public engines is separate work.
