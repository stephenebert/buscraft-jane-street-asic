# Interrupt-effect reviewer package: clean-clone validation passed

October 2, 2026. The reviewer package at
`29eb50187753e5e1224d0d7e6795dc18cefcba3f` reproduces the interrupt-effect
application alongside EEPROM, SPI and UART. All four demonstrations and their
audits passed in a pinned Linux ARM64 container on this laptop. Execute from
a full local checkout with Docker running:

```sh
./demo/reviewer/run.sh
```

The [result receipt](../../../results/reviewer_mcp23017_package.json) binds the exact
commit, runtime, reports, comparisons and packaging controls. The completed
local output is `build/reviewer-mcp-container-01/result/index.html`; its
`mcp23017/index.html` contains the recorded bench animation. No GitHub push,
publication, purchase or board programming was performed.

## What the reviewer can reproduce

The new case executes authentic Linux diagnostic-read and handler excerpts
against public programmable-ASIC RTL pins. Both device interpretations return
`0x01` at the disputed capture byte; only the faithful interpretation consumes
the pending interrupt. The old diagnostic path loses the notification, while
the upstream fixed range preserves it for legitimate service. A 63-word
program applies the selected clear in nine 20 MHz cycles (450 ns), within
the declared 600 ns bound. All 17 cases and 469 acceptance checks pass.

The separate receipt auditor passes 1,044 consistency/semantic checks and
rejects all 16 deliberately altered receipts. The combined package verifies
its source/report/artifact bindings, regenerates the declared mutations from
the original trace and reassesses their saved checks. These counts describe
checker coverage, not independent physical trials or statistical confidence.

All 17 MCP23017 traces are byte-identical to the earlier native Mac run.
All 18 EEPROM traces and 23 SPI/UART observation files are byte-identical to
the previously recorded October 1 package, whose qualified reset/core hashes
match this run. The comparison also checks outcomes, sampled bus data, pin
effects and freshness records without cycle normalization. Compiler binaries,
paths, wall times and report provenance differ and are not called identical.

## Recorded animation

The viewer provides Play/Pause, step, reset, case selection and a scrubber.
It illustrates the planned controller, FPGA, model host and recorder roles;
the displayed IRQ state and event outcomes come from actual saved digital
traces. Four replays cover the old driver, fixed driver, inadequate preserving
mock and stale decision. The mock ends with IRQ stuck pending; the stale case
stops before cleanup. Neither is portrayed as a successful hardware repair.

Browser checks verified all four outcomes, playback completion, case reset,
keyboard scrubbing and absence of console errors. The diagram remains readable
in a narrow panel through horizontal scrolling. All 65 local evidence links
across the five generated pages resolve. A fresh Linux run generated the final
viewer after the native preview was checked.

This is an animation of digital evidence, not footage of physical boards or
a component-level electrical simulation. The existing EEPROM FPGA image
omits the extra IRQ/policy connections; its host GPIO allocation and recorder
channel map also need adaptation. The [bench simulation note](mcp23017-bench-simulation.md)
records those concrete gaps. No pin assignment, new board image or physical
qualification is implied by the drawing.

## Reproduction and preservation checks

The wrapper made a detached, full-history local clone of the committed source.
Execution had no network, read-only source/container mounts, hidden host build
products and no host Python environment. The existing pinned runtime now
includes five hash-verified Linux source files and the full GPL license.
The native helper is freshly compiled and packaged with complete source,
excerpts, shim, attribution and license. The simulator uses the existing
base-Python-compatible Linux launcher.

The complete run took approximately 488 seconds, excluding image preparation.
A separate native Linux preflight passed 16 cases and 54 checks. All 27
reviewer/viewer unit tests passed inside the container from the clean source
mount. Those tests use explicitly synthetic fixtures and do not replace the
actual experiment.

A second wrapper run was deliberately interrupted after the new MCP23017
simulation started. It exited 130, removed its container and produced no
completed combined report. Reusing that output directory was rejected;
all 2,391 retained files were unchanged. Both the successful and interrupted
directories remain available. The implementation needed no experimental
criteria changes to pass the complete container run.

Production RTL, existing FPGA/MCU files and unrelated I2C working files remain
unchanged. Earlier reports and release archives are preserved. The prepared
historical submission bundle is not silently replaced by this new local
reviewer result.

The capable callback baseline still matches the selected continuations.
This package makes the practical application inspectable and reproducible;
it adds no measured diagnostic-speed advantage, global originality proof,
physical interoperability result or competition-outcome prediction.
