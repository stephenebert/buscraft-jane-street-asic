# When a failed sensor read looks like a temperature

A simulated sensor withheld the read-address acknowledgement. Eight of the
eleven Linux 6.12 drivers surfaced an error. AD7414 returned its previous
value. DS1621 and LM77 returned numbers that changed when we changed only the
adapter's error code. The checker on the next engine flagged all eleven faults.

## What Linux returned

The table gives sysfs results in millidegrees Celsius. E121 is EREMOTEIO and
E5 is EIO. A dash means that the test did not include a checksum field. Normal
is the changed reference reading immediately after the stale sample. Each
subsequent fault was followed by the same normal reading in that boot.

| Linux driver | Baseline | Normal | Stale | Wrong | Zero high byte | Missing ACK | Late bit | Bad CRC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| lm75 | 24000 | 28000 | 24000 | 31000 | 0 | E121 | -114000 | — |
| lm73 | 24000 | 28000 | 24000 | 32000 | 0 | E121 | -242000 | — |
| lm77 | 16000 | 32000 | 16000 | 48000 | 0 | -7500 | -2032000 | — |
| lm92 | 24000 | 28000 | 24000 | 32000 | 0 | E121 | -242000 | — |
| tmp103 | 24000 | 28000 | 24000 | 31000 | 0 | E121 | -114000 | — |
| tmp108 | 24000 | 28000 | 24000 | 31000 | 0 | E121 | -114000 | — |
| ad7414 | 24000 | 28000 | 24000 | 31000 | 0 | 28000 | -114000 | — |
| max1619 | 24000 | 28000 | 24000 | 31000 | 0 | E121 | -114000 | — |
| ds1621 | 24000 | 28000 | 24000 | 31000 | 0 | -438 | -114000 | — |
| sht21 | 19731 | 24536 | 19731 | 30027 | -46850 | E121 | 76703 | — |
| sht4x | 21308 | 26093 | 21308 | 31562 | -45000 | E121 | E5 | E5 |

In the 11 primary boots per model, Linux returned a number 46 times and an
error 10 times. Every one of the 56 injected cases produced one alarm, and
each of the 56 next normal reads succeeded with no alarm. All 11 initial
readings were quiet. Each model recorded 271 transfers in 123 marked readings
plus auxiliary traffic. The two extra error-code controls are counted separately.
The archived RTL and functional gate captures agree byte for byte. The Linux
results agree after excluding guest timestamps.

## Why two readings are especially interesting

Changing the virtual adapter's mapping of that same missing ACK from
EREMOTEIO (121) to ENXIO (6) left both complete pin traces unchanged.
DS1621 returned −438 and then 0 m°C. LM77 returned −7500 and then 0 m°C.
The test used separate boots for each mapping. Each driver reported success
to the process, and each following normal request returned the expected reading.

For [DS1621](https://github.com/torvalds/linux/blob/292ac9b693fa0ccb541abb54c60a8507507ce364/drivers/hwmon/ds1621.c#L185-L231),
the update path assigns the read result directly to the temperature array.
Signed division of −121 by 16 truncates to −7. Scaling by 62.5 and rounding
gives −438. For [LM77](https://github.com/torvalds/linux/blob/292ac9b693fa0ccb541abb54c60a8507507ce364/drivers/hwmon/lm77.c#L77-L140),
the word reader returns an unsigned 16-bit value. The signed conversion
divides by eight and multiplies by 500, giving −7500. Both calculations give
zero for −6. By contrast, the AD7414 path retains its cached sample when the
transfer fails. Its preceding value was 28000 m°C.

These two error conversions are reproducible candidates for driver fixes.
The relevant source spans in the linked Linux snapshot were byte-identical to
the tested v6.12 files. Only v6.12 was executed. We have no upstream confirmation
or evidence of novelty. Other numeric returns, particularly plausible stale
data, need independent context before they can be called wrong.

## Testing the two fixes

When Linux 6.12 sees no acknowledgement during the address phase, its
[I²C documentation](https://docs.kernel.org/6.12/i2c/fault-codes.html)
specifies `ENXIO`. In the original test this produced a convincing 0 °C,
even though the sensor had sent no temperature bytes.

The local [DS1621](patches/ds1621.patch) and [LM77](patches/lm77.patch)
changes keep each read result signed until it passes the error check.
A failed refresh invalidates the cache and returns the error through sysfs.
The driver commits new values only after all reads in the refresh succeed.

| Driver | Adapter error | Stock sysfs | Patched sysfs | Next normal read in both runs |
|---|---|---:|---|---:|
| DS1621 | `EREMOTEIO` | −0.438 °C | `EREMOTEIO` | 28 °C |
| DS1621 | `ENXIO` | 0 °C | `ENXIO` | 28 °C |
| LM77 | `EREMOTEIO` | −7.500 °C | `EREMOTEIO` | 32 °C |
| LM77 | `ENXIO` | 0 °C | `ENXIO` | 32 °C |

I repeated 13 boots on each model with each kernel, 52 boots in all. The
configuration, initramfs, fixture, firmware and chip stayed the same. The
stock rerun reproduced the archived matrix. Across the 56 primary faults,
Linux returned **44 numbers and 12 errors** after the changes. Each run
raised 56 alarms and recovered on all 56 following normal reads. The two
`ENXIO` controls are outside those counts. The nine other drivers behaved
identically. The stale value returned by AD7414 remains in the results.

The [trace comparison](repair.py) checks every edge through the missing ACK.
The patched refresh then stops early. DS1621 skips two limit reads and LM77
skips five auxiliary reads. Removing only those transfers from the original
recording and shifting the remaining timestamps by their duration reproduces
every subsequent edge. RTL and functional gates agree within each run.

The fixture waits at least 8.1 guest seconds between samples for cache expiry.
Immediate retry behavior, probe and write errors, and failures in other
registers were outside this test. The two patches apply to Linux 6.12 under
GPL-2.0-or-later. They have not been submitted or confirmed upstream.
See the [comparison report](../../../results/build7/driver_matrix/repair/report.json)
and [before and after captures](../../../results/build7/driver_matrix/repair/traces.zip).

## Repeat the failure without a chip model

In one boot the stock LM77 driver reported **−7.500 °C twice**. The first
time, the adapter supplied the valid bytes `FF 88`. The second time, it
returned `EREMOTEIO` and no bytes. After the patch only the first read
returned a temperature. Both patched drivers also accepted
a genuine zero from `00 00` and passed an `ENXIO` error through to the caller.

I removed the chip simulation and answered the guest's register requests
[directly](standalone.py). The adapter uses six inputs defined in the script.
It reads no saved bus traces and does not know which kernel is running.
The QEMU transport, virtual I²C fixture, kernel images and initramfs are
shared with the pin experiment. This control isolates the driver conversion.
It adds no evidence about pin timing or physical devices.

The eight additional boots cover two drivers, two error codes and two kernels.
Each row below gives all six `temp1_input` reads in order, in °C. The paired
runs differed only at the fifth read. All 40 non-fault reads succeeded.

| Driver | Injected error | Initial | Real zero | Real negative | Before | Failed read, stock → patched | Recovery |
|---|---|---:|---:|---:|---:|---|---:|
| DS1621 | `ENXIO` | 24 | 0 | −7.5 | 28 | 0 → `ENXIO` | 28 |
| DS1621 | `EREMOTEIO` | 24 | 0 | −7.5 | 28 | −0.438 → `EREMOTEIO` | 28 |
| LM77 | `ENXIO` | 16 | 0 | −7.5 | 32 | 0 → `ENXIO` | 32 |
| LM77 | `EREMOTEIO` | 16 | 0 | −7.5 | 32 | −7.5 → `EREMOTEIO` | 32 |

From the checkout or the extracted quick kit, use Python 3.11+ to check
the [48 readings](../../../results/build7/driver_matrix/standalone/report.json)
against the [consoles and adapter logs](../../../results/build7/driver_matrix/standalone/captures.zip)
offline. The command prints millidegrees Celsius, `E6` or `E121`. Each adapter
row records sequence, sample, command, requested length and returned bytes.
A null reply means the transfer failed.

```sh
python3 -B -m experiments.build7.driver_matrix.standalone
```

For **fresh QEMU boots** in a checkout, use a Linux ARM64 Docker environment.
If the pinned tools image is absent, follow the two image builds in the
[Linux setup](../../linux_integration/README.md) and set
`MATRIX_IMAGE=protocol-linux-integration:20261004` in the environment.
Place [linux-6.12.tar.xz](https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.tar.xz)
in the archive directory. The build script checks its SHA-256. Use new
directories below, or reuse the two guest builds from the pin experiment
and run just the last command. No physical archive or HDL tools are needed
to run this control.

```sh
study=experiments/build7/driver_matrix
sh "$study/build_guest.sh" /tmp/stock-guest /path/to/kernel-archives
sh "$study/build_repair.sh" /tmp/patched-guest /path/to/kernel-archives /tmp/stock-guest
python3 -B -m experiments.build7.driver_matrix.standalone --run /tmp/stock-guest /tmp/patched-guest /tmp/new-control
```

## Scope and controls

* An ARM64 Linux guest in QEMU bound each original hwmon driver to an
  instrumented virtual adapter. Reading the real sysfs file initiated traffic.
  A simulator translated traffic to pin changes. Firmware alone generated ACKs
  and data. One image pair was uploaded and read back per boot. The target
  used 96 words and the checker 56, or 146 and 96 for SHT4x.
* A fixture wire marks the first temperature read in a sample, and another
  identifies the final command byte. The target counts marked reads to
  schedule faults. The checker knows to expect a changed measurement after
  the baseline. It tests the address, ACK and first byte. For SHT4x it also
  compares the low byte and the expected temperature CRC. It cannot infer
  freshness on an arbitrary sensor without this reference.
* A late bit means SDA stayed released on clock one, then seven bits were
  sent. SHT4x retained the original CRC, so its late case also failed CRC.
  Its separate bad-CRC case kept the data unchanged. Its stale, wrong and
  zero-byte cases carried valid CRCs. The SHT21 path read two bytes only.
  No checksum result is claimed for the other ten paths.
* LM77 rereads its temperature register for alarms. That second read was
  unmarked and returned zero, as did auxiliary reads. These are controlled
  register paths. We did not emulate complete sensors or test arbitrary loads.
* The shortest SCL period was 2640 ns and the shortest low time 1320 ns.
  The alarm lasted 180 ns. All figures are functional simulation times.
  The virtual guest could advance while the simulator worked. Its elapsed
  times have no device-latency interpretation. Early development runs with a
  1260 ns half-cycle and a 600-second guest-clock transport timeout were
  excluded. That timeout sometimes expired during gate computation. We moved
  supervision to the host and reran all 26 boots using the same 1320 ns
  half-cycle on both models. The original matrix used unmodified drivers. The follow-up changed only the two Linux drivers.

## Recheck

Run from the root of [`buscraft-review-50mhz-r2`](../../../docs/current-release.md#check-the-tagged-checkout) with Python 3.11 or newer.

```sh
python3 -B -m experiments.build7.driver_matrix.verify
python3 -B -m experiments.build7.driver_matrix.repair
```

This rebuilds the two firmware images per driver, checks boot arguments,
decodes pins independently of the assembler, rechecks the sysfs values and
controls, and compares each recording with its peer. See the [report](../../../results/build7/driver_matrix/report.json)
and [guest hashes](../../../results/build7/driver_matrix/guest.json).
The [raw captures](../../../results/build7/driver_matrix/traces.zip) include
both consoles, both images, bus logs and wire transitions.

For a new simulation, set `B7_PHYSICAL` to the path of `Buscraft-physical.zip`.
Install Icarus Verilog and supply the cached ARM64 [Linux tools image](../../linux_integration/Dockerfile)
and an existing linux-6.12.tar.xz in the indicated directory. MATRIX_IMAGE
can override the image ID for local toolchains. The scripts use offline containers.

```sh
sh experiments/build7/driver_matrix/build_guest.sh /tmp/sensor-study /path/to/kernel-archives
python3 -B experiments/build7/driver_matrix/run.py /tmp/sensor-study verified --jobs 5
python3 -B -c 'from pathlib import Path; from experiments.build7.driver_matrix.verify import evaluate; print(evaluate(Path("/tmp/sensor-study/verified"))["primary"])'
```

To repeat the follow-up, keep the stock workspace from the commands above.
Use the same archive, tool image and physical ZIP.

```sh
sh experiments/build7/driver_matrix/build_repair.sh /tmp/sensor-fix /path/to/kernel-archives /tmp/sensor-study
python3 -B experiments/build7/driver_matrix/run.py /tmp/sensor-fix verified --jobs 5
python3 -B - <<'PYTHON'
from pathlib import Path
from tempfile import TemporaryDirectory
from experiments.build7.driver_matrix import repair
with TemporaryDirectory() as tmp:
    original = Path(tmp)
    repair.matrix.unpack(repair.matrix.OUT / "traces.zip", original)
    result = repair.compare(original, Path("/tmp/sensor-study/verified"), Path("/tmp/sensor-fix/verified"))
    print(result["patched"])
PYTHON
```

Guest build timestamps can change binary hashes. The comparison uses the captured
bus and sysfs results. The default offline checks never run QEMU or download files.
