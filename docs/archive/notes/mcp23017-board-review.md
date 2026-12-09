# MCP23017 board preparation result

For purchasing, use the [October 2 MCP parts review](mcp23017-purchase-brief.md).
It updates the connector selection for IRQ/policy and separates observed
supplier offers from the remaining fitted-header confirmation.

For the hands-on sequence, use the [first-session guide](mcp23017-first-session.md).
It names the MCP image, separates calibration from trial wiring, explains the
one-query/one-shot firmware behavior, and links unfilled observation records.
The later [manufactured-chip plan](silicon-validation-plan.md) keeps actual
silicon acceptance separate from this FPGA prototype.

The interrupt-effect demonstration now has a concrete FPGA and three-Pico
implementation, with passing local digital tests and cross-built firmware.
The earlier missing IRQ/policy connections and MCU port are implemented.
**No physical board has been programmed or measured.** Exact purchased-board
revision, header assembly, voltages, bus rise times and MCU execution timing
remain physical checks. The [predeclared plan](../peripherals/mcp23017-board-plan.md) separates
these scopes; the [result record](../../../results/mcp23017_board_preparation.json)
binds the evidence and retained attempts.

The implementation is saved in local commit `e8946b7`. The final Pico build
uses those committed inputs. Earlier native and FPGA runs used working-tree
snapshots; every declared source hash still matches the committed files.
The repository has not been pushed or published.

## What passed

| Evidence | Result and limit |
| --- | --- |
| Separate ULX3S profile | 32 source-derived package pads; 979 public-wrapper assertions; synthesis, placement/routing and bitstream generation at the required 20 MHz internal target |
| Selected IRQ clear | Nine core clocks, 450 ns in ideal digital simulation; no measured board propagation delay |
| Portable C host and controller | 18 integrated cases through the actual new wrapper and public loader, using the same portable C workload built for the Picos |
| Ordinary comparator | Four paired/fixed wire-and-IRQ comparisons match; no extra diagnostic power or productivity claimed |
| Independent recorder audit | Reconstructs replies, IRQ changes and per-byte policy from saved pad samples; all 18 cases pass, including explicit fault checks |
| Auditor challenges | 19 positive checks and 38 deliberately corrupted cases pass their expected acceptance/rejection results |
| Firmware | 15 ELF/BIN/UF2 sets and link maps; host static BSS 88,352 bytes, controller 4,848, recorder 163,360; stack high-water and MCU timing unmeasured |
| Wiring and capture | 16 wiring tests, 17 recorder decoder tests, and 44 collector tests including three owned local pseudo-terminals; no USB device opened |
| Recorded workload evaluator | 46 checks cover all 12 completed board cases, genuine fault refusals and contradictory transcripts; synthetic serial framing is explicitly labeled |
| Case packaging | 29 checks cover all 14 declared cases and 15 corruption, source, attribution, mapping and overwrite failures |

The successful native trials finish in 1.978–3.327 ms against the host's 10 ms
budget. The slower digital GPIO/capture-service case finishes in 3.007 ms.
These are declared HAL costs, not cycle-accurate RP2040 execution. The Pico
controller has its own 13 ms I/O deadline and 14 ms case bound. The stopped-host
control deliberately exceeds the host budget: watchdog release precedes late
software cleanup at 15.042 ms, within the recorder's 16 ms window.

## What the board demonstration does

The model injects a GPA0 event before trigger. The old Linux diagnostic dump
reads INTCAP and consumes it; the later queued handler reports no notification.
The fixed precious-register range skips that diagnostic read and the handler
delivers one notification. A non-clearing model still leaves IRQ pending even
when it delivers a notification, so it remains an inadequate repair.

The C host compares response effects, stages P3 before emission, then commits
only after observing the byte's terminal falling SCL edge. Identical reply
bytes can have different IRQ effects. Changing the model input during a held
decision invalidates that decision in both paired and fixed modes. Physical
asynchronous sensor inputs are outside this bounded setup.

The controller executes unchanged extracted Linux functions with explicit
cache, allocation, lock and transport shims. It is not a Linux kernel. Framing
and byte-boundary clock holds, plus a 100 us gap between transactions, are
declared debugging instrumentation. A real MCP23017 does not stretch SCL.

## Problems the preparation caught

- The recorder initially checked IRQ shape without checking exact reply data.
  A valid-framed `0x81` reply could pass where `0x01` was required. The decoder
  now rejects it; the auditor also rejects invented notifications, commits,
  manifests and case substitutions.
- The first digital controller changed SDA at the same instant it lowered
  SCL. The pinned Pico SDK provides at least 300 ns data hold. The final model
  uses seven 20 MHz clocks of hold while preserving its 100 kHz period; strict
  recorder decoding then passes without weakening its ambiguity checks.
- Host reset initially caused an artificial immediate controller cancellation.
  The final test lets the controller continue on the resolved bus: a refused
  reply can become pulled-up `0xff` bytes before a later address NACK. The
  stopped-host controller uses its independent deadline. Neither behavior is
  mislabeled as a successfully emitted selected reply.
- Actual controller success is printed as `none`; a first collector fixture
  expected `ok`. The collector now checks the real emitter contract and rejects
  the stale manifest before opening ports. Host success remains `ok`.
- Final transcript review found that correct waveforms could accompany
  contradictory IRQ samples, diagnostic dumps, lock counts or event ordering.
  The evaluator now requires these records to agree with the frozen workload
  and waveform, and keeps fault captures from receiving a success verdict.

Earlier attempts remain recorded. The first Pico compile stopped on warnings
inside unchanged Linux excerpts; narrowly scoped warning pragmas preserve
those function bytes while keeping strict warnings on project code. A first
FPGA wrapper gate had an incorrect assertion-count threshold despite passing
the actual assertions. These were preparation failures, not physical results.

## Build and test later

The [implementation guide](../../../demo/mcp23017-bringup/README.md) gives exact
image roles, wiring, build commands, explicit-port collection and functional
evaluation. [The net list](../../../demo/mcp23017-bringup/wiring.json) includes both
ULX3S connector conventions and Pico physical pins. Trial GP28 drives policy;
the separate calibration image instead receives the clock probe. Change that
connection only powered off and isolated, and never join the two outputs.

The final local artifacts are:

- `build/mcp23017-pico-build-03/`: all 15 targets, maps and complete notices.
- `build/ulx3s-mcp-build-02/`: the separate MCP FPGA image and routing evidence.
- `build/mcp23017-board-host-05/`: the final 18-case integrated simulation.
- `build/mcp23017-board-kits-01/`: all 14 labeled case kits, each with trial
  images, separate calibration image, FPGA bitstream, source, notices, wiring
  and an unfilled operator flash receipt.

These build directories remain local and are intentionally ignored by Git.
The committed result record hashes their evidence and each kit manifest;
the implementation guide gives fresh-output reproduction commands.

The completed-workload evaluator checks bytes, effects, notifications and
causal grant/launch/commit ordering. Stale/stopped acquisitions remain explicit
fault trials requiring their abort/watchdog waveform review; they cannot earn
a completed-workload verdict. Collection and functional checks are distinct
from electrical and timing qualification.

The supported build profile remains ULX3S v3.1.7 / LFE5U-85F-6BG381C. Cached
v3.1.8 sources confirm the added IRQ/policy pad pair is unchanged, but this is
not an inspection of a seller's actual assembly. Confirm the offered revision,
part and fitted headers before ordering. Then follow isolated power-up and
continuity/voltage checks before connecting signals. The final bench must
measure rise times, IRQ delay, clock ratios and service/capture-age bounds.

Production ASIC RTL, the existing EEPROM profile and the five unrelated I2C
work files are unchanged. This improves implementation evidence for the
existing contribution; it does not establish universal originality or predict
competition selection.
