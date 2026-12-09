# Complete Linux driver, real interrupts, simulated chip

2026-10-04. **All nine declared Linux/RTL cases passed the independent wire and
userspace-outcome audit.** This experiment runs a complete Linux kernel and the
complete historical MCP23017 driver, coupled to the production RTL through a
separate virtual I2C controller. It replaces the earlier handler excerpt's
mutex, register transport, interrupt dispatch and application-notification shims
with actual kernel services.

The result supports complete Linux software integration under the declared
virtual fixture. It is not physical-board or manufactured-chip validation.

## What actually ran

- ARM64 Linux 5.13.0-rc1 at `50bdc4d44110acb5f45670227b16b9fbbaf08527`,
  built locally with GCC 12.2 and booted in QEMU 7.2.22.
- The complete, unchanged upstream MCP core driver from the old, race-repair
  and complete-repair revisions. All three use the same kernel base; their
  upstream I2C transport and header are byte-identical.
- Real driver probe, regmap caching, GPIO configuration, Linux mutexes,
  shared level-triggered threaded IRQ dispatch and a userspace GPIO event
  consumer. Cached regmap reads do not necessarily produce bus transactions.
- The unchanged production ASIC RTL, loaded through its public interface.
  Its actual P2 output drives the modeled peripheral input. The late-input
  case uses the current repaired 64-word trigger. Early/no-event controls
  use separate short programs on the same RTL.
- A newly written, bounded BANK=0 MCP23017 digital model. It starts with
  input directions and disabled interrupts; nine actual kernel configuration
  writes enable the test input before the chip is armed. The model receives
  no driver-version or expected-result selector.

Each case uses a fresh guest boot. No host loader command occurs after arming.
The virtual controller supplies 5 us SCL high periods, with additional low
setup intervals between bytes. The chip clock is 20 MHz in the RTL fixture.

## Observed result

The practical scenario is a documented Linux defect: a shared interrupt can
start the handler while the expander has no event; an input then arrives after
Port A's interrupt flags have been read. Continuing with a capture/GPIO read
can consume that event without reporting it. See the [original race repair][race]
and its [required mutex-unlock follow-up][unlock].

| Input condition | Old driver | Intermediate repair | Complete repair |
| --- | --- | --- | --- |
| No event | 0 notifications; next GPIO read completes | 0 notifications; next GPIO read blocks | 0 notifications; next GPIO read completes |
| Event before service | 1 notification; IRQ clears | 1 notification; IRQ clears | 1 notification; IRQ clears |
| Event during Port B flag byte | **0 notifications; event consumed** | **0 notifications; IRQ remains pending; mutex blocks** | **1 notification after real kernel redispatch; IRQ clears** |

For the late-input cases, the same RTL output rises at 4,267,425,003 ps on the
simulation timeline, inside the selected INTFB data-bit interval. The old
driver reads flag word zero, then capture/GPIO word one, but reports no event.
The complete repair reads zero, returns normally, and receives a second parent
IRQ through Linux's actual interrupt subsystem. That second service reads
flag word one and reports the event to the application exactly once.

The intermediate repair's failure is not a fabricated lock flag. An ordinary
GPIO-value ioctl blocks in the real driver. Its task state is `D`, and its
recorded kernel stack contains `mcp23s08_get+0x28`. Disassembly of the exact
loaded module maps that return address to the `mutex_lock` call. The observation
is bounded at ten seconds of guest time; this is not a hardware timing limit.

## Verification

The independent observer decodes SDA/SCL into complete bytes, ACK/NACKs and
transaction boundaries. It checks those against the actual guest I2C requests
and sampled replies, reconstructs public-loader writes, checks passive bus-pin
ownership, locates the input against the observed data clocks and reconstructs
the modeled interrupt/read-clear effects from wire bytes independently of the
peripheral implementation. It also matches guest and host RPC ledgers, GPIO
event logs, serial summaries and kernel progress observations.

Six copied-evidence controls are rejected, including coherently moving the
input one bit early, suppressing its IRQ while updating aliases, inventing a
userspace notification, and reporting different loaded firmware. Eight separate
model tests cover the bounded probe/configuration/read-clear behavior.

Source and binary provenance is checked separately, including the upstream
driver revisions, loaded module images, kernel configuration, actual trigger
bytes and production RTL. The provenance supplement is a post-run audit,
not a claim of external attestation or a pre-run capture of every file.
An additional rebuild from retained source reproduced all eight tested guest,
fixture and driver-module binaries byte-for-byte. It reused the preserved
kernel build mounted read-only; this was not another full kernel build.

The main retained result directory is `build/linux-integration-01/matrix-01/`.
It contains per-boot consoles, raw observations, initramfs images, source
snapshots, commands and execution receipts. `audit.json` and
`audit-controls.json` record observer results. The experiment's
[README](../../../experiments/linux_integration/README.md) gives reproduction steps.
The separate reports are `supplemental-provenance-01/report.json` and
`source-rebuild-01/report.json` inside that result directory.

## Failed preparation attempts remain visible

Four earlier integration attempts are retained. They exposed missing
`regmap-i2c` loading, disabled virtio transport/zero IRQ allocation, an assertion
applied during legitimate loader updates, and GPIO descriptor cleanup needing
more device transactions after the broker had finished. These were fixture
and environment problems; neither the upstream driver nor production RTL was
changed to make the declared outcomes pass.

The final guest acknowledges the complete observation and powers off before
descriptor cleanup. This avoids further configuration transactions after the
transport is closed and preserves the intermediate driver's lock defect.
The experiment does not qualify normal unbinding, shutdown or recovery.

## Remaining limits

Guest CPU execution and socket waiting do not advance the chip's simulated
clock. Only the declared bus, loader and idle operations do. The parent IRQ
line is updated at RPC boundaries. Thus this is functional coupling with a
real kernel, not calibrated Linux-to-wire timing; its watchdog bounds simulated
time rather than wall time. The initiating second shared-line source and parent
interrupt controller are explicit virtual fixtures.

Coverage is one persistent GPA0 rise, three driver revisions, three conditions,
one selected bus cadence and one source phase. The peripheral is an ideal
digital subset, not a complete or electrical MCP23017 model. There is no claim
about all schedules, all traffic, physical devices, analog pins or fabricated
silicon. The earlier release and prior unfavorable comparisons are preserved.

This strengthens the practical example: a developer can reproduce the known
failure and check its repair through a complete Linux software path. It does
not establish that this is faster or preferred over capable alternatives.

[race]: https://github.com/torvalds/linux/commit/897120d41e7afd9da435cb00041a142aeeb53c07
[unlock]: https://github.com/torvalds/linux/commit/884af72c90016cfccd5717439c86b48702cbf184
