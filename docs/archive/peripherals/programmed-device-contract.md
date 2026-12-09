# Matched programmable device experiment

September 24, 2026. Recorded before implementation and evaluation. Existing
production RTL, earlier experiments and unrelated working files stay intact.

## Question and stopping rule

Does an exact programmable rule representation earn a hardware cost advantage
over an ordinary sequential controller when both separate serial framing from
device-state actions? This is a comparison of two experimental architectures,
not an extension or an impossibility claim about the current 64-word chip.
The [prior-art challenge](programmed-device-prior-art.md) rejects novelty of
the broad split, timers, register side effects and atomic commit operations.

Implement two complete cycle-model workloads on each unchanged interpreter,
changing only downloaded words/configuration. Freeze their common atomic
datapath below. Compare actual control programs, worst-case preparation time
and charged storage. An area advantage requires full matched synthesis; a
storage estimate alone cannot establish it. Start no RTL implementation unless
the models meet the complete contracts and expose a credible cost advantage.
Stop this representation if its known operations provide neither a storage
advantage nor a needed scheduling advantage over the ordinary baseline.
Do not raise the declared serial speed afterward to manufacture a benefit.

If both pass and the candidate uses fewer control bits, that is only a reason
to investigate implementation cost. Parallel match comparators, action muxes,
register write ports and collision forwarding can erase a payload saving.
The ultimate rejection rule remains: equal or lower full mapped area in an
ordinary implementation meeting the same timing rejects the area claim.

## Common resources and ordering

Both designs have the same selectable I2C/SPI framing, eight writable 16-bit
registers, one programmable 19-bit reload/countdown, one eight-entry 16-bit
FIFO, a 16-bit response snapshot, queue reservation/overflow state and a
programmable three-input output lookup table. Both load up to eight 128-bit
atomic-action bundles while stopped. A bundle contains up to three encoded
40-bit generic operations: masked register transfer with a simple ALU,
response capture, timer arm/stop, FIFO snapshot, reserved pop, or push.
Every operation uses the pre-bundle state; masked writes to one destination
must not overlap. Queue operations use the live queue. There are no sensor
opcodes, device callbacks or Python-only arithmetic services.

The timer independently executes one configured bundle at expiry. A bus
commit on that same clock follows the timer bundle, and observes its result.
Separate timer/bus action selection and all hardware required for this ordering
must be charged. A periodic bundle may rearm the timer. Expiry progresses while
serial clocks stall. Duration is at least one core clock and at most 524287.

Serial framing exposes an early request and a later commit strobe. Both
controllers capture the request and busy flag at notification, prepare an
action identity, then apply that action to live state at commit. Selecting
an action early must not snapshot its return value early. Abort discards a
pending action. One serial request may be outstanding; the timer has a
separate fixed action path. No host interventions occur during operation.

The models load configuration directly while stopped. Neither includes a
serial setup transport implementation. Count the identical configuration
storage; mark the transport, physical pads and routing as unmeasured common
costs. No complete chip area or fit claim can follow from this model gate.

## Candidate and ordinary control

The candidate is a four-row runtime-writable priority match table. A 28-bit
captured context holds event kind (3), address (8), input word (16), and busy
(1). Each 64-bit row stores a 28-bit mask/match pair, bundle ID (3), accept
(1) and valid (1), plus reserved bits. The first match selects the action;
no match rejects. Resolution takes one clock in the model. The cost of four
parallel 28-bit comparators and priority selection is not free.

The baseline is a fresh sequential controller with a 16-bit accumulator,
context-half loads, immediate mask/compare, conditional/unconditional branches,
and action selection. Every instruction/literal fetch costs one clock. It uses
the exact same atomic operation facilities as the candidate, and has up to
64 writable 16-bit words. Charge the actual capacity needed by the larger of
the two downloaded programs; report both exact and power-of-two capacities.
Optimize the baseline's ordinary decision tree before judging representation
cost. Neither side runs both device programs concurrently.

Before evaluating results, add the stronger ordinary reduction identified in
independent review: a sequential rule scanner uses those same four 64-bit
words, one 28-bit masked comparator and a two-bit row PC. First matching row
wins, taking at most four clocks. It has exactly the same program-storage
capacity, with a fetch mux/PC instead of the parallel comparison network.
Run the complete gate on this third controller too. If it meets the declared
deadlines, the candidate's one-clock lookup has no needed scheduling advantage
for these workloads and its representation has no storage advantage over this
ordinary interpretation. This is a valid pre-RTL stopping result, not a claim
that scanner mapped area is smaller. Do not conceal its extra two state bits
or infer comparator area from program-bit counts.

## Workloads and external timing

The existing [TMP117 wire contract](tmp117-pin-contract.md) is retained in
full for its declared subset: checked address/pointer/configuration, one-shot
trigger, 310000-clock conversion, new result, read-clear and ALERT, shutdown,
partial/invalid transfers, coherent two-byte replies and retained pointers.
Use 20 MHz core clocks and 100-clock serial half phases. Notification on
byte-eight rise leaves 100 clocks for ACK eligibility and 200 for ACK-rise
commit. A read snapshots and consumes only at that commit. Capture busy at
validation, including a rejected retrigger whose timer expires before ACK.

The second workload is an explicitly constructed SPI FIFO target, not a
claim of compatibility with a particular physical chip. Mode 0, MSB first,
100-clock half phases; MOSI=P0, SCK=P1, CS=P2 and MISO=P3. Commands 80h/81h
select a 16-bit FIFO data/status response. Other commands do not respond.
Status is count in bits 3:0 and sticky overflow in bit 8. A data command
captures the head on the first falling edge after its eighth command bit.
Both dispatchers therefore have 100 clocks from command availability.

The producer pushes the configured seed at each period and increments the
seed modulo 65536, including dropped samples. First production is at clock
`period`, relative to start clock zero. Full means drop the new sample and
set overflow. Production precedes a simultaneous snapshot or completed read.
A data read reserves the captured head and removes it only at the sixteenth
data rising edge. CS abort before that edge leaves the queue intact. Empty
snapshot returns FFFFh and cannot consume a later arrival. Extensions after
one response word are ignored. A finish action can be prepared throughout
the response, without an additional event queue. No analog timing is modeled.

## Evidence gate

Pin controllers exercise both loaded programs on both models. Score returned
values, ACKs, exact deadlines, pin ownership, live snapshots, abort recovery
and queued data against independent expectations. Retain the old sensor's
completion/read boundary cases; add validation/commit expiry and shutdown
races. FIFO controls cover stalled clocks, empty/full behavior, partial reads,
producer/snapshot and producer/pop ties, and no pop after an empty snapshot.

Exhaustively compare control selection over the bounded semantically distinct
context classes, including all 65536 configuration words with both busy
values. Record maximum preparation cycles and deadline margin, not averages.
Mutation controls must reject early capture, early FIFO removal and a live
instead of captured validation flag. Record source hashes and executable
images. Passing shared frontends are model evidence only, not independent RTL
or physical conformance evidence. Any unsupported case stays explicit.
