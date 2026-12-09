# Running the board controller under MicroPython

The [October 17 implementation audit](archive/reviews/implementation-bug-review.md) adds five
software repairs and a fresh execution of this 13-case workload. All cases
pass under CPython and Unix MicroPython at 128 KiB and 256 KiB, with identical
public traces. Its final 128 KiB checkpoint has **35,840 bytes free** after
collection. The [audit result](../results/implementation_bug_review_20261017.json)
binds those sources and 448 passing software tests. This is separate from the
earlier repair and 36,224-byte measurement documented below; both records are
preserved. Neither snapshot is a peak-memory bound or a board measurement.

## Earlier runtime qualification

The earlier repaired controller passed 13 scenarios under a real MicroPython Unix runtime
with both 128 KiB and 256 KiB heaps, connected to the frozen Buscraft RTL.
The same scenarios pass under CPython, and all four recorded public traces
match byte for byte across the three runs and the earlier 256 KiB run.
The checks found two import errors and an avoidable allocation while rejecting
an oversized program. Both are repaired; the earlier failures remain archived.

## The repair

MicroPython rejected dictionary-display unpacking in two return values, in
`startup.py` and `loader.py`. Those modules could not be imported. Replacing
the unpacking with ordered `dict.update` calls preserves the receipt fields
and their merge order. No chip RTL, firmware program or physical constraint
changed. The failed import and original source snapshot are retained.

The existing startup regression passed all 14 cases after the repair; the five
profile-selection and controller-permission tests also passed.

## What executed

MicroPython v1.26.1 was built locally from official commit
`647c8b96cae7e202c7a020395b7cfe65e5b8ce04`. The unused FFI extension was disabled
because the local build image lacks its development headers. Source and
executable identities were checked independently.

The runtime executes the deployed startup, loader, routing and continuous-clock
controller modules. A small facade replaces the board SDK and sends operations
to the RTL's public pins. ACKs, route readback, events, sensor words and output
enables come from that RTL. The fixture assigns 250 ns to each API operation;
explicit waits advance the modeled 20 MHz clock continuously.

| Check | Observed result in each qualified runtime |
| --- | --- |
| Program loading and routing | Nine started images decoded from loader pins; 29 route commits and 292 route-entry readbacks checked. |
| MAX31855 application beside UART | Both normal and open-circuit words received correctly: 64 sampled bits and two complete UART frames during each SPI frame. |
| Delayed host | A timely event survives a late finish; a separate no-event delay advances at least 1.2 million core edges and expires the watchdog. |
| Controller failures | Wrong clock declaration, unloaded ARM, stuck ACK, invalid images and malformed requests are rejected. An ownership error releases controller drive while the peer keeps running. Transport failure shuts down the trial. |
| Timer wrap | Event detection and elapsed-time handling work across the injected modular timer wrap. |
| Independent observations | Thirteen checkpoint receipts match recorded responses; 132,768 continuous-clock intervals checked. Output-enable changes are recorded separately from data changes. |

All three runtime configurations passed all 13 scenarios. Their pin snapshots, bus stimulus,
event edges and output/output-enable traces are byte-identical. Malformed-JSON
parser wording differs between runtimes; the rejected requests and outcomes
agree. Eight auditor tests pass, including rejection of altered sensor data,
UART, output enable, clock continuity and checkpoint evidence.

## Repairing the 128 KiB failure

The retained traceback identifies `tuple(words)` while the test submits an
invalid 129-word program. The earlier description attributing this to receipt
hashing was incorrect: hashing had not begun. MicroPython's tuple constructor
grows a temporary pointer array to 256 entries for this input, requesting
2,048 bytes on the 64-bit Unix VM before the controller checks its 128-word
limit. That allocation failed late in the accumulated test workload.

The loader now rejects oversized lists and tuples before copying them. For
other iterables it consumes at most capacity plus one words, then rejects
oversized input. Validation finishes before pin I/O. Valid images are frozen
before loading; invalid replacement clears the previous image receipt so it
cannot authorize a later ARM.

The full original 13-case client now passes at **128 KiB and 256 KiB**, including
the same invalid 129-word input. No case, assertion or accumulated report was
removed, and no extra garbage collection was added. The unchanged plan and
client are captured in each run. The memory repair changes only `loader.py`
and `continuous.py`; it changes no chip RTL or firmware program.

| Earlier repair runtime | Cases passed | Allocated after collection | Free after collection |
| --- | ---: | ---: | ---: |
| MicroPython, 128 KiB | 13 | 93,312 bytes | 36,224 bytes |
| MicroPython, 256 KiB | 13 | 93,312 bytes | 165,760 bytes |
| CPython | 13 | Not measured | Not measured |

These are final checkpoints, not peak-memory measurements or a minimum-RAM
specification. Five focused regressions cover size limits, bounded iterators,
rejected-image receipts, maximum-length valid images and hashing the exact
immutable image that was loaded. The existing five permission/profile tests
and 14 startup cases also pass. Eight evidence-auditor tests pass, including
rejection of a heap declaration inconsistent with the actual runtime command.

The old failed 128 KiB runs and the previous result file are preserved. The
separate fresh-trial diagnostic remains historical evidence; the new full
matrix establishes the repaired result. A 32 KiB import probe failed earlier
and remains outside the supported test configuration.

## What remains physical

This is the Unix MicroPython port with a board-shaped facade. It does not run
the RP2350 port, Tiny Tapeout SDK internals, PWM hardware or USB. Available RAM
after loading the actual board SDK still needs checking. The prepared
[board-memory probe](board-memory-check.md) records that heap after normal SDK
startup, while the board is idle. Its separate Unix-runtime check validates the
probe, not the board. Interpreter and USB
wall time are not mapped into the simulation's explicit clock timeline.

The MCP stimulus here is a specified bus vector, not Linux. The separate Linux
fixture exercises the actual driver and application. Neither fixture models
analog pads, package behavior, thermocouple conversion or voltage margins. Neither applies SDF or provides board/silicon measurements.

## Reproduce and inspect

- [Build, run and audit commands](../experiments/micropython_controller/README.md)
- [Latest implementation audit and offline rechecks](archive/reviews/implementation-bug-review.md)
- [October audit results](../results/implementation_bug_review_20261017.json)
- [Test plan and limits](../experiments/micropython_controller/plan.json)
- [Memory-repair results and source identities](../results/micropython_memory_repair_20261017.json)
- The original failed matrix in `micropython_controller_20261017.json` is outside this checkout. The memory-repair record above explains the failure.
- New raw evidence: `build/micropython-memory-20261017-01/`.
- Earlier raw evidence: `build/micropython-controller-20261017-01/`.

All work ran locally. The frozen hardware baseline, existing evidence and both
private repositories were preserved; no hosted run or spending change was made.
