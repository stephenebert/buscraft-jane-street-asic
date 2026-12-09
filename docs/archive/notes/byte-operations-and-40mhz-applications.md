# Byte operations and the remaining 40 MHz applications

**Current status:** this circuit is now selected by the normal ASIC build.
The [hardware contract](../../current-hardware.md) and [release guide](../../current-release.md)
describe its adoption. The candidate and unchanged-release wording below
records the source state when this study ran; its original results remain
separate from the later release checks. The controller still defaults to 20 MHz.

The candidate now has public assembler support and matched application checks
at 20 and 40 MHz. The released circuit and its 20 MHz default are unchanged.
This is an experimental branch result, not a replacement release.

The later [recovering checksum experiment](checksum-spi-recovery.md) combines
computed replies and interrupted-transaction recovery in one firmware image,
with concurrent UART. Its observations are separate from the runs below.

## Writing firmware

`Assembler("flex-v3", instruction_set="byte-ops-v1")` enables accumulator
load, RX XOR/addition, left/right CRC steps and accumulator transfers to TX or
RX. Without that explicit instruction-set selection, the existing profiles
reject these words. The routing profile alone does not establish which circuit
is connected.

The [assembler and upload example](../../../experiments/hardware_extension/README.md#assemble-and-upload)
uses `upload_program` to check the final image and its declared target before
touching the transport. It replaces only the selected engine and does not start
execution. Raw transport methods remain untyped. The chip has no capability or
instruction-memory readback, so target selection is still the caller's
responsibility.

The timeout checker also requires the byte ISA explicitly and gives its report
a different schema. Existing certificate consumers cannot mistake a candidate
report for frozen-hardware evidence. The new operations each take one cycle;
clock selection remains separate from the instruction set.

All 765 checksum firmware images match their previous raw encodings. Default
program generators across the three existing profiles and six directed default
timeout certificates are unchanged. The new image builder runs from captured
assembler sources rather than importing live workspace modules.

## What ran

| Path | Fresh result | Timing contract |
| --- | --- | --- |
| Byte operations | 7,428 core cases at an observed 25 ns; 45 checksum/CRC application cases in RTL and 45 on the retained routed netlist. Response and UART traces match exactly, with 582 decoded UART frames in each application run. | SPI 625 kHz; UART 312,500 baud. |
| MAX31855 Linux | 30 boots covering direct reads, raw buffers, scale, fault labels, malformed frames, recovery and read/cleanup paths. 244 SPI reads, 7,808 sampled bits and 1,034 concurrent UART frames. | SPI 156.25 kHz; UART 156,250 baud; watchdog 819.2 us. |
| Linux recovery | Ten boots and ten isolated UART references. Eight positive applications pass; two deliberate stale-payload retries are correctly rejected despite successful transport calls. | I2C half-period 5 us; UART 156,250 baud; operation deadline 16 ms. |
| SPI recovery | 2,304 transaction cases, including all command bytes, aborts, selected-clock stalls and rearm. Both engines and two 40 MHz phases are exercised; broken CS polling is rejected. | SPI 312.5 kHz; UART 156,250 baud; watchdog 3.2768 ms. |
| JTAG | All 16 initial TAP states on both engines at 40 MHz, plus 20 MHz controls. Four insufficient-reset cases fail as intended; each busy UART trace matches its isolated reference. | TCK high 200/250 ns and steady low 450 ns; UART 312,500 baud. |

The last four paths use actual 25/50 ns clock observations spanning their
complete captured intervals. The routed checksum replay binds the fixture and
compiler clock override; its separate RTL run includes an edge monitor. It uses
functional cells without SDF. The 90 SPI/JTAG simulations include isolated
references and deliberate failures, not 90 distinct positive applications.

For each migrated application, firmware waits and watchdog counts preserve the
external time contract. Recovery LIMIT changes from 1250 to 2500 to retain
16 ms. Its UART changes from 128 to 256 cycles per bit. The MAX31855 watchdog
changes from 64 to 128 units and expires at 819,363 ns and 819,301 ns in the
separate stalled-clock probes. Whole-session throughput need not be identical:
loader activity and inter-frame instruction overhead can still change.

The MAX31855 comparison uses frozen RTL at 20 MHz and candidate RTL at 40 MHz.
Recovery, SPI and JTAG use candidate RTL at both clocks. None of these comparisons
is a measurement of a physical board's maximum rate.

## Problems caught during this work

The cached sensor display executable predated later command-line and cleanup
fixes. The new run compiled the current application, guests and read wrapper
afresh and checked the bytes booted by Linux. Kernel and helper dependencies
remain pinned cached inputs, not a fresh dependency rebuild.

Independent review found that two new evidence checkers could accept incomplete
inventories: an empty recovery case list, and a truncated sensor firmware-image
list. Their actual execution data was complete. The tightened observers check
exact case/image inventories and file identities, then re-audit the unchanged
observations. The earlier false-pass probes and execution snapshots remain
available. A passing simulation alone would not have caught these checker gaps.

## Repeat the checks

The application guides give exact entry commands and dependency requirements:

- [Sensor driver and buffered application](../../../experiments/max31855_clock40/README.md)
- [Stalled-host Linux recovery](../../../experiments/clock40_recovery/README.md)
- [SPI recovery and JTAG](../../../experiments/clock40_protocol_paths/README.md)
- [Byte-operation RTL and routed replay](../../../experiments/hardware_extension/README.md)

Run the local software collection, which includes the new migration guards,
with a fresh output directory:

```sh
python3 -B tools/hosted_candidate_smoke.py software \
  --output build/byte-and-clock-software-fresh
```

This command runs locally. It does not enable Actions or dispatch a hosted job.
The expanded collection passed all 166 tests without skips or errors, preserving
the original 123 test identities and adding 43. It checks the source hashes
before and after execution, including files read by subprocesses.
Full Linux execution also needs the qualified local runtime and kernel packets;
a fresh clone alone does not contain them. The
[result record](../../../results/byte_ops_clock40_applications_20261029.json) identifies
the sources, key receipts and local evidence manifests. Raw observations remain
in ignored local build directories, not a published release asset.

## What remains separate

The earlier [controller and MCP GPIO migration](../../clock-profile-40mhz-results.md)
and [physical timing study](../../hardware-margin-40mhz.md) retain their own evidence.
This work changes no RTL, pin allocation or instruction-store capacity and adds
no new placement/routing result. Older timing interpreters still reject byte
operations they cannot model; the new assembler and timeout checker do not
silently extend those interpreters.

Linux uses virtual chip time, which stops during guest and IPC waits. The sensor
fixture reloads replies between complete transfers, and JTAG uses one synthetic
TAP. There are no SDF application delays, board or silicon measurements. These results support continued candidate
evaluation; they do not qualify a physical 40 MHz product or promote it to main.
