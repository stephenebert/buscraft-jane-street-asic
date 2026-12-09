# The mock passes; the real retry assumption fails

September 27, 2026. The first-disagreement breakpoint now has a source-grounded
driver application: a published Zephyr EEPROM retry defect. All 18 predeclared
cases pass on the first frozen run. The original C driver succeeds with an
instant-ready mock, but returns an error with the busy EEPROM model after a
delayed retry sleep. The upstream fixed C driver retries and reads the written
byte. The unchanged ASIC core holds at the exact ACK/NACK disagreement and
continues with the selected device interpretation.

Open the [recorded demonstration](../demo/eeprom-breakpoint/README.md) or inspect
the [source-bound result](../results/eeprom_breakpoint.json). This is execution
of authentic isolated C functions against digital RTL pins, not a complete
Zephyr system or a physical EEPROM reproduction.

## The actual assumption

[Zephyr's upstream fix](https://github.com/zephyrproject-rtos/zephyr/commit/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83)
describes a retry sleep that can last longer than requested. The old driver
checks its deadline after sleeping and can exit without attempting the device
again. The fixed driver samples time before the bus attempt, allowing a final
attempt after a delayed wake-up. This is a historical defect already repaired
upstream, not a newly discovered vulnerability or a claim about current Zephyr.

The test compiles the exact write, read and write-count functions from that
commit and its parent. A small native platform shim connects their real I2C
requests and scheduler calls to the RTL bench. Neither Python nor the shim
implements a replacement retry loop. A sampled NACK becomes `-EIO`; successful
read data comes from the resolved bus bits before it enters the C buffer.

[Microchip DS20001178J](https://ww1.microchip.com/downloads/aemDocuments/documents/MPD/ProductDocuments/DataSheets/24AA00-24LC00-24C00-Data-Sheet-20001178J.pdf),
Table 1-2 and sections 6–8, supplies the 24AA00 contract: writing starts internal
programming at STOP, and the device does not acknowledge while programming.
We choose a 2 ms programming duration within the 4 ms maximum. The test makes
a requested 1 ms sleep take 5 ms, modeling the scheduling condition in the fix.
These are explicit test parameters, not measured device or operating-system
latencies.

## What a developer learns at the breakpoint

1. The real driver writes `CA` to EEPROM word `03`. Both models acknowledge
   the same observed write. At the observed STOP, one commits immediately;
   the other starts its programming timer.
2. The driver attempts a read. At its write-address byte, the instant model
   proposes ACK and the busy model proposes NACK. The core holds SCL low before
   the ninth clock, with SDA released. The developer can inspect the reason:
   the read begins during the write's programming interval.
3. Selecting instant-ready behavior lets both driver versions pass, exposing
   why that mock hides the defect. Selecting busy behavior lets the NACK reach
   the same pending attempt. The old version later returns an error; the fixed
   version retries after waking and retrieves `CA`.

The actionable conclusion is to retain programming-busy behavior in the test
fixture and verify the corrected retry policy. The breakpoint identifies the
first externally visible consequence of the model assumption and connects it
to the actual driver decision. Selection is scripted and bounded; this is not
a demonstration of a person taking seconds to choose while a real MCU waits.

## Frozen experiment and observed results

The [plan](archive/peripherals/eeprom-breakpoint-plan.md) was committed at `4c62b91`. A transmitter
hold-time clarification from the datasheet was committed at `afab743` before
any execution. All experiment inputs were then frozen at
`6ee173cb22b099a3a3789321c1caa3081d89fb2b`. The first run passed in 178.510 seconds
on local CPU tools; there were no failed numerical attempts or repairs to its
inputs after measurement.

| Condition | Old upstream driver | Fixed upstream driver |
| --- | --- | --- |
| Instant-ready model | Success, `CA`; one read attempt, no sleep | Same |
| Busy model, requested 1 ms sleep takes 5 ms | `-EIO`; one attempt, no successful read | Success, `CA`; two attempts |
| Busy model, sleep takes 1 ms | Success, `CA`; three attempts | Same |

Eight paired cases cover both drivers, both choices and 0/4,096 additional
decision clocks. All eight match their corresponding four ordinary fixed-model
baselines in software outcome and decoded transactions. Those baselines can
find the same bug. This result supports causal explanation and selected
continuation, not extra detection power or measured developer time savings.

Six controls cover normal scheduling for both versions, a permanently busy
fault, allowing programming to finish before reading, an unauthorized early
ACK, and a stale choice after a long hold. The stuck-busy case returns an error;
the ready-before-read case needs no choice; the two invalid actions are rejected.
The rejected sessions have no fabricated successful native return. In the stale
case both models have committed `CA` while held, so the old ACK/NACK proposal is
refused. The timer does not freeze with the bus.

The firmware uses 58 of 64 words and only the existing public ISA. One fixed
LIMIT covers 262,144 clocks, including host holds and scheduler sleeps; it is
never renewed. Successful/error driver invocations finish within 121,471 clocks
(6.074 ms) after the recorded origin. Minimum observed SDA setup is seven clocks
(350 ns), and target SDA hold after SCL falls is six clocks (300 ns). These are
digital timing checks for the fixture, not physical I2C certification.

Host framing assistance chooses bounded firmware routines for the actual C
request. Model state consumes public RX and confirmed wire boundaries. Bus
STOP timestamps originate in the pin observer. The controller aborts unsent
bytes on a sampled NACK. No controller/core reset occurs between the write,
disputed address and retry. The models share a frontend and are not independent
implementations of every EEPROM behavior.

Two independent post-run audits also pass. The source audit performs 68 checks,
including separate extraction of all six unchanged function bodies and their
license/provenance records. The trace audit checks all 35 original artifact
hashes and re-decodes 3,486 saved transitions into 116 bytes, 56 STARTs and
42 STOPs. It matches 104 received model-input bytes, all 116 response holds,
native callback results and the eight baseline comparisons. It does not import
the bench or models. Host RX values are saved snapshots; the audit did not
independently acquire or re-decode the host-loader pins. These are checks of
the recorded evidence, not another simulation or an exhaustive proof.

## Contribution and limits

This supplies the practical application missing from the earlier
[constructed-register demonstration](archive/notes/semantic-breakpoint-review.md). The
creative integration remains **a device-model disagreement used as a peripheral
breakpoint before the disputed response, followed by selected continuation**.
The published driver defect and manufacturer contract make its purpose concrete.
They do not make EEPROM busy polling, differential testing or I2C stretching
new inventions. The [follow-up source comparison](semantic-breakpoint-distinction.md)
identifies Mx as a stronger predecessor for the generic compare/select/continue
pattern. The narrower contribution is its time-aware peripheral application,
including refusal of an obsolete response while programming advances during
the hold. The [initial review](semantic-breakpoint-prior-art.md) remains a
historical record; the follow-up limits its unresolved-overlap wording. Earlier
negative research findings are preserved.

The shim calls three internal helpers directly, omitting Zephyr's kernel,
mutex/write-protect wrappers and real hardware controller. Native execution
does not model target CPU instruction timing. The device models cover this
one-byte workload, and the digital pins omit analog rise times, pads, jitter
and metastability. Physical interoperability and productivity benefits remain
unmeasured. No competition selection follows from passing the experiment.

## Reproduce and preserve

The [demo instructions](../demo/eeprom-breakpoint/README.md) run the experiment,
independent source/trace audits and recorded viewer. The native runner requires
committed inputs, Python/cocotb, Icarus, Make and a local C compiler. It downloads
hash-pinned Apache-2.0 Zephyr sources and preserves their notices and license.
The [reviewer extension](archive/notes/reviewer-eeprom-review.md) now reproduces this case
from a fresh full HTTPS checkout at `76aab7d` in an offline Linux ARM64
container. All 18 cases and both audits pass, followed by SPI and UART; all
18 EEPROM trace files match this original native run byte for byte. The
[packaging record](../results/reviewer_eeprom_evidence.json) gives the hash of
the separate validation report, `reviewer_eeprom_package.json`, which covered
source and runtime checks, artifact comparisons, output refusal and interruption.

Raw traces, downloaded sources, native helpers, XML, simulator log and VCD remain
in `build/eeprom-breakpoint-run-01/`; the committed result binds their hashes.
The September 26 release audit predates this addition. Production RTL, physical
inputs, previous result files and the five unrelated I2C working files are
preserved. The physical flow was not rerun because those inputs did not change.
