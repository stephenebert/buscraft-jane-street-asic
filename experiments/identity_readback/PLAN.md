# Identity and instruction readback candidate declaration

Declared before implementation and test execution on 2026-10-30 against detached
candidate base `9c9ca33`. This experiment does not promote main, frozen `39ba`,
paper/Overleaf sources, or hardware timing claims.

Implement constant identity and stopped-engine instruction snapshots through the
existing nibble loader. Preserve valid legacy operation cycles, status, RX, route,
and peer-engine behavior. Reuse the core fetch mux when stopped; never permit
readback while running, including PAUSE. Keep instruction bits unreset while
reset/CLEAR invalidates their validity map. Invalid memory reads return zero.

Before any timing claim, parent workflow will compare synthesis/physical results
against the current 40 MHz byte-operation baseline. This subtask establishes only
RTL behavior and an integration contract. No queue hardware is in scope.

Acceptance tests will drive public top-level ports only: identify both engines;
load and read all 128 addresses with address/engine-dependent patterns and boundary
patterns; check address 127, overflow, invalid locations, reset and CLEAR;
reject running and paused reads; test missing/stale/malformed frames and stale
snapshots; prove peer UART waveform isolation; compare valid legacy output cycles
against base RTL; and retain a deliberately corrupted-load detection control.
Retain every compile/simulation attempt, including failures, with source/tool
hashes and command logs. Existing local Icarus binaries from repository receipts
are the default tools. No remote changes or Git push.
