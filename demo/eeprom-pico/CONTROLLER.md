# Pico EEPROM smoke controller

`controller_main.c` is a one-shot hardware-I2C wiring and transaction smoke
test for an RP2040 Pico H. It is **not the historical Zephyr EEPROM driver**,
does not reproduce the published retry defect, and does not establish physical
success merely by compiling. Its result must be checked against a passive bus
capture and the local model host's recorded case.

## Build interface

Use Pico SDK commit `079c6f39023649b154152db30f1d781e884879bc`, available locally
under `build/tools/pico-sdk-pioasm`, and `PICO_BOARD=pico`. The CMake owner should
link `pico_stdlib`, `hardware_i2c`, `hardware_sync`, and `hardware_clocks`, enable
USB stdio, disable UART stdio, and compile as C11 with warnings enabled. The
controller sets and checks a 120 MHz system clock before USB initialization.

Build two separately named UF2 variants from this same source:

| Compile definition | Behavior |
| --- | --- |
| `EEPROM_CONTROLLER_RETRY=0` (default) | One random-read attempt after the explicit 100-microsecond fixture guard |
| `EEPROM_CONTROLLER_RETRY=1` | After the specific first pointer-write error described below, wait 5,000 microseconds and make exactly one more random-read attempt |

The mode is printed before arming and in the result. There is no runtime mode
selection, background retry, RTOS scheduling shim, or USB-driven transaction.
The build scripts, UF2 build validation and flashing instructions are maintained
separately; this document does not assert that a physical run has occurred.

## Connections and arming

| Pico signal | Role |
| --- | --- |
| GP2, physical pin 4 | Trigger input from local host GP21; weak internal pull-down |
| GP3, physical pin 5 | DONE output to local host GP22; low initially, high after completion or abort |
| GP4, physical pin 6 | I2C0 SDA to FPGA P0 and passive recorder |
| GP5, physical pin 7 | I2C0 SCL to FPGA P1 and passive recorder |
| GND | Common ground with host, recorder and FPGA |

Use 3.3 V logic and one external pull-up on each bus line to the designated
3.3 V rail; 4.7 kΩ is the initial short-wire value in the hardware plan. Internal
SDA/SCL pulls are disabled. Do not connect USB 5 V to GPIO, join separate 3.3 V
regulator outputs, or drive an unpowered board. The hardware plan and inspected
board profile govern the actual FPGA connector positions.

1. Connect the USB serial terminal while unarmed. The controller prints its
   configuration and waits for the literal character `a`.
2. Prepare the local host and recorder before sending `a`. The controller
   initializes I2C, prints `READY`, and flushes that message. Keep GP2 low until
   the controller is ready and the local host has loaded and launched the
   frontend, then let the local host raise it. A high level that
   is already present is not accepted until a low level has been observed.
3. The controller polls for that rising transition for at most 30 seconds.
   It disables interrupts throughout the armed wait and transaction; USB may
   stop responding during that interval. It does not launch core 1. There are
   no USB, logging, network, or interrupt-driven sleep calls in this region.
4. On every terminal path, including trigger timeout, it switches its own
   SDA/SCL pads to inputs, resets the I2C peripheral, raises DONE, restores
   interrupts and prints one JSON result. DONE means **finished**, not passed.
   Reset the Pico and arm again for another trial; the program does not repeat.

The case clock starts when the trigger is detected, independently of the
30-second arm timeout. It writes `[0x03, 0xca]` to seven-bit address `0x50`
with STOP. It waits an explicit **100-microsecond fixture guard** before writing
the one-byte pointer `0x03` with `nostop=true`,
then, only if that succeeds, reads one byte with STOP. The receive buffer starts
at `0x35`, so its initial value is visible when no successful read occurred.

The 58-word frontend needs the local host to finish STOP handling and re-arm
before a new transfer. The guard gives that bounded preparation time; its actual
duration is reported as `program_to_read_gap_us`. The 5 ms optional retry wait
also provides this separation after a NACK. The first 100-microsecond gap is
shorter than the model's declared 2 ms busy interval. The host must actually
meet that preparation bound, and the capture must confirm that the first read
remains inside the busy interval. This is a declared smoke-fixture scheduling
choice. It is not a change to the historical helpers, whose future hardware
shim and handoff need a separate review.

## Failure semantics and bounds

All bus operations share **one absolute 9,000-microsecond deadline** from the
trigger. The remaining 1,000 microseconds of a 10,000-microsecond case budget is
reserved for releasing the pads and recording DONE. The 5,000-microsecond retry
delay uses the hardware timer and is admitted only if it fits inside the same
deadline. A new SDK timeout is not granted to each call. The output records
actual elapsed times and `case_budget_ok`; the deadline and cleanup margin are
software design bounds, not a substitute for measuring the physical trace.

The pinned SDK implementation was inspected directly:

- Its [write helper](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_i2c/i2c.c#L133-L248)
  waits for STOP after a hardware abort. Address NACK maps to
  `PICO_ERROR_GENERIC` (`-1`); timeout maps to `PICO_ERROR_TIMEOUT` (`-2`);
  data NACK can return a short byte count. A generic error is compatible with
  busy NACK, but also with other failures. Only an independent wire trace and
  the selected model can establish which one occurred.
- That write helper stores `nostop` into `restart_on_next` even after an abort.
  The retry variant accepts only a first pointer-write return of exactly
  `PICO_ERROR_GENERIC`, after the original two-byte program write succeeded.
  It waits 5 ms, checks that SDA/SCL and controller activity are idle, clears
  that stale software restart flag and performs one fresh random read. It does
  not retry timeouts, partial writes, failed reads or the original program write.
- The [read helper](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_i2c/i2c.c#L270-L351)
  contains a TX-FIFO-space loop without a timeout. This controller checks that
  space exists before its one-byte read, while interrupts are disabled and no
  other core or DMA user can add commands. It never uses this path for an
  arbitrary-length read. The helper returns when receive data is available;
  the controller separately waits for STOP using the same absolute deadline.
- The [single-timeout implementation](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/common/pico_time/timeout_helper.c#L9-L17)
  compares against the supplied absolute deadline. No per-byte timeout renewal
  is used here. A timeout does not prove that the hardware emitted STOP, so
  the final pad release is explicit; no bus-clear clocks are generated.

The reported `*_ret` fields are the SDK's actual return values when the matching
`*_called` flag is 1. When that flag is 0, the initialized numeric field is not
a call result. `attempts` counts attempted random-read sequences; a failed
pointer write has `read_called=0`. `byte` is meaningful as received data only
when `read_called=1` and `read_ret=1`. All per-operation times are microseconds
relative to `case_start_us`. `released_levels_sda_bit0_scl_bit1` samples the
bus after **our** pad release; another board can still hold a line low.

## First physical acceptance checks

The current recorder captures SDA/SCL after GP2 trigger; it does not capture
GP2 or GP3 as sample channels. To validate DONE and absolute trigger timing,
add a reviewed capture profile or a separate instrument that records GP2, GP3,
SDA and SCL together. For the instant-ready model, expect
the program write and first read to succeed, returning `0xca`. For the
timed model, immediate-only mode should record the first pointer-write NACK
without issuing a read phase. Retry mode should record the same first failure,
a measured delay of at least 5 ms, and one fresh random read returning `0xca`.
Confirm repeated START, final STOP, electrical release and the 10 ms case budget
from the capture as well as the software record. Missing ACK, stuck-low bus,
trigger timeout, short write, elapsed-budget failure or a mismatching byte are
failed/diagnostic outcomes, not a passing EEPROM demonstration.

The controller's `terminal_phase` describes its local endpoint, not a verdict
on originality, historical-driver behavior or the whole FPGA fixture. Preserve
the immediate failure even when the explicitly enabled retry succeeds.
