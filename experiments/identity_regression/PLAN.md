# Pre-execution candidate public-port regression plan

2026-10-30. Execute unchanged public-port default six cocotb tests and five
boundary supplement tests at 25,000 ps on identity/readback candidate RTL
(core99caff, loader6767da, top5b23fa). Use the cached immutable ARM64
buscraft40-reviewer image8e342e08, local Docker, no network or installation.
Snapshot all RTL, tests, fixture, Makefile, runner and clock helper; preserve
failed attempts and bind exact test names, hashes, commands, XML and logs.

Expected result: all 11 existing assertions pass without changing acceptance
or RTL. Then replay the same11 cases on the fresh final physical netlist with
functional cell models once supplied by the physical agent, binding exact
netlist/model/source/preparation hashes. This is functional gate simulation,
not SDF or physical timing evidence. Additional identity/reply scenarios are
optional only if readily reusable; no full application expansion.
