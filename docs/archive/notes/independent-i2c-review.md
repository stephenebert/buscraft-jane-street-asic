# A second decoder reads the same pins

The external I2C decoder agreed with our observers on **all 260 retained
traces**: 20 complete-Linux short-pulse cases and 240 recipe histories,
split equally between working firmware and the deliberately rejected one-word
candidate. Across those traces it matched **1,066 START-delimited frames**
and **31,297 decoded records**. This checks a shared assumption in the
existing evidence: that our bus observer interprets the recorded pins correctly.

## What we compared

We ran the unmodified sigrok I2C decoder through `sigrok-cli` and its C decoder
runtime. Its input was a VCD containing SDA and SCL extracted from the recorded
`uio_in` public port, using each trace's retained physical pin map. We checked
the existing SDA/SCL aliases against those bits. Model state, register names,
transfer requests and predicted results were not decoder inputs.

The [plan](../../../experiments/independent_i2c_decoder/plan.json) required agreement
on every START, repeated START and STOP; seven-bit address and read/write bit;
complete data byte; ACK/NACK; and sampled address/data bit. A frame here runs
from START to the next repeated START or STOP. The decoded-record count includes
those framing, byte, direction, bit and ACK/NACK annotations; it is not a count
of independent test cases.

The VCD retains picosecond transition timestamps. Sigrok's VCD importer uses a
1 ns grid; the converter rejects traces if two bus transitions would collide
on that grid. Both observers' sampling positions are compared after the same
floor conversion. The largest observed rounding was **501 ps**. We compare
annotation starts, which identify the relevant sampling edges, and exclude
sigrok's display-width estimates from timing claims. Unexpected warning annotations or unrecognized annotations fail the check.
Runtime stderr is retained; a successful process exit alone does not reject it.

Three pilot traces agreed before the full comparison. The complete run was
then repeated through the documented entry command with a fresh installation
of the pinned packages; all output hashes and results matched. The immutable
Debian base-image layer was cached. This was local arm64 execution, not a
second-machine trial.

## Checks that should fail

These controls alter only sigrok's input and compare it with the unchanged
project observation. Original evidence remains intact.

| Input change | Observed disagreement |
| --- | --- |
| Flip one transmitted data bit | The bit and decoded byte differ: 2 records. |
| Flip one ACK bit | ACK becomes NACK: 1 record. |
| End the trace partway through a byte | Only 12 of the expected 55 records remain; 43 differences. |

All three were detected. Seven small tests also cover physical-pin selection,
alias disagreement, sample collisions, timestamp retention, NACK/direction
parsing, unexpected warning annotations and missing observations. Three restoration
tests reject omitted, duplicated and zero-difference control records. No unexplained decoder
disagreement was found. The failed first package-version lookup and subsequent
correction are retained with the build logs.

## Repeat or inspect

From the repository root, with Python 3.9+ and a running local Docker engine:

```sh
python3 experiments/independent_i2c_decoder/reproduce.py \
  --no-cache --output build/independent-i2c-review
```

Use a new output directory. The first step downloads the pinned dependencies;
the comparison container has networking disabled and reads the source tree
without writing to it. The result is `build/independent-i2c-review/run/summary.json`.
This command re-decodes retained observations; it does not boot Linux or rerun RTL.

The [result record](../../../results/independent_i2c_review.json),
evidence archive (`results/independent_i2c_evidence.tar.gz`, not included) and
[restoration receipt](../../../results/independent_i2c_verification.json) retain the
VCD inputs, all external annotations, comparisons, controls, package versions,
runtime/decoder hashes and build logs. To check those saved outputs without
Docker or rerunning the external decoder:

```sh
python3 tools/independent_i2c_evidence.py verify
```

That check verifies all 1,339 archived files, regenerates the VCD from the
original raw evidence, and repeats the comparisons against saved sigrok output.

## Provenance and limits

The runtime uses Debian's signed **2025-02-03** bookworm snapshot:
`sigrok-cli 0.7.2-1+b1`, `libsigrokdecode 0.5.3-4`, and `libsigrok 0.5.2-4`.
The container base is pinned by digest. The I2C decoder is credited to its
[sigrok authors](https://github.com/sigrokproject/libsigrokdecode/tree/libsigrokdecode-0.5.3/decoders/i2c)
and is GPL-2.0-or-later. Debian package copyright notices and hashes of the
installed decoder/runtime are retained. No external decoder source or binary
is copied into the repository; the runtime installs it from the pinned package
archive. Our converter and comparison scripts remain Apache-2.0.

Agreement increases confidence in **digital bus interpretation**. The converter
and comparison adapter are still our code. This does not independently validate
the peripheral model's interrupt or latch semantics, the UART observer, analog
behavior, SDF delays or manufactured silicon. It is a verification improvement,
not evidence of a novel verification method or a claim that the hardware is
ready without further silicon bring-up.
