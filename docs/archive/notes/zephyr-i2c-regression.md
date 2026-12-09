# Zephyr I2C interrupt regression

September 21, 2026. The source experiment passes 200 checks across the original
driver and each of three upstream fixes. It executes authentic C interrupt
handlers with a declared register adapter. It does not execute a Cortex-M CPU,
the Zephyr scheduler, a full STM32 peripheral or physical pins.

The [executed record](../../../results/zephyr_i2c_regression.json) retains source hashes,
raw register snapshots, calls and results. The
[runner](../../../experiments/zephyr_i2c_regression.py) independently decides whether
the modeled hardware requests an interrupt; the
[source adapter](../../../experiments/zephyr_i2c_source.py) runs the upstream handlers.

## Result

| Supplied register boundary | Original driver | Change that suppresses the request |
| --- | --- | --- |
| Error completion with TXE already pending and interrupts enabled | Event request remains after error handling | First fix disables transfer interrupts |
| Empty write completion with BUF still enabled | Event request remains until hardware progress | Second fix disables BUF |
| Software read direction with stale TXE and no higher-priority flag | Event request remains until hardware progress | Third fix disables BUF and later restores it after ADDR |

These are conditional boundary checks. They do not establish that a normal
transfer reaches every supplied state. Eight repeated calls with no external
progress are a bounded test, not a CPU timing measurement or proof of a
permanent interrupt storm.

The negative and progress controls materially narrow the original hypothesis:

- Address NACK without TXE quiesces in every revision and sends no data byte.
- The original final-byte path already disables BUF. With the first byte moving
  into the empty shift register, TXE remains set but does not request an event.
  Subsequent normal BTF completion also quiesces in all four revisions.
- Explicit successful START or STOP completion clears the pending transmit
  condition even in the original driver.
- After the patched read handoff, address handling restores buffer interrupts,
  and a real call to the receive handler stores the supplied byte and signals
  completion. Suppressing all receive work would fail this control.

Therefore the suggested ordinary address-NACK trigger is not a reproduced
freeze in this experiment. The project has not yet established the external
sequence needed for the reported production failure.

## Source and hardware audit

The merged source chain is `ce71fb46` before the changes, `9f5bde79` for error
teardown, `83f8c21a` for write completion, and `30b22fc8` for read handoff.
Full identifiers and per-file hashes are in the result. The PR's original
commit-list identifiers differ from this rebased chain.

The [original issue](https://github.com/zephyrproject-rtos/zephyr/issues/106871)
reports field freezes but labels its deterministic single-NACK instructions as
code analysis rather than a controlled bench reproduction. The
[accepted fix](https://github.com/zephyrproject-rtos/zephyr/pull/106888)
does not replace a hardware-semantics audit.

[ST RM0090](https://www.st.com/resource/en/reference_manual/dm00031020-stm32f405-407-415-417-437-455-469-application-note-stmicroelectronics.pdf),
Figure 245 and the SR1 description, specify separate event/error enable gates.
TXE is absent during addressing, is not newly set after NACK, and clears when
START or STOP completes. A control-register request and hardware completion are
different events. DR effects depend on pipeline occupancy. Clearing ADDR is not
documented to clear TXE. These details prevent the model from freezing a flag
that real hardware could clear. The audit used indexed text from the official
manual; a complete local PDF was not successfully downloaded.

The adapter extracts unchanged functions, selected constants and authentic ST
LL register operations from hash-pinned sources. It adds three explicit MMIO
wrappers for DR reads, DR writes and ADDR clearing. Minimal C types and a
completion-call counter replace kernel infrastructure. Controller-only STM32F4
interrupt operation is selected; target mode, DMA and SMBus alert are excluded.
Initial state and future hardware events come from the test fixture. Source,
license, generated-C and adapter hashes are recorded.

## Reproduce

```sh
python3 experiments/zephyr_i2c_regression.py
```

Python 3.9 or later and a native C compiler are sufficient. The first run fetches
pinned upstream source and licenses; later runs verify the cached hashes.
Generated source and libraries remain under `build/zephyr-i2c-sources`.
`--output` selects an alternative JSON report. The dedicated firmware-regression
workflow repeats the experiment on Linux and saves its source and evidence.

## Implication for the demonstration

Keep the programmable debugger direction, but do not present this source test
as an old/fixed board demonstration or a novel fault-injection mechanism.
The next evidence needed is a reachable transaction and interrupt sequence,
including hardware progress and meaningful application observation.

Stock [QEMU STM32F405](https://github.com/qemu/qemu/blob/c1c18d1e640b64292859ce9f30f3c344edfb0294/hw/arm/stm32f405_soc.c)
does not implement its I2C controllers. The inspected
[Renode model](https://github.com/renode/renode-infrastructure/blob/2e274e0c7e83d3d2770fa7991987ff195d82d74f/src/Emulator/Peripherals/Peripherals/I2C/STM32F1_I2C.cs)
pulses interrupts and abstracts away critical flag and bus behavior. Neither
unmodified model supplies an independent full-firmware validation of this case.
