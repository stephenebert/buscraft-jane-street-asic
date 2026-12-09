# TMP117 pin-level attempt

September 23, 2026. Record the next gate before execution. This follows the
[transaction experiment](tmp117-sensor-review.md); it does not replace it.
The chip RTL and the five unrelated I2C files remain unchanged.

## Wire contract

Use resolved open-drain SDA=P0, controller-owned SCL=P1 and active-low
ALERT=P2. P3 is unused by the conventional target. The digital core is 20 MHz;
ordinary data phases are 100 core clocks high and 100 low (100 kHz). START,
repeated START, STOP, address `48h`, pointer writes, and MSB-first 16-bit reads
and configuration writes are real pin transitions in this test. The controller
ACKs the first read byte and NACKs the second. It can stop or issue a repeated
START between pointer selection and reading. The target never drives SCL.

The ordinary pin target consumes the old second input synchronizer stage,
matching the current core's two-stage digital sampling convention. The test
controller only drives/samples pins; internal target events are evidence for
the test checker, not a shortcut for its decisions.

For this emulator, snapshot the selected read word and clear ready at the
synchronized rising SCL edge of the read-address ACK clock. Commit a supported
configuration write at the synchronized rising edge of its final data ACK.
Conversion completes 310,000 core clocks after that write, independently of
SCL progress. Coincident completion happens before a register read/write.
The snapshot remains fixed through both returned bytes. Consequently an early
NACK or STOP after the read-address ACK has already consumed ready.

These selected wire events are explicit emulator policy, not a claim about
the physical TMP117's undocumented internal sampling point. The relevant
wire format is documented in the [TI datasheet, section 7.5.3](https://www.ti.com/lit/ds/symlink/tmp117.pdf).
No analog filtering, metastability, electrical timing, SMBus alert response,
general-call reset, averaging, EEPROM or low-clock timeout is modeled.

## Experiment

Build an ordinary I2C finite-state frontend around the existing independent
countdown/register model. Use our own pin controller to configure one shot,
observe pre-completion status, hold a transaction across completion, and read
status and temperature afterward. Reproduce the corrected and double-read
controllers. Validate returned data, ACKs, target pin ownership, deadline,
read-clear behavior, STOP/repeated-START recovery and captured word order.
Compare register events with the separate absolute-deadline reference.

Exercise four old/new word pairs from the previous gate. Include both pointer
read forms and both idle/stalled completion. Place read-address ACK snapshots
at deadline offsets -2, -1, 0, +1 and +2. Verify the chosen atomic snapshot
even if conversion completes while the returned word is being serialized.
Negative controls include wrong address, unsupported pointer/configuration,
early NACK and a stopped partial command. Claim only the exercised subset.

In parallel, attempt actual programs for the 64-word ISA. Start with complete
framed transactions and share receive/transmit logic where the ISA allows.
Record words, outputs, timing, omitted behavior and the precise conflict in
any integrated construction. A failed construction is not a lower bound on
all possible programs. Successful fixed-word routines are not a stateful
sensor. No instruction-memory edits or host calls are allowed during a run.

Success of the conventional implementation establishes a reproducible pin
workload and comparator. The current-core attempt must be reported separately.
Neither result alone establishes originality, mapped area or physical timing.
