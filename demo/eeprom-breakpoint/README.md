# A real driver defect at the first disagreement

This recorded experiment connects a published Zephyr EEPROM retry fix to the
semantic-breakpoint feature. An instant-ready EEPROM mock lets the old and
fixed driver functions pass. A model with a programming interval reaches a
retry path where a sleep overshooting its requested duration exposes the old
defect. The emulator holds the first disputed address ACK/NACK before selecting
one interpretation and continuing the same driver invocation.

The page is a **viewer of recorded native-C and RTL runs**. Its controls select
separate saved cases, not a live device. The HTML is self-contained, with CSS
controls, no JavaScript or remote assets. Evidence links refer to files in the
experiment output directory. Browsers without CSS `:has()` show every case.

## Reproduce

The [reviewer container](../reviewer/README.md) runs this experiment and both
audits before the supporting SPI/UART demonstrations with one command:
`./demo/reviewer/run.sh`. Docker obtains pinned tools and upstream sources at
image-build time; experiment execution is offline. See its
[extension review](../../docs/archive/notes/reviewer-eeprom-review.md) for the passing
fresh-clone Linux ARM64 validation at `76aab7d`, including all 18 EEPROM cases,
both audits and preserved SPI/UART studies. The native instructions below
remain available.

Use Python 3.9 or newer, a native C compiler, cocotb 2.0.1, Icarus Verilog and
Make. The current source builder downloads pinned upstream sources for each
fresh output directory by default, so that route requires network access.
For an explicitly prepared cache, pass `--driver-source-dir CACHE` to the
experiment runner. It requires `LICENSE.Apache-2.0`, `old/eeprom_at2x.c` and
`fixed/eeprom_at2x.c`, all matching the original pinned SHA-256 hashes. Missing
or mismatched inputs fail before compilation, with no download fallback.
The runner uses
the local OSS CAD Suite under `build/tools/oss-cad-suite/` when available;
otherwise Icarus must be on `PATH`. All computation runs locally on CPU.

From the repository root, with the experiment inputs committed:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r test/requirements.txt
.venv/bin/python tools/check_eeprom_breakpoint.py --output build/eeprom-breakpoint-new
.venv/bin/python tools/audit_eeprom_driver_source.py --report build/eeprom-breakpoint-new/report.json --output build/eeprom-breakpoint-new/native-source-audit.json
.venv/bin/python tools/audit_eeprom_breakpoint_traces.py --report build/eeprom-breakpoint-new/report.json --output build/eeprom-breakpoint-new/trace-audit.json
.venv/bin/python demo/eeprom-breakpoint/build_page.py --report build/eeprom-breakpoint-new/report.json --output build/eeprom-breakpoint-new/index.html
```

Use a fresh directory for each simulation attempt. The runner verifies that
its source inputs match the recorded Git revision and preserves failed runs.
The simulated scheduler sleeps advance actual RTL clocks, so reproduction can
take several minutes. No hardware purchase, GPU or SSH is required.

To display an existing passed experiment, run only the viewer command, using
that report and a new HTML output filename. The viewer refuses overwritten
output or an incomplete/failed report. The original first-attempt path is
`build/eeprom-breakpoint-run-01/report.json`; the generator accepts any passed
report of the same schema and exact frozen case matrix.

## What the viewer verifies

Before writing HTML, the generator requires all 18 distinct planned cases,
the recorded source/XML/matrix checks and eight paired-versus-fixed baseline
comparisons. It verifies SHA-256 hashes for all 18 case traces and native
driver artifacts. Pinned old/fixed source revisions and hashes, the function
metadata declaring unchanged bodies, native executable hashes, and adapter/shim
provenance must agree with the source manifest. The separate native-source
audit verifies the actual unchanged function bodies independently; the viewer's
metadata and artifact checks do not replace that audit.

Displayed outcomes must match the native helper's final IPC messages and the
sampled read bytes. The case wire summaries must match the trace's decoded
wire events. The first-disagreement timeline must place selection before the
sampled address ACK/NACK and after the observed write STOP. The old/fixed
outcome table and each selected card are generated from those checked records.
The separate trace audit independently decodes saved pin transitions. These
checks bind the presentation to the supplied evidence; they do not
independently prove the simulator, validate every model assumption or prevent
later file modification.

## Scope

The [fixed experiment plan](../../docs/archive/peripherals/eeprom-breakpoint-plan.md) defines the
18-case matrix. Eight paired runs cover both source versions, both selected
models and two decision delays. Four fixed-model baselines are allowed to
find the same defect. Six controls cover ordinary 1 ms scheduling, a device
that never becomes ready, agreement after programming, premature ACK and a
proposal made stale by a long hold.

The device is a bounded one-byte EEPROM model at address `0x50`, word address
`0x03`. The 2 ms programming interval and 5 ms oversleep are explicit test
conditions. Native helpers execute three unchanged functions extracted from
the [published upstream fix and its parent](https://github.com/zephyrproject-rtos/zephyr/commit/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83),
with supplied I2C, time and sleep shims. This is not a complete Zephyr kernel,
target-CPU simulation or physical hardware measurement. Source extracts retain
their Apache-2.0 license and Vestas Wind Systems attribution in the generated
driver directory.

The [Microchip 24AA00/24LC00/24C00 datasheet](https://ww1.microchip.com/downloads/aemDocuments/documents/MPD/ProductDocuments/DataSheets/24AA00-24LC00-24C00-Data-Sheet-20001178J.pdf)
grounds the selected STOP-triggered programming and busy NACK behavior. The
instant-ready mock deliberately omits that delay; it is not another conforming
model of programming. Host assistance dispatches firmware from the declared
transaction shape. Device models consume actual public RX and confirmed wire
boundaries rather than intended requests.

The contribution demonstrated is an inspectable breakpoint and selected
continuation around a real driver defect. No unique bug-detection power,
productivity improvement, physical interoperability, originality proof or
competition selection is established.
