# Preliminary identity/readback implementation screen

Declared 2026-10-30 before execution. Compare the complete two-engine design at
`9c9ca33e41893ab51810c647d0118c54be37b3cf` with the new identity/readback RTL.
Freeze each input into a fresh output directory and run fresh synthesis through
`OpenROAD.STAPrePNR` using the already cached, pinned LibreLane image offline.
No earlier netlist or physical state is imported and no existing run is resumed.

Both variants use the exact previously qualified setup-margin-2ns configuration:
25 ns clock, 40% input/output delay (10 ns), 6 by 4 die, the same three PVT corners,
electrical limits and full flow definition. The explicit early stop leaves
placement, clock-tree synthesis, routing and final qualification unexecuted.
The shared source-controlled configuration must agree with that reference.

Record whole-design mapped cell inventory and independently sum the same Liberty
cell areas. Report area ratio, cell count and each corner's setup/hold slack and
violation-count deltas. These are observations, not a timing-closure pass gate:
the existing qualified baseline itself has negative unplaced timing slack.
Do not infer final routed slack, maximum frequency, electrical behavior or SDF
simulation coverage from these results. A complete fresh physical flow is a
separate decision after this screen.

Record exact source/configuration/tool/PDK hashes, commands, all logs and failures.
Require the production main checkout's HEAD, status and tracked diff to remain
unchanged. Existing unrelated untracked files there are preserved. No remote,
purchase, installation, hosted runner or production source modification is used.
