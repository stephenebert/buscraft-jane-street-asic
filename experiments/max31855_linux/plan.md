# MAX31855: preserving sensor faults through Linux acquisition

Recorded 2026-10-17 before executing this Linux experiment. Preserve the
Buscraft engineering baseline `39baefd6d366a2acd9d109141b951e8599530738` and
all existing evidence. Production RTL, driver and official application are
unchanged. Work is local; both repositories remain private and the spending
limit stays at $0.

## Question and scope

Can Buscraft supply a deliberately faulty thermocouple frame that the real
Linux direct-read interface rejects, while the raw buffered interface retains
the fault and the official generic display converts only its temperature
channels? This tests a concrete acquisition-mode assumption a developer could
check before connecting a sensor. It does not presume a new Linux bug, loss of
the fault bits from the raw buffer, or an advantage over other test instruments.

Use the unchanged 53-word firmware qualified in
[`../max31855/plan.md`](../max31855/plan.md), at a 20 MHz core and 156.25 kHz
mode-0 SPI under its slowed, exclusive-bus contract. Each run supplies one
preloaded 32-bit frame. Sensor conversion timing, physical temperature changes
and real fault detection are absent. The plausible temperature bits in the
three fault profiles are intentionally chosen test data; they are not a
measurement of what a broken physical sensor would report.

Run the actual Linux kernel and unmodified `maxim_thermocouple` driver, with a
test SPI-controller adapter conveying each four-byte request to Buscraft RTL.
The reply must come from observed SO bits, not directly from the profile table.
The adapter, QEMU, firmware and any transaction-level RTL restart boundaries
must be described explicitly. This does not qualify a physical SPI controller,
wall-clock acquisition latency, or continuous chip state across a restart.
Do not infer continuous UART operation across the Linux session from the
separately qualified concurrent UART firmware test.

## Pinned primary sources and prior prediction

The executable kernel source is Linux 5.13-rc1 revision
[`50bdc4d44110acb5f45670227b16b9fbbaf08527`](https://github.com/torvalds/linux/tree/50bdc4d44110acb5f45670227b16b9fbbaf08527).
It is selected to reuse the established local Linux fixture, not as a claim
about running the latest kernel. Fetch and hash the following upstream files;
retain the applicable Linux license notices with any redistributed sources.

| Path within that revision | SHA-256 |
| --- | --- |
| `drivers/iio/temperature/maxim_thermocouple.c` | `231a9a2817a2dbeac92898576df6a03ead416e09171f1fb45cea63177ded31ff` |
| `tools/iio/iio_generic_buffer.c` | `a9e4ea2cd4c6f89d367fe390c291481d7cd36cd873ccd0e68b6a378fdc45c5fc` |
| `tools/iio/iio_utils.c` | `fa47b930d6f38ac51866a1e02b933909bced1c37ae9cd6ea1d3d5b284f729aab` |
| `tools/iio/iio_utils.h` | `98f0f2739b9c29f0e8b19a629da2904de66666a9ce9594017ed9c890976bb4b1` |
| `tools/iio/Makefile` | `7db6fcb1d1de5f77d9b47e2e8a0986043dec1d294a368839d3c6cd5ec117a3f4` |
| `drivers/iio/trigger/iio-trig-sysfs.c` | `c25d39197f0cd5c23f73d304d58e7e690561116f8109e3595873ab77fe21e718` |
| `drivers/iio/trigger/Kconfig` | `7821655cfb088c06fe49a4917e10072a904048827c64f5ad3c6271f5976766d2` |
| `drivers/iio/temperature/Kconfig` | `85ee4e21d60c143ad07c1f5b17d97bbaa229b9e10c7e7d5a62d06b7faa305a7c` |

Source-derived predictions, recorded before execution:

1. The [direct-read function](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/iio/temperature/maxim_thermocouple.c)
   tests D16 and returns `-EINVAL` for either temperature channel when it is set.
   Healthy readings are shifted and sign-extended into integer raw values.
2. That driver's trigger handler calls `spi_read` for all four bytes and pushes
   them to the IIO buffer without the direct path's status-bit check. With both
   temperature channels enabled and the timestamp disabled, the predicted
   four-byte scan is the original SPI word, including D16 and D2:0.
3. The [official example application](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/tools/iio/iio_generic_buffer.c)
   reads channel metadata, then shifts and masks each 16-bit storage value in
   `print2byte`. This discards D16 and D2:0 from the displayed temperature
   channels. It has no MAX31855-specific fault decoder. The expected display
   has temperature numbers without a fault warning, while the raw data remains
   available to a sensor-aware application.

As a bounded relevance check, the same direct status check and unchecked
buffered push appear in the [mainline driver at
`58161ead29e50d70a317ea26b472e0c7508e69da`](https://github.com/torvalds/linux/blob/58161ead29e50d70a317ea26b472e0c7508e69da/drivers/iio/temperature/maxim_thermocouple.c),
retrieved on 2026-10-17, SHA-256
`478f596d3b79b2f19448e91bda5e4cd50ea789d15efc46b5ad5377605bc3a608`.
That is source inspection only; this experiment does not execute that revision
or claim every current application behaves the same way.

## Fixed matrix and expected observations

Use every profile in `experiments/max31855/profiles.json`, SHA-256
`b2ef3217f15c350fc6239035417420b0f8e7adf5da32f312946269c17fdd7e05`.
Each profile has two direct sysfs raw reads, three raw-buffer scans and three
official-application scans: eight SPI reads per profile, 64 reads total.
Record any extra read and its cause rather than silently discarding it.

The direct values below are raw integers. The official utility multiplies by
the exported scales and prints **millidegrees Celsius**, not Celsius.
Float formatting differences are irrelevant if the numerical values agree.

| Profile | Four bytes, MSB first | Direct thermocouple / ambient | Display thermocouple / ambient, mC |
| --- | --- | --- | --- |
| room | `01 94 14 00` | `101 / 320` | `25250 / 20000` |
| negative | `ff 5c 14 00` | `-41 / 320` | `-10250 / 20000` |
| hot | `4e 20 55 00` | `5000 / 1360` | `1250000 / 85000` |
| cold | `f0 60 f7 f0` | `-1000 / -129` | `-250000 / -8062.5` |
| zero | `00 00 00 00` | `0 / 0` | `0 / 0` |
| open | `01 95 14 01` | `EINVAL / EINVAL` | `25250 / 20000`, no fault indication |
| short_ground | `01 95 14 02` | `EINVAL / EINVAL` | `25250 / 20000`, no fault indication |
| short_supply | `01 95 14 04` | `EINVAL / EINVAL` | `25250 / 20000`, no fault indication |

For all profiles, every raw scan must retain the exact four bytes in this
table. The three fault scans remain distinguishable from room and from each
other even though their converted displays are predicted to match room.

Capture device name, selected SPI ID, driver binding, channel names, scales,
scan indices, enabled channels and scan types from the running kernel. Expect
`in_temp_raw`, `in_temp_ambient_raw`, scales `250` and `62.500000`, and scan
types `be:s14/16>>2` and `be:s12/16>>4` at indices 0 and 1. Disable the timestamp
at index 2 and verify the resulting scan size is four bytes. If the actual
metadata differs, retain it and resolve the discrepancy before accepting the
conversion result. A direct read attempted with the buffer enabled can return
`EBUSY`; perform the direct reads with it disabled so that this is not confused
with the predicted fault rejection.

## Kernel and application setup

Enable `CONFIG_SPI`, `CONFIG_IIO`, `CONFIG_MAXIM_THERMOCOUPLE` and
`CONFIG_IIO_SYSFS_TRIGGER`. The MAXIM option selects `IIO_BUFFER` and
`IIO_TRIGGERED_BUFFER`; the SYSFS trigger depends on `SYSFS` and selects
`IRQ_WORK`. Retain the effective kernel configuration and build identity.
Bind the test device as `max31855k` rather than the deprecated generic ID.

Create a trigger by writing `0` to
`/sys/bus/iio/devices/iio_sysfs_trigger/add_trigger`. Discover the trigger
directory by its `name` value `sysfstrig0`; do not assume its numeric directory
index. The [sysfs trigger implementation](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/iio/trigger/iio-trig-sysfs.c)
queues `irq_work` on a `trigger_now` write. Such a write is not proof that a
scan completed. Serialize requests or wait long enough for observed completion,
and require exactly three completed scans. Coalesced or missing triggers are
fixture failures, not evidence for or against fault preservation.

Build the unchanged `iio_generic_buffer.c` and `iio_utils.c` with their matching
header and the pinned kernel UAPI headers. This revision uses
`IIO_BUFFER_GET_FD_IOCTL` and the `buffer0` channel attributes. Do not adapt its
code to a different kernel ABI. Manually enable the two temperature channels
and disable the timestamp, then invoke:

```sh
iio_generic_buffer -n maxim_thermocouple -t sysfstrig0 -l 1 -c 3
```

`-c` counts read iterations, not necessarily individual scans. `-l 1` limits
each read to one four-byte scan. Do not use `-a` or `-A`, which could enable the
timestamp, or `-e`, which changes the acquisition path. Start firing only after
the application has enabled the buffer. Keep full stdout and stderr, including
its setup messages; extract the three data rows without rewriting them.

This pinned utility leaves the final successful `poll` result in `ret`, then
returns it. The source-derived expected exit status in this event-driven mode
is therefore **1**, despite three successfully printed scans. Record this
status rather than requiring zero or patching the official utility. Missing
scans, error diagnostics or a different exit cause remain failures.

The raw-buffer reader is a separate, identified fixture component. It must
read from the actual IIO device, preserve each scan's bytes and report read
lengths/errors. It must not derive raw results from the profile table or from
the official utility's converted output.

## Acceptance and ways the hypothesis could be disproved

Before claiming an application result, verify the exact kernel driver and
official utility source hashes, effective configuration and runtime binding;
observe every complete SPI reply at Buscraft's public pins; and compare the
adapter bytes to those observed bits. Retain the plan hash, firmware HEX,
source snapshots, build/run commands, boot and SPI logs, raw scan files,
unmodified utility output, errno/exit statuses, metadata and independent
audit results. No host-supplied literal may bypass the RTL frame in the reply.

The prediction passes only if all eight profiles have the predicted direct
results and all 24 raw scans and 24 displayed scans agree with the table,
with the fault flags demonstrably present in the raw scans. Exact SPI
transaction counts and genuine IIO acquisition are part of acceptance.
Keep every discrepancy and failed attempt.

- If direct fault reads succeed, the predicted direct-path rejection is false
  for the executed setup; investigate the binding and bytes before drawing a
  broader conclusion.
- If raw buffering strips or suppresses the flags, the prediction that the
  raw interface preserves them is false. Do not describe such a result as
  solely a display issue.
- If the official display rejects or labels faulty frames, the proposed
  silent-display failure is disproved. Report that useful negative result.
- If bytes, scan placement, timing, metadata or source identity disagree,
  classify it as an unresolved fixture or implementation failure. Do not
  substitute a hand-written driver model to obtain the expected outcome.

If the prediction holds, the practical lesson is limited and actionable:
switching from direct readings to generic buffered conversion does not carry
the same fault indication into this display. A developer must choose an
explicit fault-handling policy. This is a reproducible test application for
Buscraft, not proof of a newly discovered kernel bug, universal driver failure,
human workflow preference, novel verification theory or superiority. No SDF,
electrical, physical sensor or manufactured-chip evidence follows from it.
