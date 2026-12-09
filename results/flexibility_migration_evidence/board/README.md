# Board migration evidence

These are source-bound local digital runs for the candidate `flex-v2` engines 0
and 1 and the preserved `legacy-v1` profile. They used the cached ARM64 Docker
image recorded in `manifest.json`, with networking disabled. No Pico, Pi or
manufactured ASIC was operated. The SDK facade preserves actual microcotb byte
value types and forwards pin samples to real RTL; it is not a complete SDK or
RP2350 CPU simulation.

Each run directory contains byte-for-byte execution, test, audit and corruption
control receipts. `transcript-and-source.tar.gz` holds the complete public pin/RPC
transcripts and the executed source snapshot. The manifest records the SHA256 and
length of every archive member as well as the outer archive. The current six runs
are named in `results/flexibility_migration_board.json`; earlier development runs
remain preserved alongside them. Restored current snapshots are re-audited from
their own source trees, including the actual wrong-Pico-drive release control.

To re-audit a run, make an empty directory, copy that run's JSON receipts into it,
then extract its archive there. From the extracted `source` directory run:

```
python3 -m experiments.asic_board_loader.audit /absolute/path/to/restored-run
```

For a continuous run use `experiments.continuous_board.audit` instead. These
observers need only the Python standard library. Running the simulation again
requires the pinned simulator, cocotb and SDK dependency setup described in each
experiment README. `test-results.xml` is the byte-identical simulator XML renamed
to avoid the repository's generic results.xml ignore rule.

The first continuous candidate attempt is retained under `retained-failure`.
It exposed a legacy check that required external engine-0 I2C lines to be zero
during startup. The corrected helper checks only Pico-owned UIO bits, which is a
zero-bit mask for the candidate. An independent corrupted cleanup receipt also
exposed an audit check limited to the selected bank; the corrected audit checks
that explicit global close releases both banks. Cross-review then added an
actual quiet-pin Pico-mask fault: release the host driver while preserving the
peer's continuous clock, rather than relying only on a spoofed API readback.

## Source attribution

The Tiny Tapeout MicroPython SDK source snippets are unmodified files from
revision `d485c7a9986336024e35d790568fca33be1c5665`, copyrighted by their upstream
authors (including Pat Deegan). The pinned repository's LGPL-2.1 text is supplied
in `third_party/TinyTapeout-SDK-LICENSE`; upstream URLs and hashes remain in the
archived source records. They are used for API inspection, not imported as a
physical SDK in these simulations.

Microcotb source from revision `81f249849ba6cdbdfa5a54afd727cd7cd8fe7921` is retained
unchanged with its LGPL-2.1 LICENSE in every archive. Individual source notices,
including BSD-3-Clause notices in cocotb-derived type files, remain intact.
The project's own archived files retain their existing SPDX notices. These
source snapshots are evidence copies; no claim of authorship over dependencies
is made.
