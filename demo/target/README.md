# Provisional STM32F103 target

This firmware makes a physical I2C breakpoint observable in RAM and on a pin.
The provisional target is an STM32F103C8 with 64 KiB flash, 20 KiB SRAM and
3.3 V I/O. No board has been selected or tested. The firmware has been compiled
and linked, but has not been flashed or run on hardware.

The controller uses the actual I2C1 peripheral. A rising trigger starts one
write to 7-bit address `0x42`, data `0xA5`, followed by STOP. The default build
publishes completion only after BTF, bus idle and cleared STOP. The breakpoint
engine holds SCL after the data byte's eighth falling edge, before its ACK.
Reading phase 2 while held, then observing phase 3 and the completion marker
after release, is the intended experiment.

`faulty.bin` is a deliberately incorrect comparison build. It publishes
completion when TXE says the transmit buffer is empty, before BTF confirms the
byte transfer. A phase-3 read and early marker at the same pre-ACK breakpoint
would expose that mistake. This is an injected demonstration defect, not a
claim that we discovered a bug in an existing driver. Both builds still wait
for BTF and STOP and retain their failure limits.

## Build

Use Arm GNU Toolchain's `arm-none-eabi` tools and Python 3:

```sh
make -C demo/target CROSS=/absolute/toolchain/bin/arm-none-eabi-
```

Outputs in `demo/target/build/`:

| File | Purpose |
| --- | --- |
| `controller.elf`, `controller.bin` | Correct controller firmware |
| `faulty.elf`, `faulty.bin` | Deliberate TXE/completion mistake |
| `peer.elf`, `peer.bin` | Optional separate STM32F103 I2C receiver |
| `*.map` | Linker address and memory reports |

The build uses no vendor library or runtime library. `startup.S` initializes
RAM and vectors, and `stm32f103c8.ld` fixes the witness address. The build checks
the ELF's flash/RAM limits, 59-entry vector table, initial stack, Thumb reset
entry and witness symbol. Local Arm GNU 14.3.Rel1 builds passed with
`-Wall -Wextra -Werror`: controller 848 bytes, faulty 852 bytes and optional peer
728 bytes of flash; each uses 24 bytes of static SRAM. These are compile/link
checks, not functional hardware verification.

## Provisional connections

| STM32 signal | Connect to |
| --- | --- |
| PB7, I2C1 SDA | Engine P0 and I2C peer SDA |
| PB6, I2C1 SCL | Engine P1 and I2C peer SCL |
| PA13, SWDIO | Engine P2 |
| PA14, SWCLK | Engine P3 |
| PA0, trigger input | Local Pico host GPIO21 |
| PA1, completion output | Local Pico host GPIO22 and capture channel |
| GND | Common FPGA, host, peer and capture ground |

The Pico host's physical I2C1 target on GPIO26 SDA / GPIO27 SCL can supply the
ACK and receive `0xA5`; a fourth board is not required. `peer.bin` is an optional
alternative for a second STM32, not a second peer to enable at the same address.
Only one peer should acknowledge `0x42`.

Use the selected boards' 3.3 V interfaces and external SDA/SCL pull-ups. Verify
the FPGA bank voltage, pin mapping, pull-up values and measured rise times for
the actual boards. The firmware sets PB6/PB7 to alternate-function open-drain;
it never drives I2C high. Keep BOOT0 low for flash boot. Disconnect an external
SWD probe from the bus before the emulator becomes the SWD controller.

PA0 has an internal pull-down and must first be low, then high. It must return
low before another trigger can be accepted. PA1 is low at boot and at each
trigger, then stays high after reported completion until the next trigger.
The host should arm the monitor before pulsing PA0. Reset the target between
the initial correct/faulty comparison trials so the counters start at zero.

## RAM witness

All fields are volatile, aligned, little-endian 32-bit values. Snapshot these
through SWD while `S_HALT` is confirmed; do not substitute peripheral register
reads, which can have side effects.

| Address | Field | Meaning |
| --- | --- | --- |
| `0x20000000` | `phase` | 1 idle, 2 pending, 3 completed, high bit set on failure |
| `0x20000004` | `started` | Accepted trigger count |
| `0x20000008` | `completed` | Reported completion count |
| `0x2000000C` | `payload` | `0xA5` |
| `0x20000010` | `last_sr1` | Last saved I2C status 1 |
| `0x20000014` | `last_sr2` | Last saved I2C status 2 |

For the first correct transfer while held, expect `phase=2`, `started=1`,
`completed=0`, PA1 low. The deliberately faulty build should report `phase=3`,
`started=1`, `completed=1`, PA1 high before the missing ACK clock. These are
predictions to test on hardware, not recorded observations. After normal
release, independently capture ACK and STOP and verify the peer received one
`0xA5` byte. A high completion marker alone does not prove the transfer ended.

The code polls without interrupts, DMA, an RTOS or low-power entry. It uses
HSI directly at nominal 8 MHz, with I2C configured for nominal 100 kHz.
Every controller transfer wait permits at most 5,000,000 polling iterations.
That is a CPU progress bound, not a wall-clock deadline: it does not advance
while the CPU is halted. The engine's separately armed hardware watchdog
bounds its own hold while its clock continues running.

Failure phase is `0x80000000 | reason`. Reasons 1 through 6 mean busy before
START, SB, ADDR, BTF, busy after STOP, or STOP-clear timeout. Reason 9 is the
faulty build's TXE timeout. `0x10000 | (SR1 & 0xF00)` records bus/arbitration/
acknowledgment/overrun errors. Optional peer reasons 7 and 8 reject a read or
unexpected byte count/payload. Failure latches the witness, lowers PA1,
disables I2C and waits for reset. It does not claim to recover the external bus.

## Evidence and limits

The primary documents were checked for this profile:

- [ST RM0008](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf),
  sections 26.3 and 26.6: controller SCL stretching, status clearing and the
  CCR/TRISE configuration. Section 31.6 identifies medium-density devices with
  `DBGMCU_IDCODE & 0xFFF == 0x410`; this is a profile check, not authentication.
- [ST DS5319](https://www.st.com/resource/en/datasheet/stm32f103rb.pdf):
  memory sizes, HSI source and pin functions. Board wiring and oscillator
  tolerance still need measurement.
- [ST PM0056](https://www.st.com/resource/en/programming_manual/pm0056-stm32f10xxx20xxx21xxxl1xxxx-cortexm3-programming-manual-stmicroelectronics.pdf),
  vector table and memory-barrier descriptions: initial stack, Thumb exception
  entries and ordering before the GPIO marker.
- [ST ES096, revision 15](https://www.st.com/resource/en/errata_sheet/es096-stm32f101x8b-stm32f102x8b-and-stm32f103x8b-mediumdensity-device-limitations-stmicroelectronics.pdf),
  section 2.8: F1 I2C limitations. This demo avoids repeated START, controller
  receive and peer transmit. A stuck BUSY with physically high lines can be
  the analog-filter limitation in section 2.8.7. Its GPIO unlock workaround
  is not implemented; reset alone is not a guaranteed cure. Record that
  bring-up failure separately from breakpoint behavior.

The decisive unknown is whether the chosen real controller can acknowledge a
debug halt while its I2C transfer is stretched, and resume cleanly afterward.
Neither compilation nor the reference manual establishes that outcome for
this setup. Measure `S_HALT`, held SCL, RAM state, marker ordering, ACK/STOP and
the peer byte together. No physical result has been collected yet.
