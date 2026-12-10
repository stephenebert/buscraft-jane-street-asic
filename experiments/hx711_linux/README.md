# HX711 channel selection through Linux

A user-space program read Linux IIO channels A, A, B, B, A over a live link to
the Buscraft top-level RTL. On both channel changes Linux clocked out the old
conversion to select the new gain, waited for ready, and returned the next
conversion. The 40 MHz baseline and the isolated prepared-output candidate both
handled this controller. The prepared instruction shortened the firmware from
85 to 76 words. At this controller speed the application saw the same values.
The [November 20 experiment](#linux-reads-on-the-repaired-8x4-netlist) repeated
these reads on the earlier 8×4 layout. To check the **final 8×4 layout**, use
the [November 23 Linux recordings](#verify-the-final-layout).

| Guest read | Public wire frames, raw hex and clock count | IIO raw code |
|---|---|---:|
| A | 123456 × 25 | 9581654 |
| A | 123456 × 25 | 9581654 |
| B | 123456 × 26, e1c387 × 26 | 6407047 |
| B | e1c387 × 26 | 6407047 |
| A | e1c387 × 25, 123456 × 25 | 9581654 |

Linux flips bit 23 to turn the signed wire encoding into an unsigned IIO raw
code. The test firmware supplied `0x123456` for A/128 and `0xe1c387` for B/32.
Swapping the two input words inverted all five readings. A negative control
assigned A's word to both firmware branches. Linux completed all five reads
successfully. The independent channel check rejected both B values.

## An application-visible scale mistake

The guest also printed millivolts relative to ADC midscale. Linux exposes a
shared `in_voltage_scale` attribute whose value follows the selected gain.
The guest compared two display calculations on the same raw read, one using
the scale cached at startup and one rereading the attribute after each read.

| Nominal input | Signed counts | Scale after read, mV/count | Display with startup scale, mV | Display with scale after read, mV |
|---|---:|---:|---:|---:|
| A/128 | 1193046 | 0.000001536 | 1.832518656 | 1.832518656 |
| B/32 | −1981561 | 0.000006145 | −3.043677696 | −12.176692345 |

Both displays subtract `0x800000` from the IIO code. The calculations use the
pinned driver's integer-rounded scale for the fixture's 3.3 V supply. The
channel-dependent display difference comes from caching the A scale. The guest
had exclusive device access between raw and scale reads. This experiment
exercises digital conversion and display against programmed input words.
Analog voltage and load calibration remain unmeasured.

## What ran

The upstream HX711 driver was built from Linux development commit
`50bdc4d44110acb5f45670227b16b9fbbaf08527` (driver SHA-256
`8fd15972462ff6104152d39f0d6b1581061e904fc3d72059f655f20ca0a083f6`).
The arm64 guest reported `5.13.0-rc1` at boot. It used ordinary BusyBox reads of `in_voltage0_raw`,
`in_voltage1_raw`, and `in_voltage_scale`. Its only kernel module provides
GPIOs and a fixed regulator. GPIO callbacks exchange single bytes over an
otherwise unused QEMU PL011. The synchronous transport lets the driver's
IRQ-disabled GPIO operations complete without sleeping. Each DOUT response
comes directly from the running Icarus simulation.

The controller clock is modeled with 2.5 µs high and 2.5 µs low. The bridge
advances 10 ms on repeated busy readiness polls. Between commands, RTL time
pauses. Six observable intervals from the last falling clock to the next
ready transition were 12.5004125 ms each in the nominal run. The physical HX711
datasheet gives 50 ms settling after a channel or gain change at 80 samples/s,
and 400 ms at 10 samples/s. This fixture supplies a new programmed word after one
nominal 80 samples/s interval, including on a switch. The test therefore
establishes wire and application attribution for those words. [Datasheet, Table 2](https://cdn.sparkfun.com/assets/b/f/5/a/e/hx711F_EN.pdf#page=3)

One public-loader upload serves the entire A/B sequence with exclusive DOUT drive on P1.
The independent checker reconstructs frame boundaries and data from public-pin
changes, pairs every data read with a clock pulse, and compares the waveform
with the GPIO transcript and guest output. Each case has 568 interface
operations (five application marks, 206 GPIO reads and 357 GPIO writes). Of
the writes, 356 are 178 high/low pulse pairs and one initializes SCK low.

Timing here covers this digital controller contract. Linux's timeout-driven
long-high reset, A/64, buffered IIO acquisition, and physical controller
latency are outside these cases. The related public-pin timing experiment
covers A/64 and additional pulse widths.

## Recheck and reproduce

The [source receipt](source-receipt.json) records the archive hash, the
reviewed experiment source hashes, and the kernel, module, RTL core and firmware
identities for each case. During the review, all four firmware images regenerated
byte for byte and all three baseline RTL files matched the recorded Git revision.

The compact [recordings](recordings.tar.gz) contain the complete pin transition
and GPIO logs, QEMU console, run settings, firmware words and audit results for
all four full-period cases. The CSV time unit is picoseconds. Recheck with
standard Python from this repository.

```sh
recordings=$(mktemp -d)
tar -xzf experiments/hx711_linux/recordings.tar.gz -C "$recordings"
for case in nominal swapped stale prepared; do
  python3 -B experiments/hx711_linux/audit.py "$recordings/$case" || exit 1
done
```

The `execution_pass` field includes the expected rejection in the stale control.
Its `channel_attribution_matches_independent_stimulus` field is false. The
other three cases require both fields to be true.

### Prepare the Linux runtime and source

For a fresh run, start at the repository root with Docker on Linux ARM64
or Docker Desktop on Apple silicon and allow at least six CPUs and 6 GiB of
memory for Docker. Build the reviewer image first. It provides Icarus and
the base for the second image, which adds QEMU and the kernel build tools.
These are the image tags used by the [Linux integration guide](../linux_integration/README.md#reproduction-in-a-fresh-checkout).

```sh
docker build --platform linux/arm64 \
  -t protocol-emulator-reviewer:2a3556117704-arm64 demo/reviewer
docker build --platform linux/arm64 \
  -t protocol-linux-integration:20261004 experiments/linux_integration
```

Download the pinned Linux archive once for both the RTL and routed runs.
If you already ran `experiments/linux_integration/prepare_sources.py`, its
`build/linux-integration-01/linux-50bdc4d.tar.gz` can be passed as the
first argument to either run.

```sh
mkdir -p build/hx711-linux-inputs
curl --fail --location \
  https://codeload.github.com/torvalds/linux/tar.gz/50bdc4d44110acb5f45670227b16b9fbbaf08527 \
  --output build/hx711-linux-inputs/linux-50bdc4d.tar.gz
```

### Boot the four RTL cases

The runner resolves the local runtime tag to its image ID and checks the Linux
archive against the SHA-256 in the [source receipt](source-receipt.json) before
extracting it. It builds the kernel in temporary Docker volumes and boots each
case offline. Choose a new output directory for each run.

```sh
sh experiments/hx711_linux/reproduce.sh \
  build/hx711-linux-inputs/linux-50bdc4d.tar.gz \
  protocol-linux-integration:20261004 build/hx711-linux-fresh
```

The recorded run used QEMU 7.2.22 and Icarus 14.0. The archive includes the
local runtime image ID, kernel config, kernel build hash and driver hash.

## Linux reads on the repaired 8x4 netlist

On November 20, the same Linux driver and application read A, A, B, B, A on
the 8×4 netlist with the hand-repaired sensor output. They returned 9,581,654
on A and 6,407,047 on B, including the first reading after each channel switch.
The seven wire frames, 178 SCK pulses
and all 568 GPIO operations matched the previous prepared RTL run byte for
byte in the nominal test. Each of six observed ready transitions came
12.5004125 ms after the prior frame's last falling edge.

The other two firmware images checked whether a successful Linux read really
belonged to the requested channel. Swapping A and B reversed all five codes.
Giving both channels A's word made both B reads return 9,581,654. Both system
calls succeeded, and the independent channel check caught both wrong readings.

A fourth boot repeated the nominal run from a clean clone with a newly built
kernel. The firmware, raw pin and GPIO logs, and decoded results matched
the first boot byte for byte. The clean rebuild produced the same November 20
netlist (`440b56f9…`). [Build and recording identities](routed-results.json)

### Rebuild the November 20 layout and boot Linux

From the repository root on `main`, install the [pinned layout tools](../qualification_8x4/README.md#build-from-source)
through the `setup_assets.sh` step. Then run the historical build below using
a fresh output directory. The three options select the layout used in the
[November 20 timing test](../prepared_bit/RESULTS.md#does-build-4-meet-the-100-ns-deadline).

```sh
assets="$PWD/build/layout-tools"
py="$assets/tt-env/bin/python"
attempt="$PWD/build/layout-hx711-nov20"
"$py" -B experiments/qualification_8x4/run_layout.py \
  --assets "$assets" --tt-python "$py" --output "$attempt" \
  --identified-edge --area-0 --sensor-output-eco
"$py" -B experiments/qualification_8x4/audit_layout.py \
  --run "$attempt" --output "$attempt/audit.json"
```

With the [Linux runtime and source](#prepare-the-linux-runtime-and-source)
ready, run all three profiles in the same shell as the layout build so
`$attempt` and `$assets` point to that build. The runner checks the audited
netlist and both cell-model hashes before booting Linux.

```sh
sh experiments/hx711_linux/reproduce.sh \
  build/hx711-linux-inputs/linux-50bdc4d.tar.gz \
  protocol-linux-integration:20261004 build/hx711-linux-nov20 \
  "$attempt" "$assets/official-pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog"
```

The three boots exercise separate nominal, swapped-channel and stale-channel
firmware images. Append `nominal-only` to repeat just the positive case.
The application uses the 76-word sensor firmware, full conversion intervals
and its usual 2.5 µs clock halves. Icarus runs four-state functional cells
without SDF. The separate faster-reader test covers routed propagation delays.

The host pauses the guest while the gate simulator executes a 400,000-clock
busy poll. This represents 10 ms on the sensor. Leaving the guest running
during that wait made Linux report a stalled CPU in the GPIO transport.
The first 84 GPIO exchanges and the first A reading matched the unpaused pilot.
The host resumes the guest after the simulator returns the actual DOUT bit.
The verifier checks every requested clock advance against pin-bridge time
and matches each pause to a repeated readiness poll. This fixture tests data
and channel selection without measuring real Linux scheduling latency.

### Recheck the routed experiment

For a quick check of the **November 20** recordings, skip the build and Linux
boots. The [results](routed-results.json) record the firmware, Linux, cell models and
netlist identities. The [raw recordings](routed-recordings.zip) contain the
guest console, pin transitions, GPIO exchanges, firmware words and pause
records for each boot. Restore the archive to any new directory and run the
checker from the repository. Only Python 3 is needed to decode it.

```sh
capture=$(mktemp -d)
python3 -m zipfile -e experiments/hx711_linux/routed-recordings.zip "$capture"
(cd "$capture" && shasum -a 256 -c SHA256SUMS)
python3 -B experiments/hx711_linux/verify_routed.py "$capture/primary"
python3 -B experiments/hx711_linux/verify_routed.py "$capture/clean" --nominal-only
```

In the first report, look under `cases.stale`. Reads 3 and 4 both requested B
but returned A’s `9581654` instead of B’s `6407047`. The verifier reports
`"channel_attribution_matches": false` for that case. Catching both wrong
readings is part of the overall `"status": "passed"`.

### Verify the final layout

The November 23 supplement contains two full-duration Linux runs on the
November 22 standard-flow netlist (`c317725c…`). Follow the release guide to
[download the supplement from the private review draft, verify its checksum and extract it](https://github.com/stephenebert/buscraft-submission/blob/buscraft-review-8x4-2026-11-22-standard/docs/current-release.md#verify-the-november-23-application-results).
From the extracted `buscraft-8x4-application-supplement` directory, run this
offline check with Python 3.11 or newer.

```sh
python3 -B verify.py
```

The nominal run has no alarms. In the stale run the checker flags frames 4,
5 and 6, catching both wrong B readings and one conversion Linux discarded.
A successful check ends with `All supplement checks passed`.

## Firmware source used for the recordings

The original [generator](retained/firmware.py) is preserved byte for byte. To
reconstruct the recorded source tree, use it at `experiments/hx711_timing/firmware.py`
in a disposable copy of the experiment and take the tracked assembler and RTL
from commit `01722a8e1a463ff4157c3dcb5552b41dd14d93f6`. The archived
`run.py` and `reproduce.sh` are available at
`59e40ef6dddf1df3b6ce555233d8f52c371b757e`, before the routed mode was added.
The current RTL reproduction uses the saved build-3 source. Check the source
digests against the [receipt](source-receipt.json).

The [current generator](../hx711_timing/firmware.py) emits the prepared-bit
instruction directly through the production assembler. Its
`channel_program(prepared=True)` returns the 76-word Linux fixture with
`edge-shift-v1` ISA metadata. Its HEX matches the captured firmware byte for
byte. Use the typed program with the verified uploader to check the chip's
capabilities before programming. With an engine already connected and selected:

```python
from experiments.hx711_timing.firmware import channel_program
from tools.diagnostic_upload import upload_verified_program
from tools.protocol_program import EDGE_INSTRUCTION_SET

image = channel_program(prepared=True)
receipt = upload_verified_program(engine, image, hardware_instruction_set=EDGE_INSTRUCTION_SET)
```

## Source credits

Andreas Klinger wrote the upstream HX711 driver (copyright 2016,
GPL-2.0-or-later). The project builds the unmodified driver from the linked
Linux archive. The local GPIO transport module carries GPL-2.0-only. The
firmware and its generator carry the project's Apache-2.0 license. The
published recordings contain project firmware words, configuration, logs
and observations. The reproduction steps build the kernel and module locally
and copy BusyBox from the runtime image into the local guest filesystem.

- [Upstream driver and notice](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/iio/adc/hx711.c)
- [GPL v2](../robust_trigger/LICENSE.GPL-2.0)
- [Project license](../../LICENSE)
