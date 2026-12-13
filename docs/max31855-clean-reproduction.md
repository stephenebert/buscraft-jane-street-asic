# MAX31855: fresh checkout and dependency rebuild

On October 17, a fresh HTTPS checkout at
`18ffb04a0db81b3fdc5b0b19f13d736fbbdd0134` reproduced the complete
[Linux sensor experiment](max31855-linux.md). Both documented runtime recipes
were rebuilt with `--no-cache`; a new volume held the newly compiled kernel.
The guest, virtual SPI controller, official IIO utility and RTL simulation were
built again. The checkout stayed clean and the frozen hardware stayed unchanged.

**Acquisition integrity passed; the original numerical prediction still
failed.** The auditor verified the new executable and initramfs bytes and found
exactly the same seven `generic_values` discrepancies, with no additional errors.
Its exit status remains 1: `execution_integrity=true`, `prediction_matched=false`
and `passed=false`.

| Fresh observation | Comparison with the original run |
| --- | --- |
| Eight Linux boots and 64 SPI reads | Same complete transfer records. |
| 2,048 sampled SO bits | All eight sample files and public pin traces are byte-identical. |
| 16 direct results, 24 raw scans and 24 display rows | Same values, fault rejections, retained fault bits and display omissions. |
| Seven ambient-scale discrepancies | Same expected and observed values; none removed. |
| 208 UART byte frames | Same independently decoded results during modeled SPI execution. |
| Separate ten-case scale diagnostic | Again observes both actual directory orders and both selected scales. |

All **39 reproduction comparisons** pass. These compare the two executions;
they do not turn the original failed predictions into passing ones. The guest,
fixture module, utility and kernel configuration hashes match the earlier run.
The kernel Image hash differs, and its recorded build timestamp and container
hostname differ; no claim of a byte-identical kernel build is made.

The two runtime builds took about 165 and 49 seconds, the kernel build 26 seconds,
and the eight-profile execution 9 seconds on this laptop. These are observations,
not runtime promises.

## Recorded execution

The [experiment README](../experiments/max31855_linux/README.md) describes the
ARM64 requirements. The following are the commands used in the fresh checkout,
with receipt paths expressed relative to that checkout. Use unused image tags,
volume names and output directories for another run; the scripts preserve
existing results rather than overwriting them. Set `ENGINEERING_REPO` to the local
path of the original engineering repository containing the [recorded revision](../results/max31855_clean_reproduction.json).

```sh
git clone --no-checkout "${ENGINEERING_REPO:?Set ENGINEERING_REPO to the original checkout}" checkout
cd checkout
git checkout --detach 18ffb04a0db81b3fdc5b0b19f13d736fbbdd0134

docker build --no-cache --platform linux/arm64 --progress plain \
  -t buscraft-max31855-reviewer-clean:20261017-01 demo/reviewer
docker build --no-cache --platform linux/arm64 --progress plain \
  --build-arg REVIEWER_IMAGE=buscraft-max31855-reviewer-clean:20261017-01 \
  -t buscraft-max31855-linux-clean:20261017-01 experiments/release_integration

MAX31855_IMAGE=$(docker image inspect --format '{{.Id}}' buscraft-max31855-linux-clean:20261017-01)
docker image inspect "$MAX31855_IMAGE" > ../linux-image-inspect.json
mkdir -p build/kernel-new
curl --fail --location \
  https://codeload.github.com/torvalds/linux/tar.gz/50bdc4d44110acb5f45670227b16b9fbbaf08527 \
  -o build/kernel-new/linux-source.tar.gz
docker volume create buscraft-max31855-kernel-clean-20261017-01
docker run --rm --network none --cpus 6 --memory 6g \
  -v "$PWD:/work" -v buscraft-max31855-kernel-clean-20261017-01:/kernel-work \
  "$MAX31855_IMAGE" python /work/experiments/max31855_linux/build_kernel.py \
  --output /work/build/kernel-new --work /kernel-work
docker run --rm --network none --cpus 4 --memory 4g \
  -v "$PWD:/work" -v buscraft-max31855-kernel-clean-20261017-01:/kernel-work \
  "$MAX31855_IMAGE" python /work/experiments/max31855_linux/run.py \
  --kernel /work/build/kernel-new --output /work/build/full-new
python3 -I -B experiments/max31855_linux/audit.py \
  --input build/full-new --output ../full-new-audit.json
```

The last command returns **1** for the retained seven prediction discrepancies.
Inspect the JSON verdicts and errors; another failure is not covered by that
expectation. The kernel builder verifies the pinned Linux archive before
extraction. Runtime identities, installed versions, commands, timestamps and exit
statuses are retained in the packet below.

The separate post-observation diagnostic used the freshly downloaded, unchanged
upstream helper:

```sh
mkdir build/scale-source
cp build/kernel-new/upstream/tools/iio/iio_utils.c \
   build/kernel-new/upstream/tools/iio/iio_utils.h build/scale-source/
cp experiments/max31855_linux/scale_lookup_probe.c build/scale-source/
docker run --rm --network none --cpus 2 --memory 1g \
  -v "$PWD:/work" -v buscraft-max31855-kernel-clean-20261017-01:/kernel-work \
  "$MAX31855_IMAGE" python /work/experiments/max31855_linux/scale_lookup_check.py \
  --source-dir /work/build/scale-source --output /work/build/scale-new
```

One orchestration mistake is retained: supplying a local image ID as the
Dockerfile's `FROM` argument made BuildKit try to fetch a registry image named
`sha256`. Using the documented unique tag succeeded, with its immutable image
ID checked before and after. No dependency recipe, experiment source or RTL
was changed to obtain the result.

## Inspect the saved evidence

The original `max31855_clean_reproduction_evidence.tar.gz` archive is separate
from this checkout. The [result index](../results/max31855_clean_reproduction.json) and
[restoration receipt](../results/max31855_clean_reproduction_verification.json)
bind this execution separately from the original. The archive contains 256
manifested files, including observations, source snapshots, build logs and the
39-check comparison. Its SHA256 is
`255f590fb00771277efec1ca97b033551a663305c55b4c89337b4ae5c7c7fb1a`.

From the current repository root, recheck the retained observations without
Docker:

```sh
mkdir -p build/max31855-clean-restored
tar -xzf results/max31855_clean_reproduction_evidence.tar.gz -C build/max31855-clean-restored
python3 -I -B build/max31855-clean-restored/max31855-clean-reproduction/full/source/experiments/max31855_linux/audit.py \
  --input build/max31855-clean-restored/max31855-clean-reproduction/full \
  --observations-only --output build/max31855-clean-restored-audit.json
```

Expect exit 1 with acquisition integrity true and the same seven prediction
discrepancies. Restoration was checked against the full local audit. It does not
rerun Linux or verify executable bytes omitted from the archive; those bytes
were checked during the original fresh execution.

This was the same laptop and Docker engine, not a second-machine test. Runtime
dependency layers were rebuilt, but pinned Docker base-image blobs could be
reused. Linux remains the historical 5.13-rc1 revision. Each boot uses a fixed
sensor frame on a 156.25 kHz exclusive mode-0 bus; modeled time pauses during
QEMU/IPC waits. There are no SDF delays, physical board or silicon measurements.
