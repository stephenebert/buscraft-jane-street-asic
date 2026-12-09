# Provisional RP2040 fixture host

This is a local C controller for the FPGA prototype's loader and preloaded SWD
routines. Board selection is provisional. Native tests do not establish measured
latency, electrical compatibility, successful STM32 debug access or the claimed
I2C breakpoint on physical boards. Nothing here flashes a board automatically.

The host also supplies the fixture's one-byte I2C peripheral using its hardware
I2C1 block. The intended setup is one RP2040 Pico, one FPGA board with a 20 MHz
core clock, and the separately programmed STM32F103C8 fixture in `../target`.
This avoids a fourth controller. The Pico never directly drives SWD: every debug
bit goes through the FPGA's writable program and four protocol pins.

## Provisional wiring

| Pico GPIO | Function |
| --- | --- |
| 0 through 7 | FPGA `ui[0]` through `ui[7]`, loader byte |
| 8 | FPGA `uio[0]`, request toggle |
| 9, 10 | FPGA `uio[1]`, `uio[2]`, command low/high bits |
| 11 | FPGA `uio[3]`, acknowledge |
| 12 through 19 | FPGA `uo[0]` through `uo[7]`, readback/status |
| 20 | FPGA active-low reset, not STM32 reset |
| 21 | STM32 PA0 trigger, idle low |
| 22 | STM32 PA1 application-completion indication |
| 26 | I2C1 SDA, shared with FPGA P0 and STM32 PB7 |
| 27 | I2C1 SCL, shared with FPGA P1 and STM32 PB6 |
| 25 | Pico onboard result LED |

FPGA P2 connects to STM32 PA13/SWDIO and P3 to PA14/SWCLK. FPGA enable is
tied high. The FPGA board supplies the core clock. All boards need a common
ground and compatible I/O voltage. Use external I2C pullups sized for the actual
bus; the host disables its weak internal pulls. Provide an external pulldown on
FPGA reset so it stays asserted while the Pico is unpowered or resetting.
Confirm the selected FPGA board's pins and voltage before wiring. No actual
board pin locations are implied by the logical FPGA names above.

## Program and transaction

The build runs `generate_program.py`, imports the shared assembler, and generates
57 words for address `0x42`, one payload byte, and LIMIT `4095`. The generated
header includes labels and the assembler source SHA256. At exactly 20 MHz the
engine watchdog expires after 52.416 ms. Its initial countdown covers prearm;
entering the monitor reloads it for the transaction. Host updates never reload
the watchdog.

1. Reset the FPGA and load all 57 words using the acknowledged loader.
2. START into bootstrap PAUSE. Select SWD using the SWJ `0xE79E` sequence,
   line reset, read DP identity, clear sticky errors and request debug power.
3. Select AP0 and CSW `0x23000002` for 32-bit, no-increment memory accesses.
   Check medium-density STM32 device ID `0x410`, confirm the CPU is running,
   require idle witness phase 1, and leave TAR pointing at DHCSR.
4. Resume the monitor. After a local five-microsecond arming delay, pulse PA0
   for ten microseconds. The target starts its hardware I2C write of `0xA5`.
5. Wait for the engine's boundary PAUSE. Halt the CPU through SWD, poll S_HALT,
   and read the phase word at `0x20000000`. Correct firmware should report 2.
6. Write the resume request, poll until S_HALT clears, then call `release_hold`.
   Wait for PA1, STOP on the loader, and independently require I2C1 STOP_DET and
   exactly one received `0xA5` byte before declaring transport success.

The target's deliberately faulty build reports phase 3 after TXE rather than
waiting for the byte's ACK and STOP. A phase mismatch or early PA1 is recorded
as application evidence. It does not skip resume or strand a confirmed halt.
PA1 by itself never proves the bus completed: the Pico checks actual peripheral
STOP detection and its received byte. The independent STOP check occurs after
SCL is released and does not extend the held transaction.

DP identity comparison ignores the version nibble and expects low 28 bits
`0x0BA01477`. That is an explicit profile assumption pending board verification.
DBGMCU DEV_ID `0x410` is a medium-density profile check, not authentication of
the manufacturer. This is AP0-only SWD with default one-cycle turnaround and
overrun detection disabled, not a universal probe or a flash programmer.

## Deadlines and failure

The GPIO transport holds command/data stable for one microsecond before toggling
request, waits up to 100 us for matching ACK, then holds them for another
microsecond. Each helper has a 500 us PAUSE deadline. Prearm and the monitored
transaction each have a separate 40 ms host budget. Boundary arrival and target
completion also have five-millisecond deadlines. SWD WAIT retries are limited to
three, and power/halt/resume status polls to eight.

No Python, USB round trip, terminal input, logging or allocation is in the armed
path. Interrupts are disabled from START through final STOP collection, and
time comes from the RP2040 hardware timer. I2C1 runs as a fixed write-only slave
with IRQs masked: its hardware ACKs the byte and stores it in RX FIFO, which the
host drains after STOP. One byte fits without interrupt service. General reads,
multi-byte service, arbitrary bus traffic and concurrent host work are unsupported.

These are implemented deadlines, not a measured worst-case execution proof.
Measure GPIO and protocol traces on the selected boards before calling the
40 ms budget validated. The native clean fixture uses 2,289 loader commands and
33 SWD transfers; its 6,897 simulated microseconds only reflect the fake HAL's
chosen delays, not Pico instruction, flash, pad or target timing.

Any transport, identity, parity or deadline error asserts FPGA reset immediately
and stops. That releases the emulator's outputs, but a target whose halt request
may have executed can remain halted. Normal `release_hold` only follows confirmed
resume; emergency reset and the hardware watchdog cannot guarantee CPU recovery.
There is no automatic retry. Inspect the reported `maybe_halted` flag and recover
the STM32 with a separate probe/reset before restarting the whole fixture. The
FPGA watchdog requires its core clock; host reset provides a separate release
path while the Pico is executing. No failure path claims transaction rollback.

## Build and tests

Native transport and debug-protocol checks:

```sh
make -C demo/host test
```

The C fake HAL checks byte stability around ACK, lost/desynchronized ACK,
engine/loader errors, helper and global deadlines, actual assembled-word loading,
SWJ selection bits, SWD request/parity/turnaround framing, posted AP reads, bounded
WAIT/FAULT handling, bad parity, and both successful and failed halt/resume paths.
It also checks that early application completion still resumes and releases, and
that a failed resume never calls the normal release routine. This is a small
transport/endpoint model, not FPGA RTL, RP2040 hardware or STM32 simulation.

With the official Pico SDK and Arm GNU toolchain installed:

```sh
cmake -S demo/host -B demo/host/build-pico \
  -DPICO_SDK_PATH=/absolute/path/to/pico-sdk -DPICO_BOARD=pico
cmake --build demo/host/build-pico --parallel 2
```

The SDK's TinyUSB submodule is needed for status logging. UART stdio is disabled
because the fixture uses those GPIOs. The resulting `protocol_demo_host.uf2` is
a build artifact only. Provision the target separately and review board wiring
before any manual flashing or execution. Reset both fixtures for each run.

## Primary references

- [Pico SDK hardware GPIO, timer and I2C APIs](https://www.raspberrypi.com/documentation/pico-sdk/hardware.html)
  define the local GPIO and nonblocking peripheral interfaces.
- [Pinned SDK I2C implementation](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_i2c/i2c.c)
  configures slave mode. The one-byte FIFO fixture avoids an ISR callback.
- [Arm Debug Interface Architecture Specification, IHI 0031](https://developer.arm.com/documentation/ihi0031/latest/)
  is the SWD/DP/AP protocol reference. Existing `tools/protocol_host.py` supplies
  the repository's independently tested simulator orchestration reference.
- [ST RM0008](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)
  section 31.6.1 documents DBGMCU_IDCODE and medium-density DEV_ID `0x410`.
