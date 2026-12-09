# A separately tested userspace scale repair

The pinned Linux 5.13-rc1 example now selects the MAX31855 ambient channel's
62.5 m°C scale deterministically. The repaired executable displays all 24 rows
from eight Linux/RTL boots according to the **original, unchanged predictions**.
The kernel, driver, fixture, guest, sensor firmware and frozen RTL are unchanged.
The original seven display discrepancies remain in the separate before evidence.

This is a local application repair of the pinned helper, not an upstream Linux
release or a claim about current kernels. It does **not** add a fault indicator:
the nine fault-marked buffered rows still print numbers. Applications that need
sensor fault handling must interpret the preserved fault bits or use an interface
that reports faults. The driver continues to reject all six direct fault reads.

| Observation | Retained original utility | Repaired helper |
| --- | --- | --- |
| Ambient scale when both attributes exist | First directory match: 250 or 62.5 | Channel-specific 62.5 |
| Room/open display, m°C | `25250 80000` | `25250 20000` |
| Cold display, m°C | `-250000 -32250` | `-250000 -8062.5` |
| Raw scans | 24 recorded four-byte scans | All 24 identical to before |
| Fault-marked raw scans | 9 retain fault bits | Same 9 retain fault bits |
| Generic display fault indicator | Absent | Absent |
| Full display prediction | Seven profile discrepancies | Eight profiles agree |

The [patch](../experiments/max31855_repair/iio-utils-specific-first.patch) changes
only `iioutils_get_param_float` and adds its math include to the pinned
`tools/iio/iio_utils.c`. It opens the exact channel attribute first, trying the
generic name only when opening the specific path returns `ENOENT`. Other open
or read failures propagate. Parsing accepts one finite float followed only by
whitespace, with at most 127 input bytes. Empty/nonnumeric values, embedded NUL,
trailing values, nonfinite numbers, range errors and oversized inputs fail;
the caller's output remains unchanged on failure. Every opened file is closed.
The helper also serves offset lookup, so the same precedence and parsing rules
apply there. This is a deliberately bounded local repair contract.

The [builder](../experiments/max31855_repair/build.py) verifies exact upstream
hashes, applies a checked unified diff without fuzz or offsets, verifies the
patched output hash, and compiles the unchanged generic-buffer main program
with the repaired helper. The two source versions and their binary bindings
have separate names. The original kernel receipt never describes the patched
userspace executable as unchanged upstream.

The Linux-derived patch and reconstructed helper are GPL-2.0-only. The original
helper's Jonathan Cameron copyright and SPDX notice remain in the reconstructed
source. Other upstream files retain their own notices; the observation package
includes the retained license texts.

The 48 compiled-helper controls use actual `/tmp` and `/dev/shm` directories.
They observe both matching directory orders and require 62.5 in both. Controls
also cover specific-only, generic-only, absence, unrelated channels, malformed
specific and generic data, empty data, trailing junk/second value, embedded NUL,
127/128-byte boundaries, NaN/infinity, overflow/underflow, unreadable files,
directories, zero and negative values. The unreadable-file control runs as an
unprivileged UID when the harness starts as root. A malformed or unreadable
specific attribute must never silently select an otherwise valid generic scale.
Expected error numbers use the executed Linux ABI, even when replay runs on
macOS. The initial combined host audit incorrectly used macOS errno values for
ENODATA/EOVERFLOW and failed eight lookup checks; its receipt remains among the
attempt files and its source/run snapshot remains in `development/`. The final run snapshots the corrected
observer and controls and repeats all eight boots. Earlier development retains
the unavailable external-patch command and a stale expected-hash build failure;
neither produced the final utility. These are observer/build corrections, not
changes to the original numerical predictions.

The [independent repair auditor](../experiments/max31855_repair/audit.py) retains
the original observer by its hash, checks that the before run still has exactly
the seven expected discrepancies, and uses the original literal predictions for
the after run. It checks source/patch/binary bindings, all 64 SPI replies against
2,048 public SO samples, 208 decoded UART frames, direct results, raw scans and
display values. The repaired run must use the exact same kernel, fixture and
guest binary hashes as before. Its unit controls reject old-scale output, raw
data changes, omitted readiness barriers, missing controls, substituted
binaries, altered patch context and unsafe archive members.
The full local audit also parses each actual initramfs and checks its utility,
guest and fixture member bytes against the executable manifest; a unit control
rejects an old utility substituted inside an otherwise valid archive. This
additional provenance check was added after review, then included in the final
source freeze and repeated eight-boot run. Earlier observations remain separate.

The existing same-value buffer-enable write barrier remains in the unchanged
guest. That fixture readiness repair was already present in the retained before
run; this scale repair does not claim to add it or solve the separate MCP23017
missed-pulse application limitation.

## Reproduce with the retained local dependencies

Run from the repository root and select fresh output paths. The recorded run
reuses immutable Docker image
`sha256:6094a683e318608407abf0742b55c585ce504b9823d9e5c987693d752e04b1b9`
and the previously qualified kernel under
`build/final-revalidation-20261027-01/linux-source/build/max-kernel-reused`.
The before data is under that same source tree's `build/fresh-max-linux`.
These are cached dependencies, not a fresh installation. Docker networking is
disabled; no Actions, SSH, hosted compute or external publication is involved.
For a new machine, first use the [dependency setup](max31855-clean-reproduction.md)
to build the original Linux experiment, then substitute its kernel, before-run
and runtime paths below. The original run's seven scale discrepancies are the
required before result, not permission to change its expectations.

```sh
docker run --rm --network none --cpus 2 --memory 2g -v "$PWD:/work" -w /work \
  sha256:6094a683e318608407abf0742b55c585ce504b9823d9e5c987693d752e04b1b9 \
  python -B experiments/max31855_repair/build.py \
  --kernel build/final-revalidation-20261027-01/linux-source/build/max-kernel-reused \
  --output build/max31855-repair-new/utility
docker run --rm --network none --cpus 2 --memory 2g -v "$PWD:/work" -w /work \
  sha256:6094a683e318608407abf0742b55c585ce504b9823d9e5c987693d752e04b1b9 \
  python -B experiments/max31855_repair/lookup_controls.py \
  --binary build/max31855-repair-new/utility/scale_lookup_probe \
  --output build/max31855-repair-new/lookup-controls.json
docker run --rm --network none --cpus 2 --memory 2g -v "$PWD:/work" -w /work \
  sha256:6094a683e318608407abf0742b55c585ce504b9823d9e5c987693d752e04b1b9 \
  python -B experiments/max31855_repair/run.py \
  --before build/final-revalidation-20261027-01/linux-source/build/fresh-max-linux \
  --utility build/max31855-repair-new/utility --output build/max31855-repair-new/after
python3 -I -B experiments/max31855_repair/audit.py \
  --before build/final-revalidation-20261027-01/linux-source/build/fresh-max-linux \
  --after build/max31855-repair-new/after --utility build/max31855-repair-new/utility \
  --lookup build/max31855-repair-new/lookup-controls.json --output build/max31855-repair-new/audit.json
python3 -B -m pytest -q test/test_max31855_repair.py test/test_max31855_repair_archive.py
```

The original `max31855_repair_evidence.tar.gz` archive is separate
from this checkout. The [result index](../results/max31855_repair.json) and
[restoration receipt](../results/max31855_repair_verification.json) are additive.
The archive retains before and after source snapshots, observations, compiled
helper controls, build receipts and initial development attempts. Its safe
extractor accepts only bounded regular files inside the declared archive prefix;
it rejects traversal, links, duplicates and special files. Executable/initramfs
bytes remain local. Archive replay checks saved observations and source/hash
consistency; the full local audit additionally checked those binary bytes.

From an extracted archive root:

```sh
python3 -I -B after/source/experiments/max31855_repair/audit.py \
  --before before --after after --utility utility --lookup lookup-controls.json \
  --observations-only --output ../replayed-repair-audit.json
```

Expect exit zero for this separate repair. Replaying the original observer on
`before/` still exits one with acquisition integrity true and seven numerical
discrepancies. The original [Linux study](max31855-linux.md), its failed attempts,
predictions, archives and dated releases retain their original bytes.

This experiment advances RTL only during explicit bus operations. It uses
constant preloaded frames; it is not an analog sensor model, wall-clock latency
measurement, SDF timing run, board test or silicon result. The frozen hardware
baseline remains `39baefd6d366a2acd9d109141b951e8599530738`.
