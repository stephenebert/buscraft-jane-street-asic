# Transaction breakpoint: SWD operation and wire-cost model

This is an executable Python model of one explicitly configured STM32F103C8,
Cortex-M3, ADIv5 SW-DP and AP0 AHB-AP profile. It does not communicate with an MCU,
execute its firmware, or establish a physical breakpoint latency. The purpose is
to replace a guessed debug delay with a reviewable sequence of requests, posted
operations, acknowledgements, data bits and SWCLK periods.

The independent bus experiment can hold I2C SCL at its chosen transaction boundary
while this modeled debugger requests a halt, confirms it, reads one known RAM word,
resumes the core, confirms resume, and then permits SCL release. CPU execution can
continue after the I2C trigger until the halt takes effect. This is not a precise
instruction breakpoint or an atomic system snapshot.

## Run and integration API

```sh
python3 experiments/transaction_breakpoint_swd.py
python3 experiments/transaction_breakpoint_swd.py --trace
python3 experiments/transaction_breakpoint_swd.py --self-test
```

```python
from experiments.transaction_breakpoint_swd import run_session

result = run_session(swclk_hz=1_000_000, deadline_cycles=5000)
hold_seconds = result["hold"]["seconds"]
halt_write_seconds = result["halt_write_complete_cycle"] / result["swclk_hz"]
```

`trace` contains every transfer and line sequence. Transfer records include the
request header, ACK, data, attempt number, absolute and phase-relative clock
positions, and ordered `segments`. Each segment lists its bit values in actual
wire order and its driver (`host`, `target`, or `neither`). A `None` turnaround
value is an undriven interval, not a driven zero. `cycles` means complete SWCLK
periods; `edges` counts both falling and rising transitions, twice the period count.

The target model receives the decoded request fields directly. Emitting correct
wire bits does not independently prove a physical MCU would decode them. An
independent trace decoder is an appropriate additional check, not a substitute
for testing on an MCU.

## Explicit target and timing assumptions

- The selected target has an ADIv5 SW-DP, an accessible AP0 AHB-AP, active clocks,
  and unlocked debug access. The fixture IDCODE is `0x1BA01477`; this is a declared
  model value, not device discovery or identification of attached hardware.
- There is one debugger. AP selection, CSW and TAR remain unchanged between
  prearming and the I2C trigger. The core initially runs with no active breakpoint,
  watchpoint, vector catch or interrupt masking configured by another debugger.
- The firmware supplies an immutable, aligned fixture word `0x51A7C0DE` at
  `0x20000000`. The model permits a configured word anywhere within the 20 KiB SRAM
  range. It does not load firmware or initialize that word through SWD.
- SWCLK is 1 MHz by default, with one turnaround period and one host-driven zero
  idle period after an OK transfer. `ORUNDETECT=0`; WAIT/FAULT transfers omit the
  data phase. Changing the SWCLK rate changes reported seconds, not model cycle
  latencies. It does not establish that an MCU supports the selected rate.
- The fixture acknowledges power-up 20 SWCLK periods after the request data
  completes. An AHB read or write completes after one period. Core halt takes 80
  periods after the DHCSR write reaches it; resume takes 20. These are configurable
  test assumptions, not measured or architectural worst-case bounds.
- An AP read starts at the end of its request ACK and returns the previous posted
  value on that SWD transfer. Its newly requested memory value becomes available
  through RDBUFF after the modeled AHB completion. A write cannot take effect
  before its 32 data bits and parity have arrived.
- The model includes no host USB latency, interpreter overhead, CPU service time,
  execution of STM32 instructions, peripheral progression, DMA, watchdog behavior,
  analog signaling, synchronization uncertainty, or instruction-at-halt guarantee.
  Halting a core alone does not freeze its peripherals or other bus masters.

ST lists the STM32F103C8 as a Cortex-M3 device with 20 KiB SRAM and SWD support.
[ST product information](https://www.st.com/en/microcontrollers-microprocessors/stm32f103c8)

## Exact request and direction encoding

Requests transmit `Start, APnDP, RnW, A2, A3, Parity, Stop, Park` in that order.
Start and Park are one, Stop is zero, and Parity is even over the four request
fields. The table encodes the first wire bit in bit zero of each byte.

| Operation | Header byte |
| --- | ---: |
| DP read IDCODE, address 0 | `A5` |
| DP write ABORT, address 0 | `81` |
| DP write CTRL/STAT, address 4 | `A9` |
| DP read CTRL/STAT, address 4 | `8D` |
| DP write SELECT, address 8 | `B1` |
| DP read RDBUFF, address C | `BD` |
| AP write CSW, address 0 | `A3` |
| AP write TAR, address 4 | `8B` |
| AP write DRW, address C | `BB` |
| AP read DRW, address C | `9F` |

For a read with ACK OK, direction and lengths are host request 8, undriven
turnaround 1, target ACK 3, target data 32 plus parity 1, undriven turnaround 1,
then host idle 1. For a write, the second turnaround precedes host data and parity.
Both cost 47 periods with the selected idle setting. Data and ACK are LSB first;
ACK values are OK=`001`, WAIT=`010`, FAULT=`100` when written in conventional
binary notation, so their wire sequences are `100`, `010`, `001` respectively.

A WAIT or FAULT costs 13 periods: request 8, turnaround 1, ACK 3, turnaround 1.
There is no data or extra idle clock in this mode. An invalid ACK uses the
CMSIS-DAP recovery backoff of 34 periods after the ACK, totaling 46. Read parity
failure consumes a complete OK-length transfer and invalidates the result. A bad
write parity bit still follows an OK request ACK; the modeled target discards the
write, sets WDATAERR, and returns FAULT on the subsequent completion barrier.

The wire framing follows Arm's pinned reference implementation, including the
distinct read/write turnarounds and WAIT/FAULT behavior.
[CMSIS-DAP SW_DP.c](https://github.com/ARM-software/CMSIS-DAP/blob/12636590eec66fae2d1bba4518749426ad5a4595/Firmware/Source/SW_DP.c)

## Prearm before the transaction trigger

The prearm sequence is counted separately and never hidden inside the hold:

1. Drive 51 high clocks, the 16-bit `0xE79E` JTAG-to-SWD selection sequence LSB
   first, another 51 high clocks, and 8 low idle clocks. Read IDCODE.
2. Write ABORT=`0x1E` to clear sticky status; SELECT=`0` chooses AP0 and bank zero.
3. Write CTRL/STAT=`0x50000000`, requesting debug and system power. Poll until
   both acknowledgement bits in mask `0xA0000000` are set. Power requests remain
   asserted during the session.
4. Set AP CSW=`0x23000002`: 32-bit word transfers, address increment disabled,
   declared Cortex-M AHB protection/master attributes. TAR is therefore stable
   across DRW accesses unless explicitly rewritten.
5. Write DHCSR=`0xA05F0001` through TAR and DRW, then read RDBUFF as an AP-write
   completion/error barrier. Confirm C_DEBUGEN is set and S_HALT is clear through
   an AP posted read followed by RDBUFF.
6. Set TAR=`0xE000EDF0` again, ready for the first halt write after the trigger.

The clean fixture uses 126 sequence clocks and 14 transfers, totaling 784 periods.
Two CTRL/STAT polls are required by the selected 20-period power-up latency.
Neither this count nor successful prearm proves that a real device remains
accessible when the later trigger occurs.

The connect, power and memory-access ordering is grounded in the pinned pyOCD
implementation. Its SWJ sequence is the legacy ADIv5 sequence appropriate to this
profile, rather than an ADIv5.2 dormant-state sequence.
[SWJ selection](https://github.com/pyocd/pyOCD/blob/d1974ffdd16369148ba678478fa85886282d09b1/pyocd/probe/swj.py),
[DP power-up](https://github.com/pyocd/pyOCD/blob/d1974ffdd16369148ba678478fa85886282d09b1/pyocd/coresight/dap.py),
[MEM-AP access](https://github.com/pyocd/pyOCD/blob/d1974ffdd16369148ba678478fa85886282d09b1/pyocd/coresight/ap.py).

## Hold-phase operation

| Operation | Clean transfers | End period from trigger |
| --- | ---: | ---: |
| DRW=`0xA05F0003`, requesting C_DEBUGEN and C_HALT, then RDBUFF barrier | 2 | 94 |
| TAR=DHCSR, AP DRW posted read, DP RDBUFF; require S_HALT=1 | 3 | 235 |
| TAR=known RAM word, AP DRW posted read, DP RDBUFF | 3 | 376 |
| TAR=DHCSR, DRW=`0xA05F0001`, RDBUFF barrier | 3 | 517 |
| TAR=DHCSR, AP DRW posted read, DP RDBUFF; require S_HALT=0 | 3 | 658 |

The first halt write's data and parity finish at period 46. In the selected
fixture, it reaches the core at period 47, the modeled core halts at 127, and the
controller confirms the halt only at 235. RAM is sampled at 295 and its returned
value is available to the controller at 376. Resume is confirmed at 658. These
distinct timestamps are exported, rather than treating write completion as halt
confirmation. The clean hold therefore costs 658 microseconds at the selected
1 MHz clock, excluding implementation overhead.

The first AP read data is deliberately discarded: the RAM AP read carries the
previous DHCSR result, not the new RAM value. The following DP RDBUFF read carries
the requested word. RDBUFF also completes outstanding AP writes and exposes
deferred errors. Arm's CMSIS-DAP implements these posted-read and write-check
operations in its transfer dispatcher.
[CMSIS-DAP DAP.c](https://github.com/ARM-software/CMSIS-DAP/blob/12636590eec66fae2d1bba4518749426ad5a4595/Firmware/Source/DAP.c)

DHCSR uses the `0xA05F` write key, C_HALT bit 1 and S_HALT bit 17. Resume preserves
C_DEBUGEN and clears C_HALT. The model does not use C_SNAPSTALL, reset, or a forced
stall release. These values and halt/resume operations agree with
[pyOCD Cortex-M](https://github.com/pyocd/pyOCD/blob/d1974ffdd16369148ba678478fa85886282d09b1/pyocd/coresight/cortex_m.py).

## Errors, bounded cleanup and release

Each transfer allows three retries after WAIT, four attempts total. Each poll
allows eight word reads. Defaults reserve 1,000 of the 5,000 hold periods for
cleanup. Before starting a transfer, the model checks that its longest possible
wire response fits the current budget. Success releases after resume confirmation.
Failure skips the snapshot or marks it failed, then makes one bounded cleanup
attempt: ABORT with sticky clears, DHCSR resume write, completion barrier and
S_HALT-clear polling. An invalid ACK additionally requires a line reset, idle
clocks and an IDCODE read before cleanup. Failures are never reported as successful
snapshots merely because cleanup worked.

If cleanup fails, release is requested anyway within the SWD wire-clock budget.
`cpu_may_remain_halted` then stays true. Releasing our SCL drive cannot prove CPU
resume, and cannot make SCL high if another participant still drives it low.
The CPU can even halt after release if the earlier request was accepted but its
effect was still pending. Recovery may require a separate debugger intervention.

The integrated bus model adds 150 ns between physical hold assertion and release
beyond that wire time: 50 ns to observe the IRQ and 100 ns to execute and propagate
release. A real deadline must also budget CPU notification, scheduling and
output-disable latency. The wire-clock budget alone is not a physical hold bound.

This is a bounded policy in a responsive executable model. A physical PIO `WAIT`
has no timeout by itself. A real implementation needs an independent timer and
output-enable override to enforce release; surviving a stopped host or executor
requires a separate watchdog mechanism. No such hardware is implemented here.

Fault scripts use exact labels from the trace, for example:

```python
run_session(faults={"hold.halt.write": ["WAIT", "WAIT"]})
run_session(faults={"hold.ram.result": ["PARITY"]})
run_session(faults={"hold.halt.write": ["WRITE_PARITY"]})
run_session(refuse_resume=True)
```

The self-check covers header constants, direction-dependent wire lengths, stale
posted data, normal completion, WAIT retries and exhaustion, FAULT, read and write
parity, invalid ACK recovery, refused power/halt/resume, a short deadline, and
slower core/AP completion. These are protocol/model checks, not observations of
STM32 silicon or a complete model of ADIv5 behavior.

All 14 directed scenarios assert their expected success/failure and error label.
With a 100-period AHB latency and the default three retries, prearm correctly fails
at the debug-enable write barrier and no I2C hold starts. The separate
`slow_ap_with_retries` case allows eight retries and succeeds: 940 prearm periods,
1,035 hold periods, and 29 WAIT responses during the hold. These outcomes expose
the retry/latency assumptions instead of assigning every AP access a fixed cost.
