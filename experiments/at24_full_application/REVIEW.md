# Complete driver and kernel result

October 2, 2026. The [pre-execution plan](README.md) now has a passing result.
All eight declared cases execute the entire historical Zephyr AT24 driver,
its public EEPROM API, and the actual Zephyr kernel in local Linux ARM64.
No driver helper extraction, sleep shim, or kernel source modification is used.

The narrow result is stronger application evidence: **a normal API call fails
under genuine kernel scheduling in the historical driver, and the authentic
upstream patch repairs it.** This is an ordinary custom peripheral callback
baseline. It does not demonstrate a new debugging advantage or a newly
discovered driver bug.

| Peripheral and scheduling condition | Old driver | Fixed driver |
| --- | --- | --- |
| Instant-ready | Reads `CA` on first attempt | Same |
| Programming for 2 ms, ordinary scheduling | Reads `CA` on third attempt at 2.2 ms | Same |
| Programming for 2 ms, higher-priority occupation | Returns `-EIO` at 5.1 ms without another read | Reads `CA` on second attempt at 5.1 ms |
| Programming never completes | Returns `-EIO` at 4.4 ms, four attempts | Returns `-EIO` at 5.5 ms, six attempts |

The delayed case uses an actual kernel timer to wake a higher-priority worker
at 100 microseconds. Its real native `k_busy_wait(5000)` relinquishes control
at 5,100 microseconds. The driver's unchanged one-millisecond sleep becomes
eligible while that worker retains priority. The old deadline check exits
without retrying; the fixed retry issues another bus request. The full kernel
supplies uptime, threads, timers, sleep, and the driver's mutex.

## Bound evidence

The complete successful run is `build/at24-full-application-03/report.json`,
SHA-256 `d4bcaeb91ee03edc76736f54691beb315b071d4972d886df264e5e002fd6ae1b`.
The separate audit is `build/at24-full-application-audit-02/audit.json`, SHA-256
`f2eaa2af0784abf64e366e3a0afdab93b9f0b75ef80f7f29c964cec0c1391040`.

The audit compares **all 12,451 upstream files in each source tree** to the
downloaded archive with a pinned SHA-256. Only the old arm's complete AT24
driver differs, exactly matching its upstream parent. It binds both native
executables, driver/controller/application objects, kernel scheduler/mutex/
timer objects, build graph, linker maps and configuration. The linked binaries
retain actual driver and kernel function symbols. The one-megahertz native
hardware counter and ten-kilohertz tick configuration justify the time units.

Independent parsing checks all **29 logged transfers and 46 chronological
records**, including the NACK before scheduling load and the fixed driver's
successful retry after both readiness and worker completion. Six deliberately
corrupted chronologies are rejected. These are audits of recorded callbacks,
not a second source of physical I2C observations.

The original launcher writes `production_modified: false` as a declarative
scope field; that field is not itself a production-file integrity check.
The enclosing task separately preserves the repository's production inputs.

## Preserved attempts

- Run 01 failed during CMake generation, before any application execution:
  the old build system rejects empty GPIO/I2C libraries. Our unused GPIO
  configuration was disabled and the application controller was added to
  Zephyr's I2C library. No upstream source changed.
- Run 02 passed the eight conditions. Review found two warnings in our test
  code: a missing exit-function declaration and timestamp-format types. They
  were corrected without changing the workload, scheduler, or acceptance.
- Run 03 passes with those application warnings removed. All eight application
  outputs are byte-identical to run 02 after excluding the launch-command
  line. One historical kernel stack-attribute warning remains unchanged.
- Audit 01 passed source/chronology checks but failed on an auditor path error
  for the application object. Audit 02 corrects that path and passes. It does
  not rerun or alter the application evidence.

## Reproduce and limits

The local prerequisite is the verified reviewer base image identified by
`run.py`; this is not a new clean-machine release bundle. The launcher builds
an isolated tool image, retrieves the pinned public source, and runs the kernel
containers with networking disabled. Use fresh output directories:

```sh
python3 experiments/at24_full_application/run.py \
  --output build/at24-full-application-new
python3 experiments/at24_full_application/verify.py \
  --experiment build/at24-full-application-new \
  --output build/at24-full-application-audit-new
```

This first gate uses a small normal public-API application, not the upstream
four-test EEPROM suite. The peripheral callback is restricted to this pinned
single-byte workload; it is not a general I2C conformance implementation.
Programming readiness is an absolute model deadline, applied lazily on the
next transfer. The old delayed case has no subsequent read, so no autonomous
physical completion event was observed or claimed.

Native POSIX executes instructions in zero simulated time except at explicit
timing primitives. The deliberate load is a real kernel scheduling scenario,
not a measurement of likely MCU timing. This gate has no ASIC pins, target CPU
cycle model, controller electrical behavior or physical hardware. It proves
the full-application baseline is feasible; a reusable integration and an ASIC
bridge remain separate proposed work. The chip remains unchanged.
