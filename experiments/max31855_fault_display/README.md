# Opt-in MAX31855 fault display

This specialized example interprets the complete four-byte buffered wire frame
before shifting away status bits. It retains raw hex in every displayed row,
prints OPEN_CIRCUIT / SHORT_TO_GND / SHORT_TO_VCC labels, and suppresses numeric
temperatures for faulty or malformed frames. The generic examples stay intact.
See [scope and reproduction](../../docs/max31855-fault-display.md).

The source-bound generated main derives from Linux's GPL-2.0-only
`tools/iio/iio_generic_buffer.c`, Copyright (c) 2008 Jonathan Cameron; it retains
those notices. The already scale-repaired helper is unchanged. The new header
and control probe are GPL-2.0-only; Python tooling is Apache-2.0.

`plan.json` is the literal acceptance contract, hashed before execution.
`build.py` constructs the separate executable; `controls.py` runs its compiled
synthetic decoder and metadata checks. `run.py` executes the original eight
Linux/RTL profiles. `audit.py` applies a separate sensor-aware display observer
while retaining original acquisition checks. `package.py` safely packages and
restores observations; executable bytes remain local.

Run the specialized utility with exclusive access to the device. It requires a
disabled buffer and, when selecting a trigger, an initially unbound trigger.
It disables its buffer before detaching its trigger on completion, setup/read
failure or a handled signal. Trigger-less mode leaves the existing binding
alone. Cleanup failures are reported as failures; an earlier capture error is
preserved. SIGKILL and process or machine failure cannot run this cleanup.

The compiled lifecycle tests in `test/test_max31855_cleanup.py` retain simulated
IIO state across process exits, then check immediate restart without fixture
cleanup. They cover failed writes after mutation, interruptions, preexisting
device state and cleanup failures. These are software adapter tests, not board
or Linux-kernel measurements.
