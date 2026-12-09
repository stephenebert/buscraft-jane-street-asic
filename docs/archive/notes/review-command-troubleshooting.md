# Running the review checks

The [native test guide](../../../test/README.md) gives the pinned Python dependencies
and Icarus setup. Historical reports retain the exact commands and environments
used for those runs. Use these current commands with a new output directory for
each execution; one experiment's output directory is not another's workspace.

The public-port mutation catalog needs `make`, Icarus and an existing environment
with the dependencies from `test/requirements.txt`, including cocotb 2.0.1.
Activate that environment or invoke its Python explicitly. For the repository's
documented `.venv` setup:

```sh
.venv/bin/python tools/check_current_core_mutations.py \
  --output build/public-port-mutations-new
```

If Icarus is not on PATH, add `--iverilog /absolute/path/to/iverilog`. The runner
uses its own Python environment for cocotb and retains `run.log`, any
`results.xml`, and `case-result.json` for every launched case. The aggregate
`report.json` remains failed if a baseline exits unsuccessfully, a suite is
incomplete, or an infrastructure error occurs. A simulator crash after writing
XML does not turn its partial observations into a passing run. Start with
`infrastructure_errors` and `log_path` in the case result when diagnosing a
missing import, unavailable tool, malformed XML or timeout.

The catalog has a 13-case baseline and nine public-port defect controls. It is
separate from the independent instruction-model controls in the
[current-core report](current-core-verification.md); their counts are not added.

The saved acquisition check needs Python 3.11 or newer, but no simulator or
cocotb. Use a distinct output path even if you already ran the README command:

```sh
python3 -O tools/check_acquisition_packet.py \
  --packet fresh-runtime --output build/acquisition-review-optimized-new
```

This verifies the archived experiment with the trusted checkout's verifier.
It does not start a new Linux run. The [acquisition guide](../../../experiments/reply_sequence_acquisition/README.md)
gives that separate execution command and its runtime prerequisites.

The commands in the [November 4 report](review-fixes-20261104.md) remain a
historical record. Its reported full software regression is bound to detached
snapshot `b5277ba`, not every later version of `main`.
