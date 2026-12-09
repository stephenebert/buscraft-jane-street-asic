# Explicit MAX31855 fault labels

A separate opt-in `iio_max31855_fault_buffer` example now examines all four
buffered bytes before extracting temperatures. It keeps raw hex visible, labels
thermocouple faults, and suppresses both numeric temperatures on faulty or
malformed frames. The original generic utility and the separately
[scale-repaired generic utility](max31855-repair.md) retain their behavior and
bytes.

The unchanged driver's buffered interface preserves status bits even though its
normal IIO temperature conversion omits them. The specialized example requires
`maxim_thermocouple`, exactly two enabled channels in scan order, big-endian
signed 14/16-bit thermocouple storage shifted by 2, signed 12/16-bit ambient
storage shifted by 4, zero offsets, and scales 250 and 62.5 m°C. It rejects
other device/layout combinations before trigger or buffer writes. Timestamp
and automatic channel enabling are deliberately unsupported. It is a narrow
example for this validated layout, not a generic IIO change.

The [Analog Devices MAX31855 datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/MAX31855.pdf),
Rev 5, Tables 2–3 on page 10, defines D0 as open circuit, D1 as ground short,
D2 as supply short, and D16 as their combined fault indication. D17 and D3 must
be zero. This example displays every asserted fault label. A summary/detail
mismatch or reserved bit produces `INVALID_FRAME`, with an explicit issue.
The decoder reconstructs the big-endian 32-bit word first, then sign-extends
14-bit and 12-bit temperature fields; it retains the corrected scales.

Examples from the actual buffered application:

```text
MX_DISPLAY raw=01941400 status=OK faults=NONE issue=NONE thermocouple_mC=25250.0000 ambient_mC=20000.0000
MX_DISPLAY raw=01951401 status=FAULT faults=OPEN_CIRCUIT issue=NONE thermocouple_mC=INVALID ambient_mC=UNQUALIFIED
MX_DISPLAY raw=01951402 status=FAULT faults=SHORT_TO_GND issue=NONE thermocouple_mC=INVALID ambient_mC=UNQUALIFIED
MX_DISPLAY raw=01951404 status=FAULT faults=SHORT_TO_VCC issue=NONE thermocouple_mC=INVALID ambient_mC=UNQUALIFIED
```

Suppressing ambient numbers is a conservative application policy: this experiment
makes no claim that the internal cold junction is physically invalid whenever
the thermocouple has a fault. Valid rows label ambient separately. Fault and
malformed rows always retain their full raw bytes, so the display never silently
converts failure into a plausible thermocouple measurement.

The [literal acceptance plan](../experiments/max31855_fault_display/plan.json)
was hashed before execution. Eight real Linux/RTL boots use the original fixed
profiles: 64 reads, 24 raw scans, 15 valid display rows and nine labelled fault
rows. Direct results, raw scans and all reply bytes must match the scale-only
before run. The kernel, driver, fixture, guest, sensor firmware and frozen RTL
remain unchanged. The isolated guest retains its historical `/iio_generic_buffer`
exec path; the new build receipt explicitly binds that guest alias to the
separately named specialized executable. Neither existing utility is replaced.

Separate compiled controls exercise all 16 summary/detail combinations,
combined fault labels, reserved bits, signed minimum/maximum representations,
negative/zero/positive values, invalid scan lengths, and 16 metadata mismatches.
The initial plan contains 55 synthetic application controls. A separate
[read-result control plan](../experiments/max31855_fault_display/read_controls_plan.json)
adds ten cases for the same acquisition gate called by the specialized main:
zero/partial reads, complete scans, EIO, EPIPE, EAGAIN and EINTR. Fatal errors
exit through cleanup; retry outcomes do not consume a requested capture
iteration. These 65 controls are not additional sensor or Linux runs, and the
read-result controls are not end-to-end syscall/cleanup injection. Representable
bit extremes are not claims about qualified physical
thermocouple ranges. The original open-fault test's plausible temperature bits
are artificial data; they are never presented as a valid temperature here.

The first passing eight-boot run and its 55-control results remain separately
retained. Review then added the ten shared read-result controls and narrowed
the specialized help text before a second source freeze and repeated full run.
The original display acceptance plan and all its literal rows remain unchanged.

The independent observer checks every labelled row against the frozen literal
plan, public-pin SPI/UART provenance, unchanged acquisition observations, source
and binary hashes, and the actual utility/guest/module bytes inside every booted
initramfs. Original generic numeric parsing is explicitly inapplicable to the
new labelled rows; its acquisition checks remain, and a separate parser validates
the entire new output. Unit controls reject swapped labels, missing raw bytes,
valid-looking fault temperatures, altered acquisition, missing control cases,
and substituted binaries. The observer and its rejection tests run normally
and with Python optimization enabled; acceptance never relies on `assert`.

## Local reproduction

The retained immutable runtime is
`sha256:6094a683e318608407abf0742b55c585ce504b9823d9e5c987693d752e04b1b9`.
The input helper/build lane is `build/application-repairs-20261028-01/max31855`.
Use new output paths; no original files or observations need modification.
All Docker executions use `--network none --cpus 2 --memory 2g`.

```sh
docker run --rm --network none --cpus 2 --memory 2g -v "$PWD:/work" -w /work \
  sha256:6094a683e318608407abf0742b55c585ce504b9823d9e5c987693d752e04b1b9 \
  python -B experiments/max31855_fault_display/build.py \
  --scale-utility build/application-repairs-20261028-01/max31855/utility \
  --output build/max31855-fault-display-new/utility
docker run --rm --network none --cpus 2 --memory 2g -v "$PWD:/work" -w /work \
  sha256:6094a683e318608407abf0742b55c585ce504b9823d9e5c987693d752e04b1b9 \
  python -B experiments/max31855_fault_display/controls.py \
  --binary build/max31855-fault-display-new/utility/control_probe \
  --output build/max31855-fault-display-new/controls.json
docker run --rm --network none --cpus 2 --memory 2g -v "$PWD:/work" -w /work \
  sha256:6094a683e318608407abf0742b55c585ce504b9823d9e5c987693d752e04b1b9 \
  python -B experiments/max31855_fault_display/run.py \
  --before build/application-repairs-20261028-01/max31855/after \
  --utility build/max31855-fault-display-new/utility --output build/max31855-fault-display-new/after
python3 -I -B experiments/max31855_fault_display/audit.py \
  --before build/application-repairs-20261028-01/max31855/after \
  --after build/max31855-fault-display-new/after --utility build/max31855-fault-display-new/utility \
  --controls build/max31855-fault-display-new/controls.json --output build/max31855-fault-display-new/audit.json
```

The original `max31855_fault_display_evidence.tar.gz` archive is separate
from this checkout. The [result index](../results/max31855_fault_display.json) and
[restoration receipt](../results/max31855_fault_display_verification.json) are
additive. The archive keeps before/after observations, sources, plan, build
receipts, compiled-control output and any failed attempts. Its bounded safe
extractor rejects links, traversal, duplicates and special files. Executable and
initramfs bytes remain local; archive replay checks saved observations and
recorded identity consistency, not a new Linux run or excluded binary contents.
From the extracted archive root:

```sh
python3 -I -B after/source/experiments/max31855_fault_display/audit.py \
  --before before --after after --utility utility --controls controls.json \
  --observations-only --output ../fault-display-replay.json
```

The generated main retains Linux's GPL-2.0-only notice and Jonathan Cameron's
copyright. The helper retains its original notices; the package includes license
texts. No executable binaries are redistributed. This is a local, pinned
Linux 5.13-rc1 example using cached dependencies, not a current upstream Linux
fix or a fresh dependency installation. It uses constant artificial frames and
frozen RTL `39baefd6d366a2acd9d109141b951e8599530738`; modeled time pauses between
requests. There is no analog sensor model, SDF, board or silicon measurement.
