# Full Zephyr application feasibility gate

October 2, 2026. Pre-execution plan for a bounded local CPU experiment. This is
an ordinary timing-aware emulator baseline, not a new chip or a demonstrated
usability advantage. Production RTL and previous experiments stay unchanged.

## Frozen scope before the first application run

Build the complete Zephyr kernel at
`62a13fb03b84ab618e6f2a26e36b90d2fcddfb83` (2.3.99, July 2020) for
`native_posix_64`. Compile its entire AT24 driver unchanged. For the old arm,
substitute the complete driver file from its immediate parent
`41279af8a416e45b26a08550a3fe882d4aabba5a`; all other kernel and application
files must remain identical. Record both complete driver hashes and prove the
upstream commit changes only this file.

The application calls public `eeprom_write` and `eeprom_read`, including normal
device initialization and the driver's mutex/wrapper code. It writes `CA` at
word `03`, reads it back, and prints the observed outcome and bus chronology.
The I2C controller is an application-supplied ordinary callback registered
through the actual 2020 `i2c_driver_api`. This revision predates the current
Zephyr I2C emulator framework; it will not be silently adapted to modern APIs.

The first gate has four conditions for each driver revision:

| Condition | Peripheral behavior | Scheduler | Expected old / fixed |
| --- | --- | --- | --- |
| instant | Commit at completed write | Ordinary | Success / success |
| busy | Program for 2 ms | Ordinary | Success / success |
| delayed | Program for 2 ms | Higher-priority 5 ms occupation after first NACK | Error without successful read / success |
| stuck | Never finish programming | Ordinary | Bounded error / bounded error |

Address `0x50`, size 16 bytes, one-byte pages, eight-bit word addressing, and
four-millisecond driver timeout preserve the existing declared fixture.
Model programming starts at the callback's completed write, not a measured
wire STOP. The model rejects transactions while busy, rather than inventing
bytes for a failed access. Actual I2C pins and the ASIC are not in this gate.

For delayed mode, the first busy access starts a real Zephyr one-shot timer.
Its callback wakes a higher-priority thread that calls real `k_busy_wait` for
5 ms. Native POSIX advances its simulated hardware clock during this call and
permits timer interrupts; the sleeping driver becomes ready but cannot resume
until that worker relinquishes the CPU. Do not replace `k_sleep`, uptime,
mutexes, or scheduling with stubs, and do not change the driver to trigger the
result. Log the timer/worker times and transfers. Verify that the worker
overlaps the requested sleep and the busy interval expires during occupation.

## Acceptance and stop rule

1. The full kernel and complete driver build on local Linux ARM64 without
   modifying either source for compatibility. An isolated build image may
   supply conventional tools and dependencies. Preserve failed attempts.
2. All eight outcomes match the declared matrix. Instant and ordinary-busy
   are required controls. Stuck-busy must terminate with error. Driver results
   and actual callback traces, not model predictions, determine success.
3. The delayed old driver must make no successful read after waking. The fixed
   driver must perform a later ready transaction and return the written byte.
4. The exact upstream driver source and application hashes remain unchanged
   throughout each measured run. Output directories must be fresh.

If the build requires source surgery, the scheduler condition cannot be
created without shimming sleep, or the matrix fails, stop and report it before
building an ASIC bridge. Do not broaden this gate into a full modern Zephyr
port, mutate the scenario after results, or claim a user productivity result.

The upstream four-test EEPROM API suite is a possible subsequent smoke check;
the first gate uses one ordinary public-API application. Neither is a full
board or a target CPU instruction-timing simulation. Native POSIX assumes zero
execution time except at explicit timing primitives. This experiment can
establish genuine kernel/driver execution under a deliberately scheduled load;
it cannot measure the probability or timing of load on a physical MCU.

## Primary sources

- [The complete upstream fix and immediate parent](https://github.com/zephyrproject-rtos/zephyr/commit/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83).
- [Pinned native POSIX documentation](https://github.com/zephyrproject-rtos/zephyr/blob/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83/boards/posix/native_posix/doc/index.rst).
- [Pinned Linux ARM64 build support](https://github.com/zephyrproject-rtos/zephyr/blob/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83/arch/posix/Linux.aarch64.cmake).
- [Pinned native timer and busy-wait implementation](https://github.com/zephyrproject-rtos/zephyr/blob/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83/drivers/timer/native_posix_timer.c).
- [Pinned ordinary EEPROM API tests](https://github.com/zephyrproject-rtos/zephyr/blob/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83/tests/drivers/eeprom/src/main.c).

No hardware access, SSH, GPU, public release, or purchase is part of this gate.
