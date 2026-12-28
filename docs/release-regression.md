# October 2026 software release regression

> **Historical instructions.** For the 50 MHz submission, use the [release checks](current-release.md). The steps below reproduce the earlier software tests with their original fixtures.

Use Python 3.11 or newer, a C compiler, Git, `unzip`, and Icarus Verilog
(`iverilog` and `vvp` on `PATH`). Restore the fixtures
below first. From the repository root, create the Python environment and run:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir pytest==8.4.2 cocotb==2.0.1 pyserial==3.5
.venv/bin/python tools/run_release_regression.py --output build/release-regression
```

The [October 28 software repair](../results/software_edge_case_repair_20261028.json)
passed all 1,810 tests in 143 modules from a clean checkout of `6016588` using
the fixture setup below and an existing qualified Python environment. Its 16
new test methods cover ARM failure recovery, complete numeric argument parsing
and validation under optimized Python. To run just these tests, with the same
Python environment and a C compiler:

```sh
.venv/bin/python -m pytest -q test/test_controller_arm_failure.py \
  test/test_max31855_cli_validation.py test/test_application_recovery_validation.py
```

The focused tests use callback stubs, a compiled application with IIO access
tripwires, and synthetic runner fixtures. They do not require a board or Docker.

The subsequent [transport and cleanup repair](../results/transport_cleanup_repair_20261028.json)
passed 1,833 tests in 146 modules from a stable modified working tree with the
three new modules explicitly included. It adds standalone sensor cleanup and
restart checks, counted controller writes, Unicode replies, and paired host/server
tests over a local pseudoterminal. Run these focused checks with:

```sh
.venv/bin/python -m pytest -q test/test_max31855_cleanup.py \
  test/test_controller_reply_write.py test/test_controller_serial_integration.py
```

The paired test executes both serial endpoints but substitutes board and kernel
callbacks. It checks framing and cleanup, not USB timing. Separate fresh runs
passed all eight Linux sensor profiles and the 13-case controller/RTL workload
under Unix MicroPython with a 128 KiB heap and CPython. Those runs reused
qualified dependencies; the receipt records their source identities and limits.

## Clean-checkout rehearsal

The October rehearsal record, `clean_checkout_rehearsal_20261028.json`, reports
**1,833 tests in 146 modules**, with no failures, errors or skips, from a new
full-history clone at `e8990c518d46b374d2d98441a7a9ea49e9d7282b`. All tests
were discovered from tracked files, without `--include`; 46 simulator/fixture
modules were explicitly excluded. The run took 171.431 seconds, with identical
before/after hashes for all 2,305 tracked files.

This rehearsal used the commands here with a new isolated Python 3.12.14
virtual environment and `pip install --no-cache-dir`. `pip check` reported no
broken requirements. The three release fixtures were downloaded again,
checksum-verified and restored, including the October 27 FPGA override below.
The report `clean_checkout_regression_20261028.json.gz` and logs in
`clean_checkout_rehearsal_20261028_evidence.tar.gz` preserve the exact selection,
package versions, download hashes and per-module results. The rehearsal record,
report and logs are outside this checkout.

The Python interpreter, native compiler and operating system were reused on
the same host. Restored controller, Pico and FPGA observations were not
regenerated. This verifies the documented software setup; it does not rerun
Linux/QEMU, RTL, physical design, SDF or board/silicon measurements. [E37]

## Restore the software-test fixtures

The implementation follow-up release contains the source cache, controller
observations and built Pico/FPGA fixtures used by this suite. Its additive
historical-fixture ZIP supplies three retained helper-check modules with their
pinned assembler, earlier netlist/constraints and standard-cell library. Use a clean,
full-history checkout at `9ee80c9896192451609aee4ec20e34294c5625ac` for the
release source, or a later checkout whose fixture source checks still pass.
These inputs are reused observations and build products; restoring them is not
a controller, firmware or FPGA rebuild. Changes to those source files require
new matching fixtures rather than bypassing their hash checks.

The commands below use GitHub CLI and require access to the original
engineering releases. Download
`buscraft-review-followup-9ee80c9.zip` and
`buscraft-regression-fixtures-20261018.zip` from
`buscraft-review-2026-10-18-followup`. The following checks compare both archives
against their expected SHA-256 values before extraction.
Use new destination directories and stop if any command fails:

```sh
mkdir -p build/release-inputs
gh release download buscraft-review-2026-10-18-followup \
  --repo stephenebert/buscraft \
  --pattern buscraft-review-followup-9ee80c9.zip --dir build/release-inputs
gh release download buscraft-review-2026-10-18-followup \
  --repo stephenebert/buscraft \
  --pattern buscraft-regression-fixtures-20261018.zip --dir build/release-inputs
python3 - <<'PY'
import hashlib
from pathlib import Path
expected = {
    "buscraft-review-followup-9ee80c9.zip": "8ede5e74fda03d497f6f041aa31a3b78835149203d4b55f42051ea3dad9b14fb",
    "buscraft-regression-fixtures-20261018.zip": "b11ff1cb129d78014bfc31465b9acf092fc01594250c0fa61a9902ebba6f8b46",
}
for name, digest in expected.items():
    actual = hashlib.sha256((Path("build/release-inputs") / name).read_bytes()).hexdigest()
    if actual != digest:
        raise SystemExit("Archive checksum mismatch: " + name)
print("Both archive checksums match")
PY
python3 -B tools/package_review_followup.py verify \
  build/release-inputs/buscraft-review-followup-9ee80c9.zip
unzip -q build/release-inputs/buscraft-review-followup-9ee80c9.zip \
  -d build/release-inputs/followup
unzip -q build/release-inputs/buscraft-regression-fixtures-20261018.zip \
  -d build/release-inputs/historical
cp -R build/release-inputs/historical/payload/build/. build/
export BUSCRAFT_REGRESSION_INPUTS="$PWD/build/release-inputs/followup/evidence/build"
cp -R "$BUSCRAFT_REGRESSION_INPUTS/auto-regression-sources" build/auto-regression-sources
cp -R "$BUSCRAFT_REGRESSION_INPUTS/application-search-20261002" build/application-search-20261002
export BUSCRAFT_REGRESSION_RUN="$BUSCRAFT_REGRESSION_INPUTS/claude-followup-20261017-01"
cp -R "$BUSCRAFT_REGRESSION_RUN/mcp-pico-current" build/regression-pico
mkdir -p build/regression-pico/firmware/generated
cp build/regression-pico/notices/GENERATED-mcp23017_program.h \
  build/regression-pico/firmware/generated/mcp23017_program.h
export BUSCRAFT_MICROPYTHON_EVIDENCE="$BUSCRAFT_REGRESSION_RUN/controller-micropython-128k"
export MCP_PACKAGE_NOTICES="$PWD/build/regression-pico/notices"
export MCP_PACKAGE_BUILD_REPORT="$PWD/build/regression-pico/report.json"
export MCP_PACKAGE_FPGA_RESULT="$BUSCRAFT_REGRESSION_RUN/mcp-fpga-current/result.json"
```

The archive keeps the generated header in its notices but omits its duplicate
build-tree copy. The commands restore that duplicate in a separate fixture
copy. The package tests check its bytes against the retained build report;
the extracted evidence and archive remain unchanged. Keep these environment
variables set when running the suite. A new 13-case controller run can replace
the retained one using the
[controller runtime instructions](../experiments/micropython_controller/README.md).

## Updated FPGA fixture for the October 27 repair

For `c43be0e` and later checkouts with matching FPGA sources, also restore the
additive fixture below. The older FPGA report correctly rejects the repaired
testbench source; it must not be edited to bypass that check. The two older
ZIPs above still supply the Pico, controller and historical software fixtures.
Keep them unchanged and override only `MCP_PACKAGE_FPGA_RESULT`.

```sh
gh release download buscraft-revalidation-2026-10-27 \
  --repo stephenebert/buscraft \
  --pattern buscraft-regression-fpga-20261027.zip --dir build/release-inputs
python3 - <<'PY_CHECK'
import hashlib
from pathlib import Path
archive = Path("build/release-inputs/buscraft-regression-fpga-20261027.zip")
expected = "0805048c03eb05a02a4f74db80973e74aae5e6fc2af64640cabd5f98d1fd469b"
if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
    raise SystemExit("FPGA fixture checksum mismatch")
PY_CHECK
python3 -B tools/package_fpga_fixture.py verify \
  build/release-inputs/buscraft-regression-fpga-20261027.zip
unzip -q build/release-inputs/buscraft-regression-fpga-20261027.zip \
  -d build/release-inputs/fpga-20261027
export MCP_PACKAGE_FPGA_RESULT="$PWD/build/release-inputs/fpga-20261027/fixture/result.json"
```

This packet contains the fresh FPGA simulation/build result and all 44 files
bound by that result, including its bitstream, logs and source snapshots.
The recorded hashes show that all 20 FPGA source files match `c43be0e`.
The verifier checks those hashes against the archived source snapshots.
The build itself records its original base and local testbench repair; it is
not relabeled as a build from the later commit. Restoring it is not another
FPGA build or a test on a physical board. The relocated fixture passed all 29
package and alteration checks from the clean checkout.

The archive also contains its packaging tool. To package another qualified
FPGA build, run `tools/package_fpga_fixture.py package --help`; each bound source
must match both the supplied checkout and the explicit commit.

## What the command checks

Use a new output directory under the repository's `build/` each time; the
native-session check requires that location. This command discovers every tracked
`test/test_*.py` module, plus tracked pytest/unittest modules under `demo/`, `experiments/`, `tools/` and `fpga/`. It also runs the standalone startup checks and compiles/runs
the native C EEPROM session through its own CLI. There is no fixed
list of test counts that can silently omit a newly committed test. For a new
test not yet tracked, add `--include test/test_new.py` explicitly. Untracked
studies are not included automatically.

The standalone `test/test_sensor_service_rtl.py` adapter test also runs here.
It compiles the current RTL with Icarus and checks sensor restart and peer UART
behavior through an SDK-shaped facade at both declared clocks. This is a
functional simulation, not a board test or timing qualification. The other
cocotb suites remain separate simulator checks.

Each software test module runs in its own Python process. This avoids name
collisions between, for example, several different `test_audit.py` modules and
keeps process-global test traps isolated. The detached waveform consumer still
rejects a preloaded timing model and blocks model imports and reference/generator
execution; collection itself no longer installs these traps in unrelated tests.
The guard regression exercises both directions in fresh processes.

`report.json` records the selected source hashes, each command, per-module logs
and JUnit results, failures, skipped cases, and exclusions with reasons. A test
skip, collection error, missing dependency, empty collection or timeout prevents
a passing result. `--plan-only` writes the complete selection without running it.

The report labels HEAD as `base_commit`, not the identity of a modified tree.
Before and after each run, the verifier hashes all tracked files, any extra
test modules named explicitly and the runner. Git status records existing edits. An initially dirty
but stable tree is allowed. Any tracked/explicitly included file change during
the run prevents a passing result. Unrelated untracked work is not read. The
report also identifies the reused Python binary, pytest/cocotb/pyserial package files and
native source cache; this is not a claim of rebuilt dependencies or a captured
operating-system image.

Some source-generation tests compile the pinned Linux inputs restored above:
`build/auto-regression-sources` and
`build/application-search-20261002/Linux-GPL-2.0.txt`. The tests check their
upstream hashes. Missing inputs fail visibly rather than being skipped.
The runner does not fetch dependencies, change repository settings or launch
hosted jobs.

Set `BUSCRAFT_MICROPYTHON_EVIDENCE` to a restored, valid 13-case controller run,
or produce a new run following the
[controller runtime instructions](../experiments/micropython_controller/README.md).
The evidence-mutation tests use that input and its source hashes. Leaving the
variable unset reports eight skipped tests and makes the regression incomplete;
it is not a successful release check. The dependency receipt hashes this
explicitly selected evidence directory too.

The 29 MCP23017 package-mutation cases need a valid current package build,
FPGA result and complete notices. Set `MCP_PACKAGE_NOTICES`,
`MCP_PACKAGE_BUILD_REPORT` and `MCP_PACKAGE_FPGA_RESULT` to those artifacts;
see the [bring-up build instructions](../demo/mcp23017-bringup/README.md).
Those inputs are optional for running the remaining checks, but absent package
inputs leave these cases explicitly skipped and the whole result incomplete.
Old notices must not be substituted for changed current source files.

## Separate simulator and experiment checks

Cocotb-only files need a simulator and a DUT; pytest cannot execute them. They
are individually recorded as `simulator` exclusions, not counted as passing
software tests. Standalone experiment checker scripts that need an existing
run directory are individually recorded as `fixture_cli` exclusions. Use the
corresponding experiment's documented runner for those results.

Five scripts have pytest-shaped methods but initialize their fixtures only in
their CLI. They are explicitly excluded from pytest collection:

| Script | Required invocation after restoring its evidence |
| --- | --- |
| `experiments/io_timing_envelope/test_audit.py` | `RUN_DIRECTORY --reference REFERENCE_DIRECTORY` |
| `experiments/io_timing_envelope/test_verdict.py` | `RUN_DIRECTORY --reference REFERENCE_DIRECTORY` |
| `experiments/repair_routed/test_audit.py` | `--evidence EVIDENCE_DIRECTORY --output RESULT_FILE` |
| `fpga/ulx3s/test_build.py` | `--build-dir COMPLETED_BUILD --suite OSS_CAD_SUITE` |
| `fpga/ulx3s-mcp/test_build.py` | `--build-dir COMPLETED_BUILD --suite OSS_CAD_SUITE` |

The native EEPROM session is instead run automatically as
`demo/eeprom-pico/test_session.py --output FRESH_DIRECTORY`. Its receipt must
confirm successful compilation, tests and source consistency, with no skips.

The normal hardware suite remains `make -C test`; the detached SPI/UART replay
remains `tools/replay_workflow_export.py --bundle ...
--expected-contract-sha256 ... --output ...` in its isolated simulator process.
Its model/import guards are enforced during actual replay. The broad software
command includes the standalone adapter RTL check above, but does not rerun
cocotb suites, Linux/QEMU, physical design, SDF or board/silicon measurements
and must not be described as full hardware verification.
