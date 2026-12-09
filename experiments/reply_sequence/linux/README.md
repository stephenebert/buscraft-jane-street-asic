# One preloaded sequence reaches a real Linux buffered application

The candidate at 40 MHz supplied healthy → open-circuit fault → recovered −10.25°C
through three actual Linux-triggered SPI reads, using one 84-word preloaded image
and no controller writes between reads. The same specialized buffered application
printed the expected existing literal rows and disabled its buffer and trigger.

This is the buffered-stream phase only. A derived guest skips five earlier test
script diagnostics: two direct sysfs channel reads and three preliminary raw IIO
buffer scans. Those calls were after the unchanged driver probe and discovery;
no driver initialization was removed. The derived guest retains metadata,
maxim_thermocouple driver binding, the trigger-enable barrier, one application
process, three triggered reads, transfer accounting, and cleanup checks. The
original guest and bridge sources are untouched. Guest derivation is retained.

`linux-03` boots three independent cases with exactly the same guest, application,
kernel Image, and kernel fixture module bytes. The application was freshly built
from the same pinned specialized source and reproduces binary SHA256
`b2fae4577e1b9cb22ddf824d7c8a88ba690b2b4c6dab3bba984d2ddeb4478898`.
The unchanged kernel and fixture come from verified cached inputs; neither is
rebuilt or patched. The independent verifier opens each initramfs and confirms
the actual guest, application and fixture bytes against the execution records.

| Case | Observed wire/application sequence | Reloads after initial load | Host UI states during acquisition |
|---|---|---:|---:|
| Autonomous | healthy, fault, recovery | 0 | 1 |
| Reload comparator | healthy, fault, recovery | 2 | 62 |
| Incorrect no-advance firmware | healthy, healthy, healthy; rejected | 0 | 1 |

The incorrect firmware differs from the 84-word valid image by one accumulator
immediate (`4401`→`4400`), preventing sequence advancement. It runs through the
same real Linux application and is rejected for wrong public-wire words and
wrong literal display rows. Two further observer controls reject a missing fault
label and an inserted host UI transition in copied captures.

One persistent DUT and bridge instance serves all three reads in each case.
There is no reset or START between reads. Host UI is constant from autonomous
startup through final acquisition; the fixture also rejects any host change
while acquisition is active. Continuous peer UART decodes nine frames in the
autonomous case and 11 in the reload comparator; the comparator's extra loader
traffic extends simulated duration. This Linux check decodes UART; the separate
RTL sequence matrix provides exact busy-versus-isolated UART comparisons.

Public pins independently reconstruct `01941400`, `01951401`, `ff5c1400` and bind
them to socket responses, kernel transfer records, and displayed values. Actual
clock captures show 25,000 ps periods; SPI phases are 3.2 µs and UART bits 6.4 µs.
Autonomous SO releases within 150 ns. The raw captures and earlier successful packets (`linux-01/02`) are preserved;
final three-case evidence is `linux-03`. The comparator now skips the redundant
first healthy reload and reloads only when the reply changes: two necessary
between-read reloads. Exact guest/application/kernel/module bytes match linux-02.

A small reporting correction is recorded in the final independent verifier:
the original audit metrics repeated the expected display rows under an ambiguous
`application_rows` field even in negative cases. Acceptance already compared the
actual console correctly and rejected the bad firmware. The final auditor now
records observed and expected rows separately; unchanged raw captures were
re-audited and the final auditor hash is bound separately.

This is real Linux and application execution connected to RTL via the existing
synthetic SPI fixture. Chip time freezes during QEMU/IPC waits. It is not physical
Linux, continuous wall-clock operation, SDF, a sensor conversion model, or a
hardware FIFO. Cached local runtime and inputs were used offline; no dependencies
were installed.

## Reproduce from any checkout

Provide an existing, qualified dependency directory containing
`binaries/{Image,config,kernel_fixture.ko}` and `utility/` (including `build.json`,
`source/`, and `include/`). A retained packet's `dependencies/` directory has this
layout. The runner checks the pinned kernel/module hashes and the exact eight
application-source hashes; moving the directory does not change acceptance.
The pinned local Docker image must already exist. Use `--docker` and `--socket`
for a different local installation; the runner requires a Unix socket, disables
network access and never pulls an image. No dependency path is embedded in the
current runner.

From the repository root, replace the dependency path with that local directory:

```sh
python3 -B experiments/reply_sequence/linux/run.py \
  --output experiments/reply_sequence/evidence/linux-reproduction-01 \
  --dependencies /absolute/path/to/qualified/dependencies
python3 -B experiments/reply_sequence/linux/verify.py \
  --input experiments/reply_sequence/evidence/linux-reproduction-01
```

The verifier now pins the qualified 40 MHz hold-last firmware hash directly;
`--firmware-reference` optionally also checks a historical image directory. The
main integration replay consumes `tools.reply_sequence.reply_sequence_program`
and binds that source in its snapshot. The [main integration results](../../../results/identity_integration_20261030.json)
report the fresh replay. The earlier `linux-03` run covers the candidate. The kernel/module
and container are cached inputs. The guest and specialized application are freshly
compiled from the same sources; no kernel or driver patch is introduced.
