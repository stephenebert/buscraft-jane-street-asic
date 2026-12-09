# Two device interpretations, one live transaction

September 27, 2026. Plan fixed before implementing or executing this experiment.

## Claim and candidate selection

The user requested more originality. Three fresh candidates were recorded from
the independent brief before their respective reviewers read the research
archive: virtual bus contenders, observation-ambiguity diagnosis, and a first-
disagreement peripheral breakpoint. Only the third is selected for this bounded
prototype. The existing release and its negative originality results remain valid.

The proposed useful interaction is: two stateful peripheral interpretations
follow one controller history; the emulator reports their first conflicting
reply before emitting it; a host chooses one interpretation and completes the
same transaction. The models run on the host, not in new ASIC hardware.

Common-input execution and output comparison are established by
[QEMU COLO](https://www.qemu.org/docs/master/system/qemu-colo.html), and
[Shadow](https://srg.doc.ic.ac.uk/projects/shadow/) precedes first-divergence
testing. I2C target clock stretching and callbacks are ordinary facilities.
The possible contribution is this complete physical-protocol debugging
interaction. A conventional frontend plus two callbacks may be its proper
implementation; reconstructing that integration is not published prior art.
No new proof method, hardware necessity or performance advantage is claimed.

## Frozen workload and interface

Use unchanged production RTL, the existing 64-word ISA, public loader/readback
and SDA/SCL on P0/P1. No changes to the core, physical flow, old results or the
five unrelated I2C working files. Stop if the routines do not fit 64 words.

One controller communicates with one hypothetical byte-register target at
address 0x52. The register begins at 0x35 and receives 0xCA; the other polarity
begins at 0xCA and receives 0x35. One model applies a data write immediately;
the other applies it only after an observed bus STOP. Both ACK the same valid
address and data. They have no autonomous timers. These are deliberately
constructed alternative semantics, not a claim about a commercial device bug.

The controller writes one byte, then reads one byte using repeated START.
After the read-address ACK, both models have received the same actual request
bytes but propose complementary replies whose first bits differ. Firmware
holds SCL low and leaves SDA released while the host compares and selects.
TX is staged through the real host interface; transmission begins only after
selection. A control inserts STOP between write and read, making the models
agree. Only a bus STOP event changes STOP-commit state; loader STOP is an abort.

The selected interpretation becomes final before response launch. Retire the
other model from further control, retaining it only as historical evidence.
Late switches must be refused. There is no claim to simulate an independent
counterfactual controller after its input differs.

Use a 20 MHz core and a controller with at least 100 clocks each of SCL low
and high (100 kHz nominal). START/STOP setup and hold are at least 100 clocks;
the STOP-before-read idle interval is at least 320 clocks. The controller waits
for resolved SCL, including stretching. Host service during that idle interval
must complete before the next START, or the frontend must wait for START itself.

The fixed success watchdog is LIMIT 128 (32,768 running clocks, 1.6384 ms),
including normal execution and pauses. Choice is a scripted host callback
after 0, 128 or 4,096 extra core clocks, not an unconstrained human click.
An interactive implementation needs a separate validated hold policy and a
controller that tolerates it. No physical hardware is used in this experiment.

## Comparison and cases

Run the same controller and wire frontend in paired-model and conventional
fixed-personality modes. Grant both the same host transport, models, shifter
and clock stretching. The baseline is allowed to reveal the same driver
assumption in two ordinary runs. Do not claim new bug-finding power from that.

Primary matrix (22 sessions):

- Repeated START with paired models: 2 value polarities x 2 selections x
  3 decision delays = 12.
- Fixed personalities: 2 polarities x 2 personalities x repeated START or
  STOP-before-read = 8.
- Paired STOP-before-read controls: 2 polarities = 2, with no disagreement.

Controls (at most six additional sessions): two late-switch attempts after
response launch, no-selection watchdog expiry, host STOP after TX staging but
before response launch, reset during decision hold, and an intentionally early
response release to verify that the wire-level observer rejects leaked output.
The three abort controls must be reported as aborted with released outputs,
not successful replies or proof the external controller recovered.

The host advances models only from public RX snapshots and frontend-reported
START/STOP events. A separate observer decodes resolved pins, checking received
bytes/ACKs, START/STOP counts, selected complete replies, NACK and completion.
It must not consult internal RTL registers or the models for wire decoding.
Record internal write-state divergence separately from first reply divergence.

## Rejection and scope

Reject the practical claim if a disputed response bit escapes before selection,
the wrong byte is returned, a transaction boundary is invented or lost, the
controller must reset/restart, models advance from invented instead of observed
requests, host STOP is mistaken for bus STOP, a retired model can regain control,
or an abort is labeled success. Require matching decoded results between each
chosen paired run and its ordinary fixed-personality counterpart. Different
legal clock-stretch durations are expected and are not identical-waveform claims.

A positive result supports a working first-disagreement/selection interaction
on this bounded task, not its novelty. The accompanying source review must
separate documented predecessors, this precise integration and unresolved
overlap. A discovered complete predecessor defeats a first-integration claim;
ordinary callback implementability defeats special-hardware necessity, not
automatically the usefulness or originality of the application.

Stop after this experiment. No new protocols, larger bus rate, special silicon
or relaxed requirements may rescue a failure. Physical interoperability,
arbitrary I2C traffic, clock-stretch-intolerant controllers, continuous human
interaction and competition selection remain outside the result.
