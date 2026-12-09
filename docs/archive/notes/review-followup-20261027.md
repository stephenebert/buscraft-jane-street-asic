# October 27 review follow-up

A review found weaknesses in host error handling, evidence commands and a few
tests. The fixes leave the three production RTL files byte-identical to the
frozen hardware baseline.

## What changed

- A completed loader rejection keeps the shared link usable. The selected
  engine can STOP and retry without resetting a running peer. Transport errors
  still invalidate the link. The continuous controller refuses manual clock
  stepping while PWM owns the clock.
- The Linux fixture accepts negative error replies while rejecting impossible
  positive transfer counts. The host module no longer refers to the removed
  `no_llseek` symbol.
- Evidence restorers refuse optimized Python where their archived checks use
  assertions. Other archive checks now stay active under optimization. A failed
  hosted audit returns a failing process exit status.
- Tests avoid the standard-library `test` package collision. Dependencies,
  fresh output paths, protocol limits and the current instruction reference are
  documented at the entry points.
- Race and pulse wrappers preserve observations but return exit 2 when qualified
  observations disagree with the prediction. Their source checkout is mounted
  read-only; the new output directory remains writable.

## What we reran

The combined software regression passed **1,629 cases in 120 modules**, with no
failures, errors or skips. It explicitly excluded 46 simulator or fixture
modules. It used the installed Python environment and restored fixtures, with
no source changes during execution. This is separate from the earlier clean
checkout's 1,614-case run.

All five current-top boundary cases passed on both engines. The skip test now
checks distinct outcomes at word 126, and the unwritten-fetch test seeds a stale
PAUSE instruction. Three deliberately broken core copies each failed the
intended test. The production core was unchanged.

Manual board facades on both engines and a continuous-clock facade on engine 1
passed their independent audits and altered-evidence controls. The kernel
module, ABI, Pi overlay and repaired fixture built against retained Linux 5.13
headers. The Linux 6.12 API was inspected, but a 6.12 build was not performed.

The [receipt](../../../results/review_followup_20261027.json) binds source hashes and
records the checks. The evidence ZIP (`results/review_followup_20261027_evidence.zip`, not included)
contains logs, JUnit results, selected host observations and a member hash
manifest. It includes the failed attempts: an initial invocation used Python
outside the virtual environment; the next run rejected a documentation-only
helper change against an older Pico fixture. We restored that helper's exact
bytes and kept the explanation in the capability guide. Historical archives
and their hashes are unchanged.

The write-up now defines register names, pin maps, permissions and loader
exchanges at first use. Its recovery command includes every required argument.
This follow-up does not rerun the full Linux matrices or physical design, and
it does not supply SDF, board or silicon measurements.
