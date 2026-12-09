# Ordinary PIO transaction breakpoint

`experiments/transaction_breakpoint.pio` is an assembled, 30-instruction RP2040
PIO program. It recognizes one configured I2C write address, counts a configured
number of data bytes, and holds SCL low before the selected byte's ACK. A CPU
interrupt reports the hold. Clearing the interrupt flag releases SCL.

This establishes a small conventional implementation of the breakpoint trigger
and bus hold. It is not a complete debug probe, an arbitrary-traffic I2C monitor,
or a measured silicon result. The official assembler accepted the program;
assembly alone does not validate its bus behavior.

## Exact scope and interface

Arm while SDA and SCL are idle high. The next transaction must be a single,
uninterrupted, acknowledged write. The address is checked, including a zero R/W
bit. Address mismatch or an observed SDA fall with SCL already low raises IRQ1
and parks the machine. No subsequent transaction is accepted without rearming.

The code counts ACK clock pulses but does not check their SDA values. STOP,
repeated START, arbitration, malformed pulses, and premature termination are not
decoded. Such a sequence can leave the counter waiting and can cause a later
transaction to be misinterpreted. A controlled test fixture must exclude these
cases, or a separate guardian must cancel the arm before they can reach the
hold point. **There is no implemented guardian in these 30 instructions.** A
software poller without a demonstrated latency bound is not an adequate claim
of arbitrary-traffic protection.

Use two consecutive GPIOs, with SDA first and SCL second. GPIO0/GPIO1 are the
concrete example; the WAIT indices are relative to `IN_BASE`.

| Setting | Value |
|---|---|
| PIO block/state machine | PIO0, any one otherwise unowned SM |
| `IN_BASE` | SDA GPIO |
| `JMP_PIN` | SCL GPIO |
| `SET_BASE`, `SET_COUNT` | SCL GPIO, 1 |
| IN shift | Left, autopush off |
| OUT shift | Right, autopull off |
| FIFOs | Unjoined; one preloaded TX word, no RX traffic |
| Clock for the analysis | `clk_sys = 20 MHz`, SM divider exactly 1 |
| Input synchronizers | Enabled on both pins |
| SCL output value | Always zero |
| SCL output direction | Input until holding; output while holding |
| IRQ0 | Held; clear only when release is requested |
| IRQ1 | Rejected address/start observation |

For `1 <= N <= 2^24` and an ordinary seven-bit target address, enqueue:

```c
uint32_t config = ((N - 1u) << 8) | ((uint32_t)address << 1);
```

N counts data bytes after the address. N=1 holds after the eighth falling edge
of the first data byte, before that byte's ninth ACK clock. The address ACK and
earlier data ACKs occur normally. Neither the address byte nor ACK pulses count
as data bytes. The breakpoint does not sample or match data contents.

Before enabling the SM, validate the configuration, clear both IRQ flags and
FIFOs, set the SCL output latch to zero, set its direction to input, initialize
the PC at the program start, and queue the configuration. Initialize the GPIO
function and all SM pin mappings before the arm. No other SM may write SCL's
output value or direction. Use external pull-ups and a controller that honors
clock stretching.

IRQ0 deliberately remains asserted throughout the hold. A CPU handler should
mask that interrupt source while servicing it, not acknowledge it immediately.
After the inspection, `pio_interrupt_clear(pio0, 0)` is the release request.
Re-enable interrupt delivery only after the flag is clear. An ordinary
`WAIT 1 IRQ 0` in another SM also clears that flag, so it must not be used as a
notification receiver here. After release the program parks; rearm explicitly
only after the transaction has finished and the bus is idle.

## Trigger timing

The matched final byte follows this instruction path:

```text
PC22 WAIT 0 PIN1 -> PC23 JMP Y-- -> PC24 SET PINDIRS,1 -> PC25 IRQ WAIT0
```

The branch is not taken for the selected byte. The decision to hold has no CPU,
DMA, or FIFO dependency. The output latch stays zero, so direction assertion
only extends an existing low phase.

RP2040 has two input synchronizer stages plus an input mapping register stage,
and an output register stage. With a 50 ns system/SM period, budget a conservative
eight cycles, **400 ns**, from the physical final SCL fall to asserting the low
drive: input phase uncertainty and synchronization, WAIT recognition, the
counter branch and SET, and output propagation. This rounded budget includes
one additional observation cycle and excludes analog pad/board delay. It is an
analytical bound under the configured clock and clean-edge assumptions, not a
scope measurement or a bound on rare metastability resolution. The register
stages are described in [RP2040 datasheet sections 3.5.6.1 and
3.5.6.3](https://datasheets.raspberrypi.org/rp2040/rp2040_datasheet.pdf).

The independent literal-source interpreter in
`experiments/transaction_breakpoint.py` uses three input pipeline ticks and one
output tick. Its recorded digital-model result is **300 to 349 ns**, below that
conservative budget. `results/transaction_breakpoint.json` records 230 valid
phase/rate/address/count cases and 127 address rejects. It includes every
integer-nanosecond phase of a 50 ns core period for the minimum-low-time fixture.
A separate pin observer checks all bytes and ACKs; deliberately asserting hold
too early is detected. These are model checks, not RP2040 RTL or board tests.

Use the baseline at 400 kHz with the usual Fast-mode minima of 1.3 us low and
0.6 us high, with sufficient board margin and a total period of at least 2.5 us.
These limits are specified in [NXP UM10204 Table
11](https://www.nxp.com/docs/en/user-guide/UM10204.pdf). A fixture combining just
the two phase minima is an edge-timing stress case, not a compliant 400 kHz
period. The 400 ns budget fits within the
existing low interval; it does not introduce an extra falling edge. This file
does not claim 1 MHz support or waveform tolerance outside that envelope.
Notification follows the direction instruction by one SM instruction. CPU IRQ
service and target halt latency are separate and have no bound established
here. On IRQ clearance the direction-release instruction follows once the
stalled IRQ instruction completes. SCL rises only when every connected driver
releases it and the external pull-up charges the bus.

## SWD and resource accounting

Raspberry Pi's official debug probe supplies an ordinary PIO SWD shift engine.
The [pinned `probe.pio` source](https://github.com/raspberrypi/debugprobe/blob/3fff5b240ca8200c7ad538cb61c02dfc39bda831/src/probe.pio)
assembles to **11 instructions**. Its SWCLK period is four SM cycles, so a 20 MHz
SM gives 5 MHz SWCLK. Use a lower clock if the target requires it.

| Resource | Breakpoint | Official SWD shifter | Combined |
|---|---:|---:|---:|
| Instruction words occupied | 30 | 11 | 41 |
| Instruction storage occupied | 480 bits | 176 bits | 656 bits |
| State machines used | 1 | 1 | 2 |
| Physical X/Y/ISR/OSR registers | 4 x 32 bits | 4 x 32 bits | 256 bits |
| Physical TX/RX FIFOs | 8 x 32 bits | 8 x 32 bits | 512 bits |

The 41 instructions **do not fit in one shared 32-word PIO instruction memory**.
Place the breakpoint in PIO0 and the SWD engine in PIO1. This uses two of the
RP2040's eight SMs and 41 of its 64 physical instruction slots. Each used SM also
has its PC, shift counters, divider, pin mappings, control registers and stall
state. The table counts occupied resources, not an area estimate or a claim
that unused RP2040 machinery disappears. [SDK PIO hardware
API](https://www.raspberrypi.com/documentation/pico-sdk/hardware.html#hardware_pio)
documents the SM registers and FIFO resources.

PIO IRQ flags are local to their PIO block. A CPU bridges the breakpoint event
to PIO1's SWD TX FIFO. It must prepare and check the SWD protocol: requests,
turnaround, ACK/WAIT/FAULT, parity, AP/DP state, halt request, and halted-status
confirmation. The 11-word program is a shift engine, not this packet/control
layer. CPU firmware, RAM, and any queue/DMA resources remain part of the
baseline. There is no complete combined firmware build in this experiment.

Keep the bus held until target halt is confirmed or the operation fails. Merely
sending a halt write does not prove the target has stopped, and a halted CPU
does not necessarily stop its I2C peripheral or timeout counters. Resuming the
CPU and releasing the bus require a deliberate host policy.

## Failure handling

There is no PIO hold timeout: if the host disappears after IRQ0, the code holds
SCL indefinitely. A practical installation requires a bounded host hold deadline
and an independent watchdog or release circuit if host failure must be covered.
Those functions are additional resources and are not implemented by this file.

A concrete responsive-CPU policy is to mask the notification and start a
one-shot hardware-alarm callback in the IRQ handler, then perform SWD work in
ordinary thread/main-loop context. The alarm must remain able to preempt that
work. Configure, for example, a 1 ms hold deadline; expiration or an exhausted
SWD retry budget calls the cancellation path below. Successful inspection
cancels the alarm before the intentional IRQ-clear release. The handler must
not perform a blocking SWD sequence that prevents its timeout callback running.
This policy requires application firmware; only its required sequence is given
here.

Its release bound, measured from physical assertion, is the initial IRQ service
delay plus 1 ms plus timeout-callback service and output-disable delay. These
service delays need their own bound from CPU interrupt priorities and maximum
interrupt-masked intervals. Thus a responsive-CPU assumption is explicit; the
PIO program alone supplies no hard release deadline. A separately enabled,
whole-RP2040 watchdog can reset the probe after CPU failure, but that is a
slower, invasive recovery mechanism, not the normal release path or a verified
feature of this experiment.
Neither the PIO interpreter nor this assembly verifies execution of the CPU
alarm or GPIO override. Those are explicit integration assumptions.

The concrete software cancellation path is to force SCL output-enable off with
`gpio_set_oeover(scl, GPIO_OVERRIDE_LOW)`, then disable and reinitialize the SM.
Disabling the SM alone does not undo a previously asserted output direction.
Restore normal output-enable routing only after the SM direction is input.
The [SDK GPIO override definition](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_gpio/include/hardware/gpio.h)
defines this override as disabling the output. This cancellation sequence still
depends on executing CPU code; it is not an independent hardware failsafe.

## Reproduction and provenance

The official assembler source is pico-sdk commit
`079c6f39023649b154152db30f1d781e884879bc`. Its ordinary C++ sources were built
locally without modifying assembler logic. Downloaded SDK/debugprobe sources and
generated outputs are kept under `build/`, not copied into tracked source.

For a fresh tool build with CMake installed, check out that pico-sdk commit and
build `tools/pioasm` with `-DPIOASM_VERSION_STRING=2.3.1`; no ARM cross-compiler is
needed for this host utility. The local executable is at
`build/tools/pioasm-build/pioasm`. Download the linked, pinned `probe.pio` into
`build/transaction-breakpoint/official_probe.pio` before its assembly command.

```sh
build/tools/pioasm-build/pioasm -o c-sdk \
  experiments/transaction_breakpoint.pio \
  build/transaction-breakpoint/transaction_breakpoint.pio.h
build/tools/pioasm-build/pioasm -o c-sdk \
  build/transaction-breakpoint/official_probe.pio \
  build/transaction-breakpoint/official_probe.pio.h
python3 experiments/transaction_breakpoint.py
```

Both commands succeeded. The generated lengths are 30 and 11; the breakpoint
explicitly selects PIO version 0. Its SHA-256 is
`b1524fb0cef3050e9f7854af3725ce954210fa57c3c15b954a0a3c1cbd318e1b`.
The downloaded, pinned official `probe.pio` SHA-256 is
`faa13cfadb625816bdd785fcdc3d26dbbcf220528f85f765a6139d692e694cc4`.
Raspberry Pi's MIT license notice remains in the downloaded SWD source.

This result supports a narrow comparison: a configured byte-boundary trigger,
open-drain hold and CPU-directed SWD inspection can use ordinary PIO resources.
It does not establish safe handling of every I2C frame, a bounded SWD halt time,
or a complete production debugger.
