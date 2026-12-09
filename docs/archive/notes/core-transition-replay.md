# Repeat the historical frozen-core transition check

This check executes every 16-bit instruction in eight constructed states,
compares 524,288 next-state transitions and rejects three deliberately broken
copies of the core. It does not exhaust all states, prove reset reachability
or establish multi-cycle, loader, routing or protocol behavior.

The exact testbench and three source-copy controls are now in
[`experiments/core_transition`](../../../experiments/core_transition). They retain the
bytes used in the October 17 audit and its October 18 and 19 replays. The
checked core is the frozen 20 MHz circuit, not the current diagnostic core.
The hash guard intentionally rejects today's `src/flex_core.v`. Use the
[current-core replay](current-core-verification.md) for the adopted circuit; do not
change this historical check's source hash to make a newer circuit pass.

Use Python 3.10 or newer and Icarus Verilog/VVP with SystemVerilog support.
From the root of a full Git clone, export the matching historical source to a
new directory. Commit `6f964bb455c96a972155fa521591ae557946d591` contains both
the unchanged core and these fixtures:

```sh
mkdir -p build
mkdir build/core-transition-frozen
git archive 6f964bb455c96a972155fa521591ae557946d591 | \
  tar -x -C build/core-transition-frozen
cd build/core-transition-frozen
python3 experiments/core_transition/run.py --output build/core-transition-new
```

This exports a historical tree without replacing the working tree, switching
branches or changing the frozen tag. A source-only download without Git history
cannot use this export command.

If the tools are not on PATH, add `--iverilog /absolute/path/to/iverilog` and
`--vvp /absolute/path/to/vvp`. Choose a new output directory for each run. The
runner verifies all input hashes, snapshots the sources, and saves commands,
logs and `report.json`. A compiler error never counts as a detected defect.

The baseline must exit successfully and print
`PASS exhaustive instruction transition cases 524288`. Each control must exit
unsuccessfully with `transition mismatch`: retained drive on fault, a lost
JPIN address bit, and RX reversal replaced by a copy. These three controls
establish sensitivity to those defects, not a general mutation-coverage score.

The fixture hashes are recorded in
[`fixtures.json`](../../../experiments/core_transition/fixtures.json). The testbench
SHA-256 is `536dc9d22a6020e426eedcac736e32fe9650cd0086a593e69bfdea6650928368`;
the core SHA-256 is
`8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4`.
The runner refuses changed fixture or core bytes. It does not rewrite sources
or relabel the older observations.

The [October 27 replay receipt](../../../results/core_transition_20261027.json)
records a fresh pass of all 524,288 transitions and the three rejected controls
using the retained sources. It reused the installed simulator; it was not a
fresh dependency build.

## Retained provenance

The original receipt remains in `buscraft-audit-evidence-824d7e9.zip` on the
private `buscraft-review-2026-10-17-audit` release. Its SHA-256 is
`98c5588ab981556663bc00e0788fddb135086da9dfe49640ae7a69ab62235952`.
That packet binds source `824d7e9d7a2c61e1f3c5502569d31f27e950baef` and the
same core in frozen hardware `39baefd6d366a2acd9d109141b951e8599530738`.
The original packet and observations remain unchanged.

This is functional digital execution without SDF or physical measurements.
The [current-top boundary supplement](../../../test/README.md#current-top-boundary-supplement)
separately exercises five finite scenarios on both engines using public ports.
