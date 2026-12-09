# EEPROM-led reviewer package: fresh-clone container validation passed

September 27, 2026. A fresh full HTTPS checkout at
`76aab7db79293e1409d84acebff38f5d5817fa25` reproduces the complete reviewer
package: EEPROM, both independent EEPROM audits, its recorded viewer, SPI and
UART. The command succeeds on this Apple-silicon laptop using local Docker
Desktop and a pinned Linux ARM64 runtime. The experiments run on CPU with
networking disabled. No SSH or remote compute is used.

```sh
./demo/reviewer/run.sh
```

The result record (`results/reviewer_eeprom_package.json`, not included) binds the exact
revision, runtime, attempts, comparisons and follow-up checks. The completed
local output is `build/reviewer-eeprom-container-03/result/index.html`.
Its raw combined report has SHA-256
`5c020e4d51e76000e29e9f9f3dda6efe3ecdb263a497a7a0f654b5983c9bc490`.
The offline execution took about 347 seconds after the image build.

## What passed

All 18 EEPROM cases pass with the original 58-word firmware. The source audit
passes 68 checks; the independent saved-pin audit passes all 18 cases and eight
paired/fixed comparisons. Those comparisons use four distinct fixed-model
baseline cases. The six controls retain normal scheduling, never-ready
behavior, prior readiness, deliberate early ACK and stale-choice rejection.

Every EEPROM trace file is byte-for-byte identical to the original native run.
All 18 native final outcomes, decoded wire streams, model histories and response
records agree. The container builds fresh helpers with GCC on Linux; the original
native run used Apple Clang. Native binaries, paths, execution times and the
packaging source hashes differ and are recorded explicitly. The comparison
does not claim the entire output directories are identical.

The preserved SPI and UART acceptance gates also pass, including their deliberate
failures and mutation controls. All 16 SPI and seven UART observation JSONL files
are byte-for-byte identical to the earlier reviewer package. SPI retains the
conditional 150 ns exclusion, demonstrated 300 ns firmware repair and unknown
200/250 ns gaps. UART retains its 51,536-case agreement check and bounded
FT232R-derived timing assumptions.

An additional release audit verifies 429 tracked source files and 159 artifact
digests. The runtime has a read-only root and source, hides previous build
products and the host virtual environment, and runs with `--network none`.
The installed receipt matches the pinned manifest and actual EEPROM launcher.
The completed container was stopped and removed.

All 25 focused acceptance/source-transport tests pass. Existing-output refusal
returns an error without changing any of 633 checked files, their sizes or
modification times. A SIGINT during the new EEPROM stage returns wrapper code
130, removes that specific container, retains partial evidence and creates no
completed report or combined page. The separate full run completes normally.

## Reviewer presentation

The combined page starts with actual recorded outcomes: the instant-ready mock
passes both driver versions; programming-busy behavior exposes the old driver's
error; the fixed driver succeeds on its second attempt. It links the exact
firmware, native source audit, saved-pin audit, complete reports and supporting
SPI/UART studies. The host/chip split, scripted choices and model conditions
are stated next to the demonstration.

Static inspection finds all 45 local references across the four generated pages,
with 38 distinct targets and no missing targets, fragment or label errors.
The in-app browser displays the combined page and verifies all eight EEPROM
selections and their trace links using keyboard activation, plus the six-control
disclosure and navigation between the main page and child viewer. No browser
console warnings or errors were observed. Automated pointer activation produced
no visible change for either radio labels or a plain link in that session;
pointer behavior is unverified. Other browsers and viewport sizes were not tested.

## Preserved failed attempts and repairs

The earlier native preflight record (`results/reviewer_eeprom_preflight.json`, not included)
remains unchanged. Its Docker-startup blocker is historical and is superseded
by this completed run.

Two full-package attempts preceded success. At `c4fa2c7`, image creation failed
because the Docker build-context allowlist omitted the new launcher. Revision
`44789c5` repairs that omission. Its image builds, but EEPROM startup loads the
suite's incompatible `libgpi.so` instead of the pinned cocotb 2.0.1 library;
zero cases execute. Revision `76aab7d` places base cocotb and Python libraries
before suite libraries while retaining the suite's ELF loader. A small
independent Linux embedding check passes before the full successful run.
Both failed package directories and logs remain available.

The record also retains diagnostic harness mistakes: two launcher-smoke attempts
with non-executable mounts, and an interruption guard that expected `running`
where the child report uses `incomplete`. These were test setup errors; their
successful retries did not change the experiment's criteria. The failed
interruption harness still stopped and removed its container during cleanup.

## Scope and remaining work

This completes the [declared package validation](reviewer-eeprom-plan.md) on the
same laptop. It does not establish reproduction on another machine, full Zephyr
execution, physical interoperability or human-speed debugging. Ordinary
fixed-model baselines expose the same defect; the contribution remains the
first-disagreement explanation and selected continuation with time-aware refusal.

The five unrelated I2C working files, 69 earlier tracked result files, numerical
experiment inputs, production RTL and physical inputs remain unchanged. The
historical physical flow was not rerun. The README and submission draft now lead
with this driver case; the [optional FPGA plan](eeprom-hardware-plan.md) separates
laptop preparation from later purchase and physical bring-up. No hardware was
purchased, no public release or competition submission was made, and selection
is not established by these results.
