# One process, changing sensor frames

The earlier MAX31855 tests booted a new process for each constant frame.
This experiment checks a persistent buffered application across good, faulty,
malformed and recovered values. It also injects application read results into
the real utility, so retry and cleanup behavior are observed through Linux.
See [the results and replay instructions](../../docs/application-sensor-paths.md).

`plan.json` contains literal expected rows and exits, hashed before execution.
`run.py` derives a guest from the existing GPL-2.0-only Linux fixture and uses its
unchanged virtual SPI controller and pinned driver. `bridge.py` and `bridge_tb.v`
derive from the earlier MAX31855 fixture: the addition reloads engine zero
through its public loader between complete transfers. Engine one keeps UART
running. `read_injection.c` is a test-only GPL-2.0-only linker wrapper; it changes
one read result without replacing the application or kernel cleanup code.

`audit.py` imports no firmware generator or application decoder. It checks the
saved public pins against literal words and the application rows against the
frozen plan. `package.py` preserves sources, observations and license notices;
executables and initramfs bytes remain local.
