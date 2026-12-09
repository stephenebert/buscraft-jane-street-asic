# November 4 review fixes

The review fixes add a working continuous-clock sensor controller, stronger
firmware boundary tests, portable reproduction commands and a repository-anchored
check of the saved acquisition evidence. **The production RTL and frozen 20 MHz
baseline are unchanged.** The new work is software validation and digital
simulation; it does not establish board operation or measured timing.

The [compact receipt](../../../results/review_fixes_20261104.json),
evidence packet (`results/review_fixes_20261104_evidence.tar.gz`, not included) and
[file inventory](../../../results/review_fixes_20261104_manifest.json) retain exact
inputs, results, hashes and earlier unsuccessful attempts. Test groups overlap;
the counts below must not be added together.

| Check | Result | Scope |
| --- | --- | --- |
| Full release regression | 2,254 passed; no failures, errors or skips | 187 selected modules, 54 explicit exclusions; Python 3.13.5 with the standard-library `test` package present; restored, hash-checked historical fixtures |
| Adapter policy tests | 121 passed | Framing, failures, readiness, image/clock binding, serial cleanup and peer preservation |
| Continuous sensor service | Four 20/40 MHz restart/no-restart scenarios passed | CPython, SDK-shaped facade and unchanged public-pin RTL; watchdog rejection/recovery and UART comparisons |
| Offline startup | 15 passed | Includes the current `flex-v3` profile and zero Pico UIO output enables; synthetic API calls |
| Current-core boundary suite | 13 baseline tests passed; all nine named defect controls rejected | Nine deliberately mutated source copies, 81 mutant test executions; compile/import failures do not count as detections |
| Firmware/tool boundary checks | 158 passed normally and with `python -O` | Generator budgets, image validation and reply contract; eight later error-wording tests also passed |
| Portability/checker subset | 280 passed | Import collision, source exports, tool selection, optimization guards and retained-source integrity |
| Acquisition archive wrapper | Three pinned archives passed; 10 unit tests passed normally and with `python -O` | Manifest inventories of 344, 323 and 426 files; repository verifier re-audits saved observations |

The full regression used detached local snapshot
`b5277ba1a26ad2245599d5fe373622e0bc7d548c`, based on
`a20ffeb94088d6f43561d6b3db449501a3752e76`. It took about 228 seconds, with
stable source hashes and a clean tracked tree afterward. It includes the
standalone Icarus sensor-adapter test, but excludes the separate cocotb suites,
Linux/QEMU execution and physical flows. The original raw report's older
“no RTL” scope label is retained; the accompanying summary corrects that label.
The only subsequent runner code edit changed that descriptive string. The
[equivalent setup](../../release-regression.md) still requires the documented fixtures;
this was not a rebuild of their dependencies.

## Continuous sensor service and failure handling

The new [sensor service guide](../../../demo/asic-bringup/SENSOR-SERVICE.md) gives the
board-side API and raw serial harness protocol. It is separate from the existing
bounded MCP/P2 event controller. The service consumes a generated image's
frequency, encoding, digest, word count and output permission, verifies the
hardware identity and all 128 instruction/validity slots, and retains the
verified image's clock and engine binding. A later coherent change of both
controller and SDK clock settings cannot reuse that image authorization.

After diagnostic reads finish and the application buffer is enabled, the
**external test harness** explicitly declares readiness. The controller sends
exactly selected-engine STOP then START: six loader frames. It does not infer
readiness from read count or application intent. At both simulation clocks,
five diagnostic reads consume the sequence; the restart restores
`01941400`, `01951401`, `ff5c1400`. Without it, acquisition repeats
`ff5c1400`. UART output and output-enable agree at every common core cycle
between the paired runs: 390,322 cycles at 20 MHz and 755,522 at 40 MHz.

The harness must check sensor status after the last read and before accepting
its rows. A prolonged selection faults the firmware; the post-read check rejects
it, and an explicit selected restart recovers. An SO pull-up and the documented
bus timing remain required. A pull-up alone does not detect every interrupted
frame: after 20 healthy bits, release can produce `01941fff`, still a plausible
25.25 °C with the fault bit clear. Status checking does not validate arbitrary
out-of-contract timing or prove every sampled bit correct.

The selected sensor engine is fixed for the service lifetime. EOF and ordinary
service `close()` stop that sensor while preserving the shared PWM and peer.
Unknown framing invalidates the controller without a speculative command or
peer reset; `shutdown_all()` is the explicit global shutdown. Both serial
servers disable Ctrl-C interception only on MicroPython's actual stdin and
restore the caller-declared character afterward. This behavior was tested with
facades, not an on-device MicroPython session.

Other adapter repairs separately sample response data after observing ACK,
normalize startup failures to `LoaderError`, and keep selected STOP available
after recoverable engine/state errors. A rejected bounded ARM no longer consumes
its one-shot timestamp. Current `flex-v3` controllers now default to
identity/readback; older `flex-v3` hardware requires an explicit ACK-only
compatibility choice, while `legacy-v1`/`flex-v2` retain their ACK-only defaults. Historical big-endian receipt hashes retain their meanings and now have
encoding labels; canonical image hashes use the generator's little-endian format.
Ownership audits remain enabled. No controller-speed or deadline claim was added.

## Firmware, core checks and reproduction

SPI/I2C generators reject a transfer that cannot finish within its default
watchdog, including the configured readback allowance. Explicit larger watchdog
values remain available. External stretching and host delays consume the same
budget. Normal generated images and the six qualified reply-sequence images
remain unchanged. The reply firmware retains its 819.2 µs selection watchdog;
the documented contract now includes phase maxima and an 800 µs CS-low bound.
See the [production contract](../../../experiments/reply_sequence/PRODUCTION.md).

The [current-core mutation catalog](../../../test/current_core_mutations.json) covers
PC fallthrough at address 127, JPIN's high target bit, START after fault, watchdog
expiry while paused, snapshot invalidation after state changes and other frames,
readback masking after CLEAR, duplicate self-ownership, and disable-low stopping.
Each injected defect fails its paired check. This finite catalog improves
coverage without changing the core or claiming exhaustive verification.

Test imports and documented commands avoid collision with CPython's `Lib/test`.
Standalone validators that depend on assertions refuse optimized execution.
Reproduction tools use explicit executable arguments or `PATH`, and source
exports can resolve pinned historical sources without requiring a Git checkout.
The regression inventory now includes relevant `tools/` and `fpga/` tests and
records exclusions individually. Earlier evidence keeps its captured source
versions; fixing a current tool does not silently requalify an old experiment.

## Saved evidence and document corrections

`tools/check_acquisition_packet.py` takes its trust anchors from the checkout.
It checks the pinned archive hash before parsing, verifies the complete manifest,
then invokes the repository verifier. It does not execute a verifier supplied by
the archive. All three existing acquisition packets passed this wrapper under
optimized Python; manifest alterations, traversal, symlinks, archive rewrites and mutations
during re-audit are rejected by the tests.

A wrapper pass means **integrity and independent re-audit of saved evidence**.
It is not a new Linux boot, and it does not convert the original failed aggregate
into a pass. That original result remains failed: its missing-arm negative
control was classified with an incomplete allowlist. The separate re-audit
requires the expected absent arm and wrong rows together with the generic
SPI/UART/transport checks. The prior observations and original result are unchanged.

The README now leads with the illustrated write-up and the cheap pinned check.
Entry pages explain that Linux runs in QEMU against simulated RTL and chip time
pauses during fixture IPC. The acquisition explanation credits readiness and
ARM to the harness/controller. Broken links into ignored build directories,
stale release references and inconsistent setup instructions were corrected.
The current-layout figure is derived from retained current-circuit GDS, with
source hashes and geometry consistency checks; no CAD flow was rerun to draw it.
PDF export and visual review are recorded separately from these test results.

## Retained unsuccessful attempts

The packet includes the first current-core test attempt, which collected zero
tests because a simulator wrapper set an incompatible `PYTHONHOME`; that is an
environment failure, not a detected RTL defect. It also includes the first full
regression: 2,237 passes and 17 failures. One expected error-message assertion
was stale; 16 index tests were blocked by a stale live-tool hash. After those
assertion/metadata corrections, all 2,254 cases passed. Earlier portability
failures and their logs are retained. No failed observation is relabeled as a
successful execution.

## Check or rerun

From a trusted checkout, authenticate the new packet using its external receipt:

```sh
python3 - <<'PY'
import hashlib, json
from pathlib import Path
r = json.loads(Path('results/review_fixes_20261104.json').read_text())
for item in (r['evidence_packet'], r['inventory']):
    actual = hashlib.sha256(Path(item['path']).read_bytes()).hexdigest()
    if actual != item['sha256']:
        raise SystemExit('SHA-256 mismatch: ' + item['path'])
print('Review packet and inventory match the repository receipt')
PY
```

The inventory lists every packet member, byte count and digest. The packet is a
record of these new results and relevant source files, not a replacement for the
full repository, historical fixture downloads or the three existing acquisition
archives. From a configured checkout, the following produce new results:

```sh
python3 -m pytest -q test/test_adapter_review.py test/test_continuous_service.py
python3 -m pytest -q test/test_sensor_service_rtl.py  # Icarus on PATH
python3 tools/check_current_core_mutations.py --output build/current-core-review
python3 -O tools/check_acquisition_packet.py \
  --packet fresh-runtime --output build/acquisition-review
```

Use new output directories. The complete software command and fixture
requirements remain in the [release regression guide](../../release-regression.md).

Both repositories remain private. Publication and successful hosted shuttle
qualification remain separate owner decisions. No new board/silicon measurement,
SDF run, hosted GDS build or paid service is represented by these results.
