# Isolated reset candidate: fresh physical qualification

This runs a **fresh** CMOS5L synthesis-to-GDS flow on the exact candidate from
`experiments/reset_compat`. It does not promote that candidate or edit production
RTL/configuration. The prior routed design and netlist are never initial state.

`prepare.py` verifies candidate, core, production configuration, unchanged physical
checker, floorplan template, cached PDK and support-tool identities. It snapshots
the inputs in a new `build/reset-physical-*` directory and records the exact Docker
image and commands. The whole repository is mounted read-only, the snapshot has a
second read-only mount, the new output directory is writable, and networking is
disabled. No hardware or external host is used.

The cached image is LibreLane 3.1.0.dev3 for ARM64 with OpenROAD
`dcf36133a369abc8f3c5e5738cd4d82e4903c0e0`; PDK is
`2bbec755dc67ca3db0261c3d6163e15735d66710`; Tiny Tapeout support tools are
`f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e`. The image digest is pinned in
`prepare.py`. This local runtime differs in CPU architecture from the saved GitHub
runner; equivalence of final output bytes is not asserted.

## Run

With the cached Docker daemon/image available, from the repository root:

```sh
.venv/bin/python experiments/reset_physical_qualification/prepare.py \
  --output build/reset-physical-NEW
.venv/bin/python experiments/reset_physical_qualification/run_flow.py \
  --output build/reset-physical-NEW
.venv/bin/python experiments/reset_physical_qualification/collect.py \
  --output build/reset-physical-NEW
```

Choose a new output directory. The commands deliberately refuse to overwrite
prior logs or silently resume a previous run. Failed attempts remain evidence.
The original run was dispatched directly with the same recorded commands before
the convenience `run_flow.py` wrapper was added; its host process record lives in
`process.json` instead of `flow-execution.json`.

Preflight loads the actual 80-step flow and compares its resolved configuration
with the passing official baseline, allowing only relocation of filesystem
paths. The design retains the same 6x4 floorplan, 50 ns clock, 250 µm route repair
limit, CTS cluster size eight and three configured STA corners. No false paths,
weaker checks or imported placement are introduced.

`collect.py` invokes the unchanged 28-check physical checker, hashes every final
artifact, and verifies that synthesis contains two distinct CMOS5L reset flops:
both use raw reset, the first receives tie-high data, and its Q feeds the second
stage D. It records actual attributes instead of assuming `async_reg` survived
technology mapping. The synthesis JSON and final routed artifacts remain
available for placement and reset timing review.

## Acceptance boundaries

The baseline's physical pass does not apply to this changed netlist. A completed
local flow and selected physical checks are fresh candidate evidence, not proof
of working silicon. The separate official Tiny Tapeout nine-check precheck must
be run against the new GDS/LEF with its pinned runtime; old precheck results or
patched diagnostics cannot replace it. Reset recovery/removal and pulse-width
reports require separate inspection because aggregate setup/hold metrics alone
do not establish those obligations. Host ownership, REQ=0 at startup and the
candidate's release latency also remain part of the interface contract.

The pinned flow's register-to-register setup summary filters paths after selecting
the worst path to each endpoint. A worse input-launched path can therefore hide
a register-launched path from that summary. The baseline's `N/A` and candidate's
large positive register-to-register summary are not comprehensive core-path
measurements. Independent STA must explicitly query register-launched paths and
the actual core and qualifier endpoints, with the original constraints retained.

After any failed flow, diagnose the preserved failure before changing anything.
Any revised RTL or physical configuration requires its own new input identity
and fresh qualification; this runner's exact hashes intentionally reject it.

## Attribute diagnostic

The vector candidate's mapped JSON splits `reset_release[1:0]` into scalar nets
without their original `async_reg` attribute. The two reset flops remain distinct
and connected correctly, but that does not establish intended placement handling.
`scalar_attribute_probe.py` makes a separate source copy with two scalar register
declarations and runs only through Yosys synthesis. It records whether those
attributes survive mapping, without changing the full-flow candidate:

```sh
.venv/bin/python experiments/reset_physical_qualification/scalar_attribute_probe.py \
  --reference-output build/reset-physical-02 \
  --output build/reset-physical-scalar-probe-NEW
```

This probe cannot transfer physical results between variants. If its scalar
source is chosen for production, it requires its own protocol/reset regressions,
fresh physical flow and independent acceptance checks.

The pinned flow sets `SYNTH_WRITE_NOATTR=true`: `scripts/pyosys/synthesize.py`
writes mapped Verilog with `-noattr` and writes the JSON separately. OpenROAD's
`scripts/openroad/common/io.tcl` reads that Verilog. Both actual vector and scalar
mapped Verilog files contain no `async_reg`. Searching the pinned LibreLane
Python/Tcl sources found no use of that attribute. This does not inspect every
linked tool's implementation, but the attribute is absent from the interface
actually passed to placement. Scalar JSON retention therefore supplies no
demonstrated placement improvement by itself.

The frozen vector candidate can be judged on its actual two-flop connectivity,
routed placement, interstage timing and all other qualification gates. A scalar
rewrite is not required solely to preserve this unused metadata. The exact
source digests, excerpts, inspected files and variant configuration/netlist hashes
are recorded in `build/reset-physical-02/attribute-consumption-review.json`.
