# A real EEPROM retry defect at a model-disagreement breakpoint

September 27, 2026. Requirements fixed before implementing or running this
experiment. This is a practical application of the existing semantic-breakpoint
feature, not a new chip architecture or a reopened general novelty search.

## Question and primary sources

Can the breakpoint reveal the device-model assumption that hides a published
driver defect, then continue real old/fixed driver code with the selected
device behavior? The useful result is a specific causal diagnosis and native
C outcome, with an ordinary fixed-device emulator allowed to find the same bug.

[Zephyr commit 62a13fb03b84ab618e6f2a26e36b90d2fcddfb83](https://github.com/zephyrproject-rtos/zephyr/commit/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83)
repairs EEPROM polling that can give up after a sleep overshoots its deadline
without attempting the device after it has had time to finish programming.
Use that commit and parent `41279af8a416e45b26a08550a3fe882d4aabba5a`, path
`drivers/eeprom/eeprom_at2x.c`. Compile the exact unchanged
`eeprom_at2x_limit_write_count`, `eeprom_at24_write` and `eeprom_at24_read`
functions with minimal platform shims. Do not replace the retry loop with a
Python translation. Full source SHA256 values are:

- Old: `c57280992cf90c786409770d64fb432e02a785e0acf6b4b4e709f969fda39197`
- Fixed: `b71966010a9aec3865c13943a5b6f31d18fcbf1aaf46b193182cbcd97318da0f`

Preserve the source's Vestas Wind Systems copyright, Apache-2.0 license and
source provenance alongside generated extracts and native helpers. The native
shim replaces I2C transport and scheduling; it is not a complete Zephyr kernel,
hardware controller driver or target-CPU instruction simulation.

[Microchip 24AA00/24LC00/24C00 datasheet DS20001178J](https://ww1.microchip.com/downloads/aemDocuments/documents/MPD/ProductDocuments/DataSheets/24AA00-24LC00-24C00-Data-Sheet-20001178J.pdf),
Table 1-2 and sections 6–8, supplies the device contract: a byte write begins
programming after STOP; the target does not acknowledge while programming;
maximum write time is 4 ms; random read uses an address write and repeated
START. Select a 2 ms programming duration as an explicit modeled value within
that bound, not a measured or guaranteed typical time.

MCP23017's published debugfs read-clear defect was also checked. It requires
two-byte register reads and careful distinction between an IRQ-pin disagreement
and a later bus disagreement. The EEPROM case has a direct first ACK/NACK
disagreement and a small authentic retry loop, so only it is selected here.

## Frozen workload

Use unchanged production RTL, public loader/readback and SDA/SCL on P0/P1.
Preserve the original semantic-breakpoint experiment and five unrelated I2C
working files. New downloadable firmware must fit 64 words. A bounded variant
may add NACK and simplify its START-boundary routine; no new ISA is permitted.

The compiled helper writes one byte `CA` to address `0x03` on device `0x50`,
then reads it. Initial data is `35`. Device configuration is 16 bytes, one-byte
pages, eight-bit address width and a 4 ms driver timeout. Both versions' write
and read helpers execute; platform callbacks carry their actual buffer contents
and lengths into the wire controller. Its sampled ACKs/read bytes determine
the C callback return and receive buffer. A NACK maps to the shim's declared
`-EIO`; expected values may never be substituted for pin observations.

Two device models share the observed prefix:

- `instant`: an explicitly simplistic mock commits at STOP and is immediately
  available. It is not claimed to reproduce EEPROM programming behavior.
- `busy`: commits after 40,000 core clocks (2 ms) and NACKs while programming.
  The busy timer continues while the bus or host is paused.

Models advance from public RX and observed bus boundaries, never directly from
the intended C request. Actual transfer framing may schedule firmware routines;
this is disclosed host assistance, not an autonomous arbitrary-traffic target.
Timestamp the programming origin from the observed STOP, with public frontend
completion confirming that boundary. Save raw pin transitions for audit.

The first disputed response is the address ACK on the first attempted read.
Hold SCL low and SDA released before its ninth clock. Equal responses allow
both models to continue; only a genuine disagreement commits one interpretation
and retires the other across the remaining driver invocation. Choice is a
scripted callback, not a human-speed interaction. Each response requires fresh
authorization. Recheck the proposal before emitting it: a long hold may make
a busy NACK stale. A stale grant must be rejected, not emitted.

Run the core at 20 MHz, with controller clock phases and START/STOP setup/hold
at least 100 clocks. Verify at least six clocks of output data setup before
resolved SCL rises in successful traffic. Before any execution, clarify the
other transmitter constraint in Table 1-2, note 2: target-caused SDA transitions
must occur at least six core clocks (300 ns) after SCL falls. The controller's
input hold requirement is zero; do not conflate its transitions with the
target's output hold. Check both constraints from observed pins.
Use LIMIT 1024 (262,144 clocks,
13.1072 ms) for the whole driver scenario, including sleeps and host holds.
Do not renew it during the scenario. Bus STOP and a new transaction do not
reset device state or model selection. Controller resets are not permitted
between the write, disputed address and retry.

`k_uptime_get()` returns integer milliseconds of the simulated clock. The
main scenario makes the driver's requested 1 ms sleep take 5 ms, explicitly
modeling the oversleep/preemption condition in the upstream fix. The old
read should return its prior error without another attempt; the fixed read
should retry and retrieve `CA`. An ordinary 1 ms sleep is a success control.

## Exact case matrix and expected outcomes

Twelve primary sessions:

- `paired_{old,fixed}_{instant,busy}_{0,4096}`: eight cases, with 0 or 4,096
  additional decision clocks and 5 ms actual sleeps.
- `fixed_{old,fixed}_{instant,busy}`: four conventional fixed-model cases,
  with no paired comparison/selection and the same transport, timing and code.

Every instant case should return success and `CA` without a read retry. Every
busy old case should return `-EIO` after its first failed read and one sleep.
Every busy fixed case should succeed with `CA` on its second read attempt.
All paired cases must match their corresponding fixed case's software outcome
and decoded bus transactions, permitting different legal stretch durations.

Six controls:

- `normal_sleep_old`, `normal_sleep_fixed`: paired models, busy selected,
  zero choice delay, actual sleep equals requested 1 ms. Both must succeed
  after retrying; exact attempt counts come from the recorded wire traffic.
- `stuck_busy_fixed`: busy model never completes the write, deliberately
  violating the device's normal write-time bound. Fixed code must return
  an error after retrying, rather than report fabricated success.
- `ready_before_read_fixed`: wait 4 ms after the completed write before the
  C read begins. Models must agree, return `CA`, and require no selection.
- `early_ack_rejected`: deliberately launch ACK at the disputed response
  before authorization. The independent wire guard must reject it.
- `stale_choice_rejected`: delay the disputed choice by 40,000 clocks so
  programming completes. Reject the original stale ACK/NACK proposal before
  response launch and label the session aborted, not a successful driver run.

The two rejected-control sessions may stop the native helper after the expected
failure; do not invent a successful C return. Record all failures and attempts
in fresh directories. Commit complete experiment inputs before executing them.

## What would disprove the useful claim

Reject it if the authentic old/fixed functions do not differ in the oversleep
case, normal scheduling also fails, the instantaneous mock does not hide this
case, a proposal is based on intended rather than observed traffic, disputed
ACK/NACK reaches the controller before authorization, a timer freezes during
hold, stale responses are emitted, returned C data bypasses pin decoding,
or paired continuation disagrees with the ordinary fixed-model baseline.

Passing supports an executable, source-grounded diagnosis: instant-ready
modeling hides a real retry defect; the breakpoint exposes the first affected
device response and lets the selected behavior drive the actual C decision.
It does not establish unique detection power, measured productivity savings,
physical interoperability, a new formal method or competition selection.
The 2 ms device latency and 5 ms scheduled sleep are explicit test conditions;
this is not a measurement on an actual EEPROM or deployed Zephyr board.
