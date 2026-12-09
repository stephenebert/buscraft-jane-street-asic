# One command for the reviewer evidence

September 26, 2026. The combined SPI and UART package completes from a clean
committed checkout using the pinned Linux ARM64 runtime:

```sh
./demo/reviewer/run.sh
```

The [instructions](../../../demo/reviewer/README.md) explain Docker prerequisites
and the fresh output directory. The generated `result/index.html` leads with
the question **firmware fix or chip limit?**, then links both demonstrations,
their raw evidence and the exact source and runtime manifests.
The record (`results/reviewer_package.json`, not included) binds this validation to source
`9b5ab8bd38a9848c67f4bd834ef36b5aa7548c3a` and aggregate report SHA256
`f518fa46deecce868ccbcfd93381b4d7835bb11d75fd8adeed42e18bcfb38b4d`.

## What reproduced

The SPI repair passes all 2,048 transactions at the declared 300 ns gap.
All 8,192 primary comparisons, 2,048 positive-control transactions and eight
altered-input controls reproduce. The coupled-RTL formal query again yields
the conditional 150 ns exclusion and its later satisfiable control; 200 and
250 ns remain unknown. The UART repair passes all 24,576 valid-frame and
800 malformed-frame cases, with all 51,536 declared model/RTL comparisons
agreeing and the mutation and shifted-input controls detected.

All 23 JSONL observation files (16 SPI and seven UART) are byte-identical to
the earlier native runs. Group counts, public observations and formal
assumptions are unchanged. The historical SPI runner differs only in the
previously documented error-path guard move. Platform-specific binaries,
paths, timings and solver witnesses need not be byte-identical.

The fresh experiment stage took 210.50 seconds in this invocation, excluding
dependency installation. This is a recorded duration, not a controlled speed
comparison. The full source manifest covers 393 tracked files, each matching
the frozen commit. All 116 parent/child manifest entries verify, the source
remains unchanged, and the container exits successfully and is removed.

## Runtime and failure checks

The runtime pins Python 3.11.14, a digest-addressed base image, Debian packages
from a dated snapshot, and the official September 19 OSS CAD Suite archive
with its exact byte count and SHA256. The successful invocation reused the
dependency layers built in the first attempt; both experiments ran afresh.
Source and container root are read-only, networking is disabled during
execution, and tmpfs hides prior build products. Host virtual environments,
host simulator installations and unrelated uncommitted I2C files are absent.

The first attempt built and verified the runtime but failed before simulation:
Docker could not create a child mountpoint beneath the read-only source.
The fix creates an empty ignored `build` directory before mounting the source.
The failed attempt and all logs are retained; no experiment criteria changed.

Seven helper tests pass two positive cases and 28 required refusals, including
corrupt evidence, mismatched sources, escaping paths and missing controls.
They exercise the real acceptance helpers, not simulations or a mocked
validator. Reusing the completed output is refused with all 1,562 files
unchanged. A separate interrupted invocation exits 143, removes its entire
container, preserves partial evidence and leaves no completed report; the
main run continues unaffected. All 19 local URLs linked across the three
pages return the exact expected files, and the combined page's layout and
displayed counts were inspected in the browser.

The supplied Yices version banner says `x86_64-pc-linux-gnu`; a read-only
inspection found its actual executable to be ELF64 AArch64 (`e_machine=183`)
and its wrapper to use the AArch64 loader. Both facts are retained in the
runtime audit. Other host architectures and x86 emulation were not tested.

## Scope

This milestone makes the existing engineering contribution reproducible and
reviewable. It does not change production RTL, firmware requirements,
physical configuration or the originality argument. The physical-flow audit
is copied as historical evidence, not rerun. Ideal digital simulation and
bounded formal reasoning retain their existing assumptions; physical adapter
operation, jitter, SDF and silicon measurements remain untested. The repository
remains private pending an authorized public release.
