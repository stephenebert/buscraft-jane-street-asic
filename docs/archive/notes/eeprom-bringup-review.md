# EEPROM preparation before purchase: result

September 27, 2026. **Local software preparation passes. No hardware has been
purchased, programmed or measured.** Source
`ac7747af98e10267900aa5e9f90985f457c4efda` completes the collection,
measurement, evaluation and harness work left by the
[earlier Pico milestone](eeprom-pico-preparation-review.md). The
[machine-readable record](../../../results/eeprom_bringup_preparation.json) binds
sources, tools, binaries, reports and the prepared evidence archive.

The remaining purchase gate is concrete: confirm an offered ULX3S's revision,
FPGA part and soldered headers, then finalize its connector arrangement and
delivered cost. The [purchase brief](eeprom-purchase-brief.md) contains the
exact confirmation request. No seller was contacted and no compatible
assembled v3.1.7 offer was established by the documented source review.
Software cannot establish what a seller will ship.

## Completed evidence

| Check | Result and scope |
| --- | --- |
| Wiring | 14 checks: reference mapping and 13 unsafe mutations; all 24 FPGA contacts, both header conventions, Pico physical pins, directions and power nets |
| Measurement decoder | 12 synthetic fixtures; finite capture, framing, CRC, loss, profile and signal decoding |
| Collector | 43 tests, none skipped; fragmented binary streams, failures, query/arm order, terminal records and real pyserial over three owned local OS pseudo-terminals |
| Trial evaluator | Seven constructed positive cases and 18 rejection controls; wire bytes/ACKs, event consistency, clock ratios, service windows and completion |
| Case packaging | 20 synthetic artifact acceptance/refusal tests; subsequent packaging of all seven cases from the actual final firmware |
| Firmware | Eleven cross-built ELF/BIN/UF2 sets and link maps; all 44 artifact hashes verified during case packaging |
| Notices | Twelve notice files cover all 33 firmware artifacts; every four-image case kit includes the complete notice directory |
| Preservation | All 124 frozen files unchanged, including ASIC/FPGA sources, original Pico work, previous results and five unrelated I2C files |

The five test groups total **114 passing checks**. They exercise software with
constructed data; they do not simulate RP2040 instructions or establish USB,
PIO/DMA or electrical behavior on a board. Earlier native model/RTL evidence
remains attached to its original source and reports. The reused model,
transport and 58-word program are byte-identical to those earlier inputs.

The final build uses Pico SDK
`079c6f39023649b154152db30f1d781e884879bc`, pinned TinyUSB, Arm GNU
14.3.Rel1 and CMake 3.30.5. The new eight-channel recorder has 42,756 bytes of
ELF text and 163,360 bytes of static BSS. Ordinary host images have
55,380 bytes of text and 86,552 bytes of BSS; the stopped-host variant has
55,420 bytes of text. Data is zero. These are linker section sizes, not stack
high-water measurements. All targets fit the declared static-memory gate.

## What is ready to run later

The [implementation instructions](../../../demo/eeprom-bringup/README.md) provide
build, bundle, calibration, collection and evaluation commands. All seven
ready-made local kits are in `build/eeprom-bringup-kits-01`: paired instant,
paired busy, fixed instant, fixed busy, busy without retry, stale choice and
stopped host. Each contains labeled HOST, CONTROLLER, RECORDER and separate
HOST-CALIBRATION UF2 files, hashes and notices. Fill a **copy** of the supplied
flash-receipt template so the kit's original recorded bytes remain intact.
A receipt records operator observations; it cannot authenticate running firmware.

The [wiring guide](../peripherals/eeprom-wiring-guide.md) supplies the full net/contact tables,
diagrams and inspection order. Stock FPGA flash firmware is outside our reset
control: keep the signal harness isolated until the verified SRAM image is
loaded, including after every FPGA power cycle. Isolate before a Pico loses
USB power or is reprogrammed. Final physical connector orientation, accessible
isolation and rail measurements still require the actual assembly.

The input-only recorder samples SDA, SCL, trigger, the divided FPGA clock,
controller DONE, host request, ACK and reset at nominal 10 Msps for 16 ms.
The separate host-probe image observes GP28 at nominal 20 Msps for 1.6 ms;
it holds command/request/trigger low and reasserts reset afterward. Neither
profile emits protocol stimulus. The assembled measurement PIO has only
WAIT, IN, counter JMP and IRQ WAIT instructions and terminates after a fixed
sample count. This is static inspection, not physical capture validation.

The collector opens only explicitly supplied ports. It queries each identity
before arming recorder, controller and finally host, then preserves raw bytes
and failures without automatic retries. `collected` verifies acquisition and
framing. A separate `passed_trace_checks` verdict compares the observed wire
trace against controller results, the complete host event log and host probe.
Both retain the limits of their provenance; synthetic fixtures never become
physical success records.

## Problems caught before hardware

Exploratory evaluator runs accepted five inconsistent records: a duplicate
master-ACK event, a wrong granted value, a grant logged after launch, a fabricated
read in a fault case and the wrong pending wire address. The final evaluator
rejects all five, alongside the other controls. The failed `dev01` and `dev02`
reports and raw fixtures are retained; the final suite is a separate run.
START/STOP events retain their captured timestamps even when dequeued later,
so validation checks the relevant causal ordering rather than assuming every
host event timestamp is globally increasing.

Source inspection of pyserial 3.5 also exposed a startup race: its port opening
asserts DTR before clearing the input buffer. A connection-triggered banner
could disappear. The new firmware waits for a literal nonarming `?` after all
ports are open. Tests cover that query before every arm and reject short or
failed query writes. This fix was included in the final eleven-image rebuild.

Final reports are under `build/eeprom-bringup-checks-01` and
`build/eeprom-bringup-build-01`; verified case kits are under
`build/eeprom-bringup-kits-01`. The local ZIP contains a committed source tar,
these binaries/notices, test evidence and the earlier failed evaluator fixtures.
It excludes toolchains, vendor documents and unrelated uncommitted work.
Its external SHA-256 and verified member inventory are in the result record.

## What could still fail

The [preparation plan](../peripherals/eeprom-bringup-plan.md) fixes the physical checks before
measurement. After board inspection and isolated setup, run all seven cases
ten times into fresh directories, retaining every failure. A clock-ratio,
ACK/service, byte, freshness, release or completion mismatch stops acceptance.
The stopped-host control must release the bus before late software cleanup;
the stale-choice control must never launch its expired reply.

The FPGA probe supplies a relative time reference, not an externally calibrated
second. The 5 us plus 0.1% timeline allowance and 200 us launch guard remain
declared acceptance assumptions requiring measurement. Actual service includes
FIFO/DMA capture age, not only 0.8 us word packing. Sample zero follows trigger
WAIT; the trigger edge's missing prehistory cannot be recovered from that trace.
Digital samples do not certify analog rise times, metastability or worst-case
execution latency.

These images run the bounded SDK smoke controller. Porting the unchanged
historical Zephyr helper bodies is a later stage after physical smoke validation.
This milestone adds practical preparation to the existing EEPROM breakpoint;
it does not establish universal originality or predict competition selection.
