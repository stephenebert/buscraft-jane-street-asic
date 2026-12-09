# Autonomous race replay and reviewer handoff

October 3, 2026. Stephen authorized two tasks: replay the new 36-case interrupt
race on the existing routed circuit, then include the application in the
one-command reviewer package and verify a fresh local checkout. The repository
must stay private and unrelated work must remain intact.

## Acceptance conditions

1. Compile the exact netlist from the passed October physical flow, its pinned
   CMOS5L cell models and a public-port wrapper. Do not substitute behavioral
   production RTL. Verify the physical-flow input identities against the
   current production design.
2. Run the unchanged 36-case plan, firmware, peer, native handlers and observer.
   Independently audit the mapped results and compare the full observations
   with the saved RTL run. Retain mismatches and failed attempts.
3. Add the autonomous application to the reviewer command without removing the
   EEPROM, interrupt-effect, SPI or UART demonstrations. Pin the additional
   historical Linux sources and complete GPL text in the runtime manifest.
4. Execute the reviewer command from a clean, committed, full-history local
   checkout. The command must make its own source clone, run with network access
   disabled and produce a source-bound aggregate report and working viewer.
   Preserve all native corresponding source, original notices and licenses.
5. Compare fresh autonomous observations with the saved RTL experiment and
   retain the earlier four demonstrations' expected results. Verify aggregate
   rejection controls, artifact links, existing-output protection and source
   immutability. Broaden testing only for a new failure or concern.

The rehearsal uses a separate private local clone and a declared file
selection. Its local commit is a reproducible test input. The main checkout's
HEAD, index and unrelated modifications remain intact. Nothing is published.
Historical evidence is not labeled a new run.

## Scope

The mapped replay is a zero-delay functional simulation of the routed netlist.
It does not add full SDF validation, analog behavior or measured silicon.
The normal reviewer command runs five digital RTL applications; the mapped
replay remains a separate check with its own physical prerequisites.

These tasks strengthen implementation and reproducibility evidence. They do
not establish superiority over another project. A competitive claim requires
a named baseline, an equal-information experiment and a declared metric.
