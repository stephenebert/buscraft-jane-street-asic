# Historical configurable-routing reviewer

For the submitted chip, open the [50 MHz reviewer guide](../../docs/reviewer-start.md).
These eight chapters require revision `39baefd6` of the private engineering
repository `stephenebert/buscraft`. Follow the [checkout instructions](../../docs/archive/reviews/routing-reviewer.md) first.

```sh
./demo/reviewer/run.sh --hardware-profile flex-v3 --fresh-runtime \
  --output build/routing-reviewer-new
```

The [routing reviewer contract](../../docs/archive/reviews/routing-reviewer.md) identifies the
151-case routing matrix, host controls, preserved default-route architecture
checks, timing predictions and full recipe matrices on both nondefault maps.
See the [historical packaging instructions](../submission/ROUTING-README.md) and
[OCaml receipts](../../results/pin_routing_ocaml/README.md).

## Historical reproduction instructions

The text below describes earlier fixed-bank `flex-v2` and single-engine
`legacy-v1` checkouts. Commands described there as “current” were current at
those recorded revisions. Run them from the corresponding historical checkout.

---

## Reproduce the consolidated reviewer evidence

## Two-engine candidate

Use `./demo/reviewer/run.sh --hardware-profile flex-v2 --output build/flex-reviewer`
for fresh candidate chapters, including both recipe pin banks and extended
address timing. The [migration guide](../../docs/flex-migration.md) defines the
profile and separate Linux/board evidence. This entry is distinct from the
frozen nine-chapter single-engine package described below; reproduce that
original package at commit `c23ef8aecb6926b8cb5cf50fa44df7f374e9a855`.


For the current submission package, including the later complete Linux,
board loader, continuous-clock arming and host-adapter evidence, use:

```sh
./demo/submission/run.sh --fresh-runtime
```

That wrapper retains the nine-chapter run below and separately rebuilds and
executes the Linux/bring-up supplement. Its landing page links both groups.
The separate fixtures do not constitute one physical Pi/USB/RP2350/ASIC
simulation. See the [bring-up review](../../docs/archive/notes/linux-host-bringup-review.md)
for their boundaries and the remaining hardware confirmations.

The original command below runs **nine experiment chapters** and generates a
108-second guided MCP23017 walkthrough from fresh recorded evidence. Start with
the identical reply bytes and different interrupt effects, then inspect the
recipe checker, corrected trigger, known-failure regression and mapped circuit
replay. The ASIC supplies programmed pin operations; host software maintains
the device interpretations and authorizes a continuation.

The [release contract](../../docs/archive/reviews/final-release-review.md) identifies the exact
per-run checks. The generated report and package receipt identify an accepted
execution; source documentation alone does not certify a pass. Existing releases
and negative results retain their original identities.

## Run from a complete checkout

Use Bash, Git and a running local Docker installation on Apple-silicon macOS.
The wrapper requires a local Unix-socket Docker context and builds a Linux
ARM64 runtime. It does not require host Python, a host CAD installation or a
preinstalled experiment image. Other host platforms are outside this
candidate's supported route.

From a full-history clone of the supplied local Git bundle, checked out at the
commit named in the handoff receipt, run:

```sh
./demo/reviewer/run.sh --fresh-runtime
```

This candidate is prepared locally. An older GitHub checkout is not evidence
that these current release changes are available remotely. The supplied bundle
is the reproduction source until an explicit publication step.

Do not use Download ZIP or a shallow clone: the original UART declaration
`c8b3645` and EEPROM declaration `4c62b91` must be in the committed history.
For an existing shallow clone, fetch its complete history before running.
The source must contain the consolidated runner as a commit; uncommitted and
untracked changes are omitted from the detached checkout.

The `--fresh-runtime` option rebuilds the pinned runtime with Docker build
caching disabled and requests the pinned base image with `--pull`.
Network access is needed for the pinned base image, Debian snapshot packages,
OSS CAD Suite, Python distributions and historical upstream source downloads.
The [runtime manifest](runtime-manifest.json) fixes the dependency identities
and source hashes. The build retains upstream license files and notices and
creates a verified source store for the offline phase. Missing or corrupt
inputs fail instead of falling back to unpinned downloads.

The demonstrations then execute in a fresh container with networking disabled,
read-only source and root filesystem, temporary build storage, and a writable
new evidence directory. They freshly compile the authentic native C excerpts.
Host virtual environments, earlier build outputs, and development-workspace
source caches are not used. The runtime keeps the pinned suite's loader and
resolves the base cocotb/Python libraries before the suite libraries; runtime
receipts bind that launcher too.

The command creates `build/reviewer-<UTC date>-<random>/` and prints its path.
Open `result/index.html` there after successful completion. To choose a new
directory whose parent already exists:

```sh
./demo/reviewer/run.sh --fresh-runtime --output "/path with spaces/reviewer-evidence"
```

An existing output directory is refused. Errors and interruptions retain logs
and partial evidence, which do not establish a completed run. The wrapper stops
and removes its container, including simulator and solver descendants.

## What runs

| Demonstration | Fresh evidence required |
| --- | --- |
| Recipe qualification | Five compiled recipes and an external repaired HEX qualify; two defective controls are rejected; 960 raw-wire cases and independent audits |
| Repaired program on routed circuit | Fresh RTL and exact October mapped circuit, repaired64 and original61 programs; 480 cases, 240 byte-identical trace comparisons, negative control retained |
| Corrected trigger | 112 recognition cases, 24 transaction-lifetime cases, and 84 native-handler cases using the newly qualified 64-word MCP program, with independent wire/provenance audits |
| Witness reduction | Ordinary and event-priority searches on the known 81-bit history, independently checked 45-bit witnesses, all three smaller legal neighbors, and repaired-firmware replay |
| Original autonomous MCP23017 race | 36 cases with unchanged Linux handler excerpts, public-pin observations and independent audit |
| EEPROM breakpoint | 18 cases, exact historical Zephyr functions, source and saved-trace audits, and recorded viewer |
| MCP23017 interrupt effects | 17 cases using exact diagnostic-read/handler excerpts, saved-evidence audit, 16 corrupted-record controls, and recorded viewer |
| SPI capability | Preserved firmware-repair, independent-observation and bounded formal checks |
| FT232R UART | Preserved reception, malformed-frame, independent-observation and control checks |

Within these nine chapters, the recognition/native prefix fixture is isolated from the modeled MCP23017
until an idle handoff. The peer's state is preserved, and no reset or program
reload occurs across the handoff. Native handlers use explicit transport,
mutex and service shims. This is not a complete Linux kernel. The separate
Linux supplement executes the complete kernel and driver. The trigger's
watchdog bounds each armed run to 52.416 ms at 20 MHz.

The reducer replays resolved digital wire levels. It does not run a native
driver. Both search orders operate on the same already known development
fault and grammar; they are not independent discovery cases. One-minimality
means no smaller single legal operation retains this fault under that grammar,
not that 45 bits is the globally shortest possible waveform. The 84-case
native gate belongs to the corrected-trigger demonstration.

The new routed chapter carries its pinned netlist, three IHP cell models,
license and physical-input manifest in the committed source. No old build
folder, developer PDK cache or GitHub artifact download is required for replay.
It uses functional mapped-cell models without SDF and does not rerun the
physical-design flow or static timing analysis.

## Inspect the output

- `source-revision.txt` and `source-tree.txt`: selected committed source.
- `host-runtime.txt`, `container-image.json` and `container-config.json`: host
  route, runtime identity and isolation settings.
- `build.log`, `run.log` and `host-status.txt`: dependency construction,
  execution output and wrapper completion/error/interruption status.
- `result/index.html` and `result/report.json`: combined viewer and audit with
  links and SHA-256 bindings to the child evidence.
- `result/walkthrough/`: a six-chapter playable timeline generated from this
  run's MCP data, narration/captions, source/evidence bindings and a receipt.
- `result/recipe-preflight/`: all eight requests, compiled or supplied images,
  independent 120-case verdicts, control failures, runtime identity and viewer.
- `result/repair-routed/`: exact physical inputs and license, four compiled
  simulations, 480 raw cases, independent verdicts and 240 trace comparisons.
- `result/trigger-repair/`: fresh recognition, transaction-lifetime and native
  stages, loaded firmware, source snapshots, pin records and independent
  audits. The native output retains complete Linux sources, exact excerpts,
  separate shims, executables, attribution and full GPL text.
- `result/witness-reduction/`: both reduction ledgers, actual replays, final
  witnesses, smaller-neighbor checks, repaired replay and independent audits.
- `result/mcp23017-autonomous/`: all 36 original autonomous cases, unchanged
  native handlers and corresponding source/licenses, audit and waveform viewer.
- `result/eeprom/`: all 18 cases, raw traces, authentic native sources and
  licenses, audits, viewer and actual 58 instruction words.
- `result/mcp23017/` and `result/mcp23017-audit/`: all 17 interrupt-effect cases,
  native source/notice sets, viewer, receipt audit and corrupted-record controls.
- `result/spi/` and `result/uart/`: supporting experiments rerun afresh.
- `result/current-physical-binding.json`: checks the October hosted physical
  audit's design-input hashes against the selected source. This input binding is
  not a fresh physical-design execution. The separate `repair-routed` chapter
  performs the current-firmware replay.
- `result/physical-evidence.json`: a clearly identified historical physical-flow
  record, copied as supporting evidence and not rerun by this command.

The wrapper's source is a detached local clone with full history, no hard
links and no Git remote. It records revision/tree identity before execution.
Keep complete native source and notice directories with exported evidence;
the root project license does not replace third-party terms. See the
[third-party inventory](../../docs/third-party-materials.md).

## Retained history and limits

The consolidated landing page and Linux/bring-up chapter are rendered by
[`linux_bringup_page.py`](linux_bringup_page.py). Displayed counts and driver
outcomes come from the newly produced, hash-checked child reports. The Linux
chapter links copied audits and the corresponding reports beside their raw
evidence. It preserves the distinction between the complete Linux fixture,
the standalone host module, the SDK-shaped controller fixture and the modeled
delay envelope. No historical build directory is silently relabeled as a fresh
execution. The original nine-chapter runner and its acceptance schema remain
unchanged.

The [recoverable-trigger handoff](../../docs/archive/notes/reviewer-robust-review.md) uses the
original 61-word firmware and six demonstrations. The
[autonomous handoff](../../docs/archive/notes/reviewer-autonomous-review.md) records five
applications at `1bc1275`; the [interrupt-effect handoff](../../docs/archive/notes/reviewer-mcp23017-review.md)
records four at `29eb501`; the [EEPROM handoff](../../docs/archive/notes/reviewer-eeprom-review.md)
records three at `76aab7d`; the [original package](../../docs/archive/notes/reviewer-package-review.md)
covers SPI/UART. Their raw observations, matching-layout claims and source
hashes remain tied to those exact records.

The [pre-silicon supplement](../../docs/presilicon-validation.md) retains
physical design and timing reviews with their original assumptions. The current
command freshly replays the repaired firmware on the mapped netlist, without
SDF checks. It does not rerun physical design. No adapter, FPGA board or silicon
is measured; analog behavior, jitter, metastability and physical interoperability
remain outside these ideal digital tests. The walkthrough plays saved simulation
evidence. No parts purchase is required. Public release and submission remain
separate pending steps.
