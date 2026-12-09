# MAX31855 stream transitions and application cleanup

The earlier sensor experiment restarted Linux for each constant frame. That
proved the individual values and labels, but could miss stale output after a
fault, a lost sample after a retry, or a buffer left enabled on an error. These
new tests exercise those paths in the actual buffered application.

Seven Linux boots matched the predeclared outcomes. The observer checked 58 SPI
transfers from the frozen RTL pins, 1,856 sampled bits, and 265 UART characters
across the runs. No new defect was found in the specialized sensor display.
The new coverage is the result: these cases now fail if the repaired behavior
regresses.

| Case | What the application did | Result |
| --- | --- | --- |
| Persistent stream | Read healthy, open-circuit, recovered negative, combined faults, reserved-bit error, hot and zero frames in one process | Seven exact rows, in order; recovery restored numeric output |
| Generic control | Read the same seven frames with the scale-repaired generic utility | Same public-pin trace; fault-aware output requirement failed as expected |
| EAGAIN | Retry one injected application read result | All three requested rows retained; buffer disabled at exit |
| EINTR | Retry one injected application read result | All three requested rows retained; buffer disabled at exit |
| Zero-length read | Exit with `ENODATA` | No temperature row; diagnostic retained; buffer disabled |
| Partial read | Consume four bytes but report three to the application | No temperature row; `EBADMSG` and `raw=019414`; buffer disabled |
| EIO | Exit after an injected read error | No temperature row; diagnostic retained; buffer disabled |

For example, the same process displayed an open-circuit label, then recovered
on the next frame:

```text
MX_DISPLAY raw=01951401 status=FAULT faults=OPEN_CIRCUIT issue=NONE thermocouple_mC=INVALID ambient_mC=UNQUALIFIED
MX_DISPLAY raw=ff5c1400 status=OK faults=NONE issue=NONE thermocouple_mC=-10250.0000 ambient_mC=20000.0000
```

Each boot first performs two direct reads and three raw buffered reads at the
room-temperature frame. The following acquisitions feed one persistent child
process. The mixed stream includes combined fault and reserved-bit cases that
previously had only compiled decoder coverage. The retry and fatal controls
call the actual utility's `read` site and observe its real kernel-buffer cleanup,
closing the earlier helper-only testing gap.

The negative control matters. Its seven numbers look plausible even for the
open, combined-fault and reserved-bit frames. It receives byte-for-byte identical
public-pin observations to the specialized application. Correct acquisition
alone does not meet the fault-display requirement.

## Recheck retained observations

The [result](../results/application_sensor_paths_20261027.json) and
[restoration receipt](../results/application_sensor_paths_verification.json)
document the original run. The plan, source hashes, public trace, decoded
samples, Linux console, build receipts and observer were archived separately.
The commands below require `results/application_sensor_paths_evidence.tar.gz`,
which is absent from this checkout.

```sh
python3 - <<'PY'
from experiments.application_sensor_paths.package import safe_extract
print(safe_extract('results/application_sensor_paths_evidence.tar.gz',
                   'build/sensor-paths-restored'))
PY
python3 -I -B build/sensor-paths-restored/application-sensor-paths-evidence/source/experiments/application_sensor_paths/audit.py \
  --input build/sensor-paths-restored/application-sensor-paths-evidence \
  --observations-only --output build/sensor-paths-restored/replay.json
python3 -m unittest discover -s test -p 'test_application_sensor_paths.py'
```

The local audit checked actual booted guest, fixture and utility bytes inside
each initramfs. Archive replay checks retained observations and recorded binary
identities; executables and initramfs are excluded. Ten observer-control tests
also run with `python3 -O`. They reject lost recovery rows, stale fault state,
wrong scale, reordered replies, missing retry markers, incorrect error exits,
plausible temperatures after failed reads, and an enabled buffer at exit.

## Run the Linux cases again

Use the pinned kernel/utility inputs prepared by the
[existing sensor build instructions](max31855-fault-display.md#local-reproduction).
This run reused those dependencies and compiled new guests and the test wrapper.
The following are the actual local input paths. An immutable local image ID is
not a registry download command; rebuilding that environment follows the linked
preparation instructions. Choose an unused output directory:

```sh
docker run --rm --pull never --network none --cpus 2 --memory 2g \
  -v "$PWD:/work" -w /work \
  sha256:6094a683e318608407abf0742b55c585ce504b9823d9e5c987693d752e04b1b9 \
  python -B experiments/application_sensor_paths/run.py \
  --input-binaries build/application-followup-20261027-01/max31855-faults/after/binaries \
  --utility build/application-followup-20261027-01/max31855-faults/utility \
  --scale-utility build/application-repairs-20261028-01/max31855/utility/iio_generic_buffer \
  --output build/sensor-paths-new
python3 -I -B experiments/application_sensor_paths/audit.py \
  --input build/sensor-paths-new --output build/sensor-paths-new-audit.json
```

The plan hash is
`bdc2c445ea6e5b3e60e9f13d663f2cad30c617397730b595ab8776e435486a80`.
The production RTL, existing firmware generator, driver and specialized utility
are unchanged. The sensor program has 53 words; the host reloads it through the
public loader only between complete SPI frames, while UART continues. This is
host-assisted stream testing, not a new autonomous sensor program.

The real pinned Linux 5.13-rc1 driver and buffer code run in QEMU. The test-only
wrapper injects read results in user space; it does not claim that real IIO
normally returns three-byte scans or that SPI itself failed. The nominal utility
exits with its inherited code 1; the three fatal cases expect Linux error codes
modulo 256. All seven guests themselves exit successfully, and the observer
requires the corresponding exact utility exit.

This is a bounded digital integration test. Model time pauses between host
requests. It does not establish analog conversion behavior, throughput,
overrun handling, physical fault frequency, SDF timing, board behavior or silicon
operation. Ambient suppression on fault remains the conservative policy described
in the [fault-display experiment](max31855-fault-display.md).
