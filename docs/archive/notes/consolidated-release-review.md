# Consolidated release acceptance contract

This document defines acceptance; it is not a record that a release passed.
The generated `completion.json` and packaging `report.json` identify an actual
accepted execution and its exact source revision.

1. Run both evidence groups from clean, complete-history clones of one committed
   revision. Check source commit/tree and tracked file hashes before and after.
2. Rebuild the pinned original reviewer runtime without Docker layer cache and
   rebuild the Linux extension from that newly qualified image. Retain build
   logs, commands, image identities and container configurations.
3. Download pinned Linux/driver/SDK/microcotb sources afresh and build the kernel
   in a newly created, initially empty volume. Preserve licenses and source
   hashes. Existing kernel/simulator build inputs are not accepted.
4. Execute the unchanged nine-chapter v7 reviewer contract. Preserve its guided
   walkthrough, negative controls, independent audits and original physical
   companion identity.
5. Execute all 25 supplementary phases offline: kernel and driver builds;
   fixture/guest builds; nine full-Linux cases and controls; peer-model tests;
   three current pin-profile cases and controls; Pi host/device-tree checks;
   real kernel host-module execution; SDK contract; manual and continuous
   board-controller tests and controls; 252 RTL/routed board-envelope cases;
   and independent checks that the booted binaries came from the fresh build.
6. Require 13 child reports with their full case coverage, including failed
   historical driver behavior and intentionally invalid conditions. Reject
   altered raw files, missing cases/controls and failed phase receipts. Retain
   failures from release attempts rather than replacing them with later output.
7. Render a consolidated landing page and Linux chapter from these reports.
   Keep separate fixture limits visible. Bind both reports and the page to the
   completion receipt; do not present historical results as freshly rerun.
8. Package only after the original and supplementary validators accept. Restore
   full source history cleanly, check every source byte, preserve the original
   package contract and validate every final ZIP member's bytes/mode/CRC.
   Export new Linux source/observations with required notices, list omitted
   binaries by digest/size, and reject unbound supplemental additions.

The physical companion retains its own historical source binding. No physical
implementation flow is rerun by this command. The competition's final shuttle
identity, electrical specification and actual assembled-board measurements
remain external to this acceptance contract. Public release and submission are
separate actions; the workflow here produces a private local handoff.
