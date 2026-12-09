# Two device interpretations, one transaction

September 27, 2026. The first-disagreement peripheral breakpoint works in the
declared digital experiment. All 22 primary sessions and six controls pass on
the unchanged core. This adds a concrete debugging interaction to the project:
compare two interpretations of a device, withhold their first conflicting
reply, select one, and continue the transaction already in progress.

The [recorded demonstration](../../../demo/semantic-breakpoint/README.md) lets a
reviewer inspect the two choices. Its controls select saved simulation runs;
they do not operate a live device. The [source-bound result](../../../results/semantic_breakpoint.json)
records the case matrix, source hashes and raw-artifact hashes.

## What the developer sees

A hypothetical register starts at `35`. The controller writes `CA`, then
uses repeated START to read it. An immediate-write model proposes `CA`; a
commit-on-STOP model still proposes `35`. Both were advanced by the same
publicly observed requests. The emulator holds SCL low with SDA released
while the host decides, before the conflicting reply is clocked out.

Selecting either interpretation gives that complete byte to the controller
without restarting it. The other model becomes a frozen historical record.
A STOP between write and read makes both models propose `CA`, so there is
no reply disagreement. Reversing the values exercises both first-bit levels.

This is a constructed semantic difference, not a reproduced commercial-device
bug. The immediate benefit is exposing the precise reply affected by a device
assumption. Ordinary fixed-personality runs can reveal the same assumption;
this experiment does not establish extra bug-finding power or less developer
effort. It demonstrates selection within the current shared transaction.

## Experiment and result

The [plan](../plans/semantic-breakpoint-plan.md) was committed at `5717033` before
implementation. Firmware, models, independent public-pin bench and runner
were frozen at `730fc54afb7d78925aeac1054608d6240fa06f71` before the first run.
That run passed in about 51 seconds on local CPU tools. There were no failed
numerical runs or post-measurement repairs to the experiment inputs.

| Predeclared group | Result |
| --- | --- |
| Paired repeated-START: two polarities, two choices, three delays | 12/12 complete with the selected reply |
| Ordinary fixed-personality baselines | 8/8 complete |
| Paired STOP-before-read controls | 2/2 agree, with no reply disagreement |
| Attempts to switch after launch | 2/2 refused; original selection completes |
| No selection, host STOP, reset | 3/3 abort and release the outputs |
| Deliberately launched reply before selection | 1/1 rejected by the pin observer |

All 14 paired primary runs match their fixed-personality counterpart's decoded
bytes and ACK/NACK values. This compares workflows using the same register
implementations and wire frontend; it is not independent validation of the
device models. The pin decoder independently observes two STARTs, the required
STOPs, actual received bytes, ACKs, chosen reply, final NACK and completion.
It does not consult internal RTL state or the instruction reference model.

Firmware occupies 63 of 64 words. It uses only the existing public loader,
readback, PC/TX staging, PAUSE and RESUME. Its fixed watchdog covers execution
and all host pauses; it is never renewed. Successful primary sessions take
8,616–12,545 clocks from the recorded post-start origin, at 20 MHz. The
smallest observed SDA setup in a successful primary session is six clocks
(300 ns). These are digital observations for the controlled fixture, not an
I2C compliance or physical interoperability certification.

The longest scripted decision delay is 4,096 clocks (204.8 microseconds).
For both forward-value choices at that delay, the host commits selection at
cycle 10,935 and the first response bit is observed at 10,963. The report
distinguishes internal state divergence after the write from the later first
reply divergence. STOP delivery may be deferred until the following START;
this is valid only for these timer-free models.

The no-selection watchdog releases the bus and can consequently let the
controller sample released-high bits. That is an aborted session, never a
successful selected reply. A controller finishing its scripted waveform after
an abort does not establish recovery. Host STOP is an abort command and does
not commit the STOP-sensitive model.

The early-response mutation is a falsification control: the observer reports
an unselected response clock and sampled bit. Its clocked-bit guard applies
before the host opens the decision window. The stricter unclocked SDA-drive
guard starts at that window; this test alone is not a proof against every
possible transient between ACK completion and host preparation.

A separate post-run inspection re-decoded 112 wire bytes from all 28 saved
transition traces, matched 84 request-byte snapshots and 197 model-history
events to the wire/host records, and found no invented STOP events. It also
checked the small gap before the host's hold marker: all 24 selected sessions
kept SDA released and SCL held from ACK release until selection. The three
aborted sessions retained that state until abort. This audit supports these
recorded traces; it is not exhaustive verification of every possible execution.

## Originality judgment

This is a more specific creative addition than another protocol implementation:
**a disagreement between stateful device interpretations becomes a peripheral
breakpoint before the controller receives the disputed reply**. That is the
contribution to demonstrate and explain.

The [primary-source comparison](../../semantic-breakpoint-prior-art.md) finds strong
precedents for common-input execution, withheld output, first-divergence testing,
software callbacks and I2C clock stretching. The inspected descriptions did not
establish the complete paired-device interpretation and selected-continuation
workflow. The review is bounded, so absence from those descriptions does not
establish that no equivalent public project exists.

The originality claim can reasonably concern this engineering integration.
It does not require a new physical primitive or theory. Its implementation
with ordinary callbacks is appropriate and prevents a claim that special
silicon is necessary. Passing this experiment establishes the interaction;
it cannot establish first invention or predict competition selection.

Keep the existing firmware-capability demonstration and its negative research
results. Present this addition alongside it as a separate experimental feature,
with its own evidence and limitations. Do not add protocols or hardware to
inflate the claim. A complete documented predecessor would defeat a
first-integration claim; a real controller that cannot tolerate the hold would
limit that controller's practical use. Physical validation remains future work.

## Reproduction and preservation

Use the [native reproduction instructions](../../../demo/semantic-breakpoint/README.md).
The runner requires committed, unchanged experiment inputs and a fresh output
directory. It runs the actual RTL through public host pins, requires the exact
28-case matrix and checks simulator completion before issuing a passed report.
The demonstration generator reads that report and its hashed traces.

Raw traces, simulator log, XML and VCD remain in
`build/semantic-breakpoint-run-01/`. The committed result contains their hashes;
the build directory is not a committed archive. Reproduction requires local
Python, cocotb, Icarus and Make, unlike the previously packaged SPI/UART Docker
demonstrations. The September 26 release audit did not cover this later feature.

Production RTL, physical configuration, metadata, prior results and all five
unrelated I2C working files retain their recorded hashes. No physical flow was
rerun and no SSH or GPU was used. Existing physical evidence remains attached
to its original revision and scope.
