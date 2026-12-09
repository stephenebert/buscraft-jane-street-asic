# First-disagreement peripheral breakpoint: source review

Follow-up, September 27: the [pinned implementation comparison](semantic-breakpoint-distinction.md)
identifies Mx (ICSE 2013) as a stronger predecessor for the generic
compare-before-effects, select and continue pattern. The contribution is now
stated as a time-aware peripheral debugging application, supported by the
completed EEPROM case. Preserve the initial review below as the record of what
was known before the prototype; its unresolved-predecessor wording is not a
current claim that the generic interaction lacks prior art.

September 27, 2026. Bounded source review for the
[experiment plan](archive/plans/semantic-breakpoint-plan.md), frozen at
`57170337f75f620f920acca4c3e96ee1c73e96d7`. The prototype was pending when this
review was written. Its eventual execution evidence belongs in the
[experiment review](archive/notes/semantic-breakpoint-review.md); this document does not
claim a working prototype, physical interoperability, or established novelty.

## Three independent candidates

The three reviewers first read the independent design brief and current
[competition announcement](https://blog.janestreet.com/protocol-emulator-asic-competition/),
recorded one initial mechanism each, and then read the project handoff and
relevant audits. These are the three candidates from that round, not a claim
that the individual ingredients were independently invented.

### A. Virtual wired-AND participants

The initial proposal was to emulate several simultaneous bus contenders with
one programmable engine: reduce their proposed drives into one physical
open-drain output and update a mask of participants that lost arbitration.
The proposed distinction was a fused drive/reduction/loser operation rather
than merely more independent protocol cores.

[NXP UM10204](https://www.nxp.com/docs/en/user-guide/UM10204.pdf), revision 7.0
(October 1, 2021), sections 3.1.7 and 3.1.8, establishes shared clock behavior
and bitwise arbitration. [NI's VCOM restbus description](https://www.ni.com/en/solutions/transportation/restbus-simulation-deterministic-ecu-communications-ni-vcom.html)
establishes the broader application of emulating missing network participants;
it does not establish exact bit-level equivalence to this proposed engine.

The ordinary construction is strong. The existing
[architecture search](archive/notes/architecture-search.md) already addresses the fixed-message
case: an external dominant bit can eliminate the remaining virtual cohort
without changing which virtual participant would otherwise win. Fixed message
streams can therefore use a precomputed aggregate path. With active-participant
mask `A` and desired released-
high bits `D`, the emulator drives low when `(A & ~D) != 0`; when the resolved
bus is low, `A & D` identifies active participants that attempted a high bit.
The complement is restricted to the declared participant width. Ordinary
word-mask operations implement this update. The review did not establish a
need for a new hardware primitive or a distinct representation advantage.
This candidate was not selected for an experiment. That engineering decision
does not prove every possible virtual-participant integration unoriginal.

### B. Observation-ambiguity diagnosis

The initial proposal was to find two legal pin histories that look identical
through the actual synchronizer and sampling schedule until a deadline but
require incompatible replies. A report would distinguish a firmware schedule
problem from insufficient observation, then test a finite menu of additional
sampling or timing information.

[Dimitrova and Finkbeiner, FORMATS 2012](https://raynadimitrova.github.io/publications/formats12.pdf)
already refine observation predicates for timed controllers with partial
observability. [Fu, Dimitrova and Topcu](https://arxiv.org/html/1405.1630v2),
arXiv version 2 dated May 18, 2014, explicitly connect controller realizability
under current sensors to finding additional sensing information. Their
observation-equivalent histories and observation-based strategies are direct
counterexamples to a broad new-method claim.

The project's [capability audit](firmware-capability-review.md),
[SPI application](archive/notes/spi-g6-capability-review.md), and
[independent review](archive/notes/independent-originality-review.md) already cover related
exact-core exclusions and capture ambiguity. Automatically producing witnesses
and refinement advice tied to this core might still be useful, but this round
identified no sufficiently distinct mechanism beyond that specialization.
This candidate was not selected for an experiment.

### C. First disagreement, selection, and continuation

The initial proposal ran two peripheral firmware contexts from the same sampled
pin history, compared proposed outputs, and recorded their first external
disagreement before selecting which context controlled the output. Reading the
existing architecture and challenging the idea narrowed it to host software:
two stateful device models follow actual observed requests; the programmable
wire frontend holds at a response boundary; the host selects a reply and resumes
the same transaction. No additional comparison hardware is needed.

This round selects C as a possible debugging integration. Its intended question
is concrete: which of two device interpretations first changes what this
controller receives, and what happens if that interpretation is selected now?
The complete proposed interaction combines a common observed history,
state-derived alternative replies, withholding the disputed reply, and selection
before continuing the current transaction.

## Strongest documented overlap for C

The initial source pass checked common-input execution, differential testing,
and ordinary peripheral callback facilities. A bounded follow-up examined three
physical-tool families: Corelis, Facedancer, and Promira. The table distinguishes
documented behavior from the proposed integration; an extensible API could
support additional behavior that its public example does not demonstrate.

| Primary source inspected | Established overlap | What this inspection does not establish |
| --- | --- | --- |
| [QEMU COLO design](https://www.qemu.org/docs/master/system/qemu-colo.html) and [comparison source](https://github.com/qemu/qemu/blob/master/net/colo-compare.c) | Two running replicas receive common requests, compare outgoing responses before release, and react to disagreements. The documentation describes withholding output while synchronizing replicas. | A physical I2C debugging workflow that preserves competing device semantics, lets an engineer select one, and continues that transaction. COLO's documented application is availability. Common-input comparison and output withholding are not our inventions. |
| [Shadow project](https://srg.doc.ic.ac.uk/projects/shadow/) and [ICSE 2016 paper](https://srg.doc.ic.ac.uk/files/papers/shadow-icse-16.pdf) | Related software versions execute together; divergent behavior drives test generation and exploration. | Live physical peripheral control with a bus hold and selected reply. First-divergence testing itself is established. |
| [RP2040 datasheet](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf), sections 4.3.10.1.2 through 4.3.10.1.4, and [CircuitPython RP2040 target source](https://github.com/adafruit/circuitpython/blob/main/ports/raspberrypi/common-hal/i2ctarget/I2CTarget.c) | An ordinary I2C target holds SCL while software supplies requested transmit data. Public callback machinery exposes received data and restart state, then supplies a response. Two model states can be maintained in software. | A published example of the complete paired-model debugging interaction. These sources defeat a claim that special silicon is necessary; callback implementability alone is not evidence of a prior complete tool. |
| [Corelis CAS-1000-I2C/E](https://www.corelis.com/cas-1000-i2c-e-bus-analyzer/) | Concurrent virtual devices, programmable emulation, active clock stretching, triggers, and interactive bus access. | The inspected product description does not document paired alternative semantics driving a first-disagreement hold and user-selected continuation. It is not a complete source/API audit and does not show that the product cannot be configured for that purpose. |
| [Facedancer USBProxy documentation](https://facedancer.readthedocs.io/en/latest/using_usb_proxy.html) | A real target host remains connected while software filters intercept, inspect, modify, and forward physical USB transactions. The example changes an incoming MIDI message. | The documented example does not maintain two device histories or choose at their first disagreement. A custom filter might implement the integration; this was not tested. |
| [Promira I2C/SPI Active manual](https://www.totalphase.com/support/articles/213706178-promira-serial-platform-i2c-spi-active-user-manual/) | Slave response buffers, asynchronous collection, scripting, and bus timeouts. `ps_i2c_slave_set_resp` configures reply data. | The inspected slave API description does not document the complete disagreement-gated interaction. Its timeout behavior also prevents assuming unlimited time for a human decision. No device was tested. |

The QEMU page identified its documentation build as version 11.1.50. QEMU
`master`, CircuitPython `main`, and the Facedancer `latest` documentation are
mutable references inspected on September 27, 2026; no source revisions were
pinned for this audit. The Promira page labels its manual v1.33.003 and also
lists later revision-history entries through 1.39, so a single current firmware
version is not inferred. The Corelis page carries a September 9, 2024 update
stamp. The RP2040 document was identified by its section numbers; this audit
does not assign it an unverified revision. These inspection limits preclude
an exhaustive first-integration claim.

## Selection judgment and corrected rejection criterion

The first assessment rejected C too strongly because an ordinary I2C frontend
with two software callbacks could reproduce it. That argument establishes an
implementation alternative, not a documented predecessor for the complete
interaction. Such callbacks may be the appropriate implementation. The
criterion was corrected before the experiment plan was fixed.

Known ingredients leave a narrow engineering hypothesis: a useful integration
of two stateful interpretations, a trace-bound first reply disagreement, and
selection before the same controller transaction continues. The bounded search
did not establish a complete predecessor. This is unresolved overlap, not
evidence that no predecessor exists. The work should be described as a
debugging integration under evaluation, not a new theory, new comparison
architecture, or proof of special-hardware necessity.

A conventional fixed-personality frontend is deliberately allowed to expose
the same controller assumption in two separate runs. Matching that baseline's
chosen reply is required for correctness, not a novelty failure. The integration
must still do more than offer an arbitrary editable byte: both alternatives
must come from models advanced by the actual public observations, and selection
must occur before the disputed reply escapes. If it cannot demonstrate a
correct diagnosis and continuation under those conditions, reject the practical
claim. If a complete predecessor is found, retire a first-integration claim.
Neither passing tests nor failure to find another example establishes novelty.

## What the selected prototype can establish

The frozen plan uses unchanged RTL and host support already documented in the
[programmable I/O contract](archive/notes/programmable-io.md). `PAUSE` retains drives, RX can
be read while paused, TX can be supplied by the host, and `RESUME` continues
execution. The two alternatives are constructed immediate-write and STOP-commit
register models. Only observed bus STOP commits the latter; a loader STOP
aborts. There are no autonomous model timers.

This first experiment uses scripted host choices and LIMIT 128, which is
32,768 core clocks or 1.6384 ms at 20 MHz. It does not implement an unconstrained
human click or a keepalive policy. It does not test silicon, electrical behavior,
arbitrary I2C traffic, or controllers that cannot tolerate the declared stretch.
An output release after timeout/reset is an abort, not successful completion or
proof that the external controller recovered.

Both models are comparable only through their shared externally visible prefix.
Once a reply is selected and launched, the other interpretation is retired
from control; its retained state is historical evidence. It is not a valid
continuing simulation of how an independent controller would react to another
reply. Firmware fit, observed-event integrity, first-bit withholding, late-switch
refusal, and abort behavior remain experimental obligations. A successful
[review](archive/notes/semantic-breakpoint-review.md) would establish that bounded interaction;
originality would remain an engineering argument with the overlaps above.
