# MAX31855 acquisition through Linux

This experiment connects Buscraft's 53-word sensor firmware to the real Linux
SPI/IIO stack, then compares direct sysfs reads, raw IIO scans and the unchanged
`iio_generic_buffer` example application. It tests fault preservation, not an
analog sensor or a physical Linux SPI controller. The frozen hardware is unchanged.

The [plan](plan.md) declares eight literal profiles and 64 SPI reads. The driver,
kernel and example application come from Linux revision
`50bdc4d44110acb5f45670227b16b9fbbaf08527` (5.13-rc1).
Keep unexpected results; the raw buffer and the converted display are separate
observations. Application exit status 1 is a documented quirk of this pinned
example's successful polling path, not sufficient evidence of success by itself.

## Recorded result

The complete eight-profile run verifies **64 SPI reads**, 16 direct results
(six fault rejections), 24 exact raw scans and 24 display rows. All nine raw
fault scans retain their flags; all nine corresponding display rows print
temperature numbers without a fault indicator. The public-pin audit decodes
208 UART byte frames while modeled SPI time advances.

The original full prediction remains **false**. Seven profiles have an ambient
display value four times the predicted number, so the audit records
`execution_integrity=true`, `prediction_matched=false`, `passed=false` and seven
`generic_values` discrepancies. A separate ten-case diagnostic of the unchanged
upstream helper demonstrates actual directory-order-dependent selection between
the generic scale 250 and ambient scale 62.5. It is explicitly post-observation;
the original plan and expected numbers remain unchanged.

The final guest also uses a same-value enable-write barrier after observing
`buffer0/enable=1`. In this pinned kernel the read can precede trigger attachment;
the serialized write waits for the application's original enable operation to
finish. Earlier smoke/full attempts that failed to acquire the expected scans
remain in the packet. Neither the driver nor the official utility was patched.
The [detailed review](../../docs/max31855-linux.md) explains the result and repair.

This checkout includes the [result index](../../results/max31855_linux.json)
and [restoration receipt](../../results/max31855_linux_verification.json). The later [clean reproduction](../../docs/max31855-clean-reproduction.md)
has its own observations and dependency-build receipts. Both are included in
the October 17 review package; older releases and PDFs retain their original bytes.

To inspect the observations without running Linux or RTL, first place the
October 17 archive at `results/max31855_linux_evidence.tar.gz`. The submission
checkout omits this historical archive.

```sh
mkdir -p build/max31855-linux-restored
tar -xzf results/max31855_linux_evidence.tar.gz -C build/max31855-linux-restored
python3 -I -B build/max31855-linux-restored/max31855-linux-evidence/full/source/experiments/max31855_linux/audit.py \
  --input build/max31855-linux-restored/max31855-linux-evidence/full \
  --observations-only --output build/max31855-linux-restored-audit.json
```

**Expect exit 1** and inspect both verdicts: acquisition integrity is true;
prediction agreement is false with the seven retained discrepancies. The
archive omits executable/initramfs/kernel binaries. Its captured original local
receipt records their verification; observation restoration does not recheck
those excluded bytes or repeat execution.

## Run locally

Requirements: Docker Desktop or a local Docker engine on ARM64, about 3 GB of
temporary disk space, and a Linux runtime with GCC, make, flex, bison, bc,
libssl-dev, libelf-dev, QEMU ARM, static BusyBox, cpio, Python 3 and Icarus.
The existing recipes build such a runtime:

```sh
docker build --platform linux/arm64 -t buscraft-reviewer-local demo/reviewer
docker build --platform linux/arm64 \
  --build-arg REVIEWER_IMAGE=buscraft-reviewer-local \
  -t buscraft-linux-local experiments/release_integration
```

The recorded execution reused an installed runtime. These dependency recipes
were not rebuilt for this experiment; a fresh dependency installation is a
separate reproducibility check. Record `docker image inspect` and use its
immutable image ID in place of `buscraft-linux-local` when retaining evidence.

Use new output directories and a new volume; do not reuse earlier engineering
volumes. Run from the repository root:

```sh
mkdir -p build/max31855-linux-kernel-new
curl --fail --location \
  https://codeload.github.com/torvalds/linux/tar.gz/50bdc4d44110acb5f45670227b16b9fbbaf08527 \
  -o build/max31855-linux-kernel-new/linux-source.tar.gz
docker volume create buscraft-max31855-kernel-new
docker run --rm --network none --cpus 6 --memory 6g \
  -v "$PWD:/work" -v buscraft-max31855-kernel-new:/kernel-work \
  buscraft-linux-local python /work/experiments/max31855_linux/build_kernel.py \
  --output /work/build/max31855-linux-kernel-new --work /kernel-work
docker run --rm --network none --cpus 4 --memory 4g \
  -v "$PWD:/work" -v buscraft-max31855-kernel-new:/kernel-work \
  buscraft-linux-local python /work/experiments/max31855_linux/run.py \
  --kernel /work/build/max31855-linux-kernel-new \
  --output /work/build/max31855-linux-new
python3 experiments/max31855_linux/audit.py \
  --input build/max31855-linux-new --output build/max31855-linux-new-audit.json
```

For the recorded setup, the final audit returns **1** because the original
ambient predictions disagree. Treat any other error as a separate finding;
do not suppress the expected failures or substitute new values into the plan.

The kernel builder checks the complete source archive hash before extraction.
It enables SPI, IIO, the thermocouple driver and the sysfs trigger in a separate
kernel. The fixture module implements only a four-byte read-only SPI controller;
every returned byte is sampled from the simulated chip's SO pin. It supplies
no canned peripheral values. The example application's sources remain unchanged.
Add `--profile room` to the runner only for a development subset.

## What to inspect

- `source-manifest.json`, `kernel-build.json`, `binary-manifest.json`: source and
  executable identities; the runner also checks that experiment sources did not
  change during execution.
- Each profile's `console.log`: actual driver binding, channel metadata, direct
  errno/value, raw scan bytes, untouched example output and transfer accounting.
- `transfers.json`, `wire/samples.csv`, `wire/trace.csv`: bridge responses,
  sampled SO bits and public-port observations.
- `wire/bridge-proof.json`: independent SPI and UART decoding. This phase checks
  UART frames while SPI executes; the earlier firmware experiment provides the
  paired isolated-UART comparison.
- The independent audit: acquisition integrity and the original prediction's
  numerical agreement must be reported separately if they differ.

Core time advances only during explicitly simulated operations. Waiting for
QEMU or IPC freezes modeled time. The SPI contract remains 156.25 kHz mode 0
with 3.2 us setup/hold/gap intervals on an exclusive bus. Each boot uses one
preloaded frame; there is no conversion timer or dynamically changing sensor.
There are no SDF delays, electrical measurements, board tests or silicon results.

The fixture and guest use GPL-2.0-only; Linux source notices retain their own
licenses. Do not strip attribution. Kernel binaries remain local build outputs;
their source archive, exact revision and build commands are retained alongside
them. The experiment does not modify releases, publish repositories, or use
GitHub Actions.
