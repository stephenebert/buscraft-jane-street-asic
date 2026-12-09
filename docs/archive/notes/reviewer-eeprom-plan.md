# EEPROM-led reviewer package: validation plan

September 27, 2026. Extend the existing one-command reviewer package to make
the source-grounded EEPROM breakpoint the entry point, followed by the
preserved SPI/UART studies. This changes packaging and presentation, not the
EEPROM workload, expected driver behavior, RTL, physical inputs or prior results.

## Before execution

Commit the implementation inputs. The wrapper must reproduce that committed
revision through a clean local clone and reject relevant uncommitted changes.
For the release check, first obtain a fresh full HTTPS clone from the private
repository and invoke its `./demo/reviewer/run.sh`. No SSH or remote compute
is needed. Existing working files must remain outside the clone and unchanged.

The runtime keeps the original pinned Linux ARM64 Python/CAD suite. Add a C/C++
toolchain and Make from the existing dated Debian snapshot. Pin cocotb 2.0.1,
its runtime dependency and build requirements by version and artifact hash.
ARM64 cocotb is built from its pinned source distribution. Download and verify
the existing exact Zephyr source/license bytes during the image build.
Use a dedicated `vvp` launcher with the pinned suite's Linux loader/libraries
and the caller's base Python, avoiding the suite wrapper's Python override.
Smoke-test that exact launcher at image build, then test cocotb embedding in the
complete EEPROM run. A native macOS result cannot validate that Linux path.

During execution, require a read-only source mount and container root, hidden
prior build products, fresh writable evidence output and `--network none`.
Pass an explicit source cache; a missing or corrupt file must fail without
falling back to networking. Compile new native helpers inside each run.

## Required evidence

1. All 18 existing EEPROM cases pass with the unchanged 58-word firmware,
   eight paired/fixed comparisons and six controls. The two independent
   source/trace auditors and existing viewer must accept the new report.
   Verify auditor identity, report identity, exact case/comparison coverage,
   artifact hashes and the clean source snapshot before marking the package
   complete. Expected driver errors and deliberate refusals remain required.
2. Compare the new run with the original native result: all 18 native final
   outcomes and decoded wire streams must agree. Compare the saved pin
   transitions, model histories and response records as a stronger
   reproducibility check. Compiler binaries, paths, runtimes and source hashes
   may differ and must be recorded explicitly, not called byte-identical.
3. The existing SPI/UART acceptance gates still pass. Check all 23 saved
   observation files against the prior package; preserve the original formal
   assumptions, unknown SPI gaps and mutation controls.
4. The combined page leads with the actual EEPROM outcomes, explains the
   host/chip split, labels its viewer as recorded runs, and links the native
   source and trace audits, exact firmware, provenance and supporting studies.
   Inspect the generated page and its local evidence links.
5. Existing-output refusal must leave evidence unchanged. Repeat a bounded
   interruption check because the package now has a new subprocess stage;
   interruption must remove its container and cannot produce a completed report.

Focused acceptance tests must reject missing/duplicate EEPROM cases, failed
audits, incomplete comparisons, wrong report/source bindings and altered
artifacts. Separate source-transport tests must reject every missing/corrupt
cached file before compiler invocation and prove no network fallback. The
original SPI/UART acceptance tests remain required.

Keep failed attempts and their logs. A packaging failure can be repaired, but
do not change experimental criteria to make the run pass. Write a new result
record and review with exact commits, dependency receipts, attempts and limits;
do not replace any historical result. The physical flow is not rerun because
its inputs are unchanged. Same-laptop fresh-clone reproduction does not prove
another host or physical board works.

## Optional physical work

The [hardware plan](eeprom-hardware-plan.md) separates laptop preparation,
purchase, physical transport testing and the later exact-driver run. It is a
plan, not an achieved physical demonstration or an authorization to buy boards.
