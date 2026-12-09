# Recorded MCP23017 effect demonstration

Build an offline reviewer page from a completed 17-case experiment and its
passing adversarial receipt audit. The generator verifies report/artifact
hashes, historical source snapshots, audit bindings, application outcomes,
same-byte effect proposals, and recorded IRQ timing before writing HTML.
It does not require current checkout files to match historical experiment
inputs. Copied bundles may retain the audit's original absolute paths: those
bindings are safely remapped to the explicitly supplied experiment directory.

```sh
python3 demo/mcp23017-effect/build_page.py \
  --experiment build/mcp23017-effect-integration-03 \
  --audit build/mcp23017-effect-audit-01/audit.json \
  --output build/mcp23017-reviewer-preview-01/index.html
python3 -m unittest discover -s test -p test_mcp23017_effect_viewer.py -v
```

Choose a fresh output path. Generated HTML is not tracked. Keep the evidence
directory and audit alongside the page at their relative locations when moving
the bundle, so its 19 evidence links remain usable. All displayed case data and
the interactive replay are embedded; there are no CDN dependencies or network
requests. JavaScript controls Play/Pause, step, reset, case selection and the
timeline scrubber. Static timelines and all evidence links also work with
JavaScript disabled.

The logical bench animation shows proposed roles for a controller, FPGA carrying
the chip logic, model host, and passive recorder. It replays actual recorded
states at a human-readable pace; its board shapes, placement and connections
are illustrations, not physical measurements or electrical wiring. The
[bench plan](../../docs/archive/notes/mcp23017-bench-simulation.md) explains the unimplemented
IRQ/policy board-interface work. The existing EEPROM FPGA/Pico images cannot
be assumed to support this MCP23017 case.

The page retains the unfavorable and limiting results: the nonclearing mock
is not a faithful repair, the capable callback baseline ties the selected
continuations, the fixed handler's legitimate capture read also produces a
disagreement, and stale refusal is measured only before cleanup STOP. Native
source excerpts with shims and digital RTL are not a Linux kernel or real chip.
Hash consistency is not external attestation. Novelty and competition selection
are not inferred from these measurements.

The generator recognizes the recorded auditor revision by digest and binds its
checker digest to the experiment's historical source snapshot. Supporting a
different audit schema or auditor revision requires reviewing and updating this
validation contract rather than silently accepting changed evidence.

Unit tests use explicitly synthetic file-format fixtures in temporary
directories. They test rendering, portability, links and rejection paths; they
are not additional hardware cases or replacements for the supplied experiment.
