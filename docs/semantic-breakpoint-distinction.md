# What distinguishes the peripheral breakpoint?

September 27, 2026. Follow-up to the [initial source review](semantic-breakpoint-prior-art.md)
and the completed [EEPROM driver demonstration](eeprom-breakpoint-review.md).
This is a source comparison, not another experiment or a claim of first invention.

**Contribution:** a time-aware peripheral disagreement breakpoint. Two stateful
device interpretations consume the same observed I2C history until selection.
A 58-word frontend on the unchanged ASIC holds before their first conflicting
reply; scripted selection continues the pending transaction. The host advances
device time and rejects stale choices within the declared timing bounds.
Unmodified historical Zephyr functions in a native harness demonstrate why this
matters: an instant-ready mock hides a retry defect that a busy EEPROM exposes.

This is a concrete application of established comparison and output-mediation
techniques. The comparison below makes its distinction inspectable. It does
not establish a new general method, exclusive hardware capability, or that no
equivalent exists elsewhere.

## A stronger predecessor changes the broad claim

Hosek and Cadar's **Mx**, published at ICSE 2013, substantially precedes the
general compare-before-output, select, and continue pattern. Its monitor waits
for both software versions at system calls, compares call types and arguments
(including pointed-to values), and handles divergence before external execution.
Its non-crashing divergence policy discards one version, normally the old one.
Selection belongs to the runtime policy; an interactive developer choice is
not documented. See [the primary paper](https://srg.doc.ic.ac.uk/files/papers/mx-icse-13.pdf),
section II, printed p. 613, and sections IV-A/B, pp. 614–615.

Consequently, **we do not claim to have invented comparing alternatives before
their effects, choosing a behavior, or retiring the alternative**. The earlier
review's failure to locate a complete generic predecessor must not be used as
support for such a claim. Mx's peripheral application and timed pending-response
policy are not established by those sections; adding I2C alone would still be
a weak originality argument.

The useful engineering detail is that pausing communication does not necessarily
pause a device. In our example, EEPROM programming can finish while SCL is held,
making the original NACK choice obsolete. Rechecking it is necessary for a
faithful breakpoint. Freshness checking itself is established engineering;
its role here explains the integration rather than proving a new technique.

## Closest systems: actual behavior and the remaining difference

These are findings about the cited paths and revisions. A missing example is
not evidence that an extensible system cannot implement one. None of the
external tools was built, benchmarked or tested on hardware in this review.

| System and inspected primary source | Established overlap | Difference in the inspected application |
| --- | --- | --- |
| Mx, [ICSE 2013 paper](https://srg.doc.ic.ac.uk/files/papers/mx-icse-13.pdf), sections II and IV | Paired execution, comparison before external effects, runtime selection and continuation. | Software-update availability; no documented timed I2C pending-response workflow. This is a strong generic predecessor. |
| QEMU COLO, commit `81ce3a8`, [design](https://github.com/qemu/qemu/blob/81ce3a87737aa50716c42db8886082d12783e0a1/docs/system/qemu-colo.rst#L14-L39), [comparison](https://github.com/qemu/qemu/blob/81ce3a87737aa50716c42db8886082d12783e0a1/net/colo-compare.c#L664-L694), [flush policy](https://github.com/qemu/qemu/blob/81ce3a87737aa50716c42db8886082d12783e0a1/net/colo-compare.c#L1329-L1348) | Common requests reach two VMs; differing output is withheld. Checkpoint handling sends primary packets and drops secondary packets. | Its policy repairs replication toward the primary, rather than selecting either device interpretation to examine a driver assumption. |
| Corelis CAS-1000-I2C/E, [official manual, edition 15, August 2021](https://www.corelis.com/downloads/busanalyzers/CAS-1000-I2C-E-Users-Manual-Edition-15.pdf), printed pp. 253, 257, 267, 272 | Master-script breakpoints and stepping; slave data buffers; programmable stretch before acknowledgment. | The described slave window cannot pause a running slave. Its stretch macro selects a byte position and duration, rather than model disagreement and chosen continuation. This does not cover undisclosed APIs or later products. |
| Facedancer, commit `9f12988`, [proxy response path](https://github.com/greatscottgadgets/facedancer/blob/9f1298856e8ec6871cca995ded3076ab89dd72cd/facedancer/proxy.py#L206-L252), [filter contract](https://github.com/greatscottgadgets/facedancer/blob/9f1298856e8ec6871cca995ded3076ab89dd72cd/facedancer/filters/base.py#L95-L109) | Software can inspect, replace or suppress a USB reply before forwarding it to the attached host. | These paths use a proxied device and filter chain; no paired semantic histories or expiring choice policy was located. A custom filter remains a credible implementation route. |
| avatar2, commit `56a90cf`, [forwarded read](https://github.com/avatartwo/avatar2/blob/56a90cfe738886236dcbc3653756bdbdec6aaf92/avatar2/avatar2.py#L427-L472), [peripheral callbacks](https://github.com/avatartwo/avatar2/blob/56a90cfe738886236dcbc3653756bdbdec6aaf92/avatar2/peripherals/avatar_peripheral.py#L41-L94), [orchestrator](https://github.com/avatartwo/avatar2/blob/56a90cfe738886236dcbc3653756bdbdec6aaf92/avatar2/plugins/orchestrator.py#L49-L83) | Python peripherals determine a response before it is sent; breakpoint orchestration transfers execution between targets. | Those facilities are strong building blocks. The inspected paths do not implement the paired peripheral choice and timed authorization demonstrated here. |
| Renode, commit `c43b4d1`, [differential execution comparator](https://github.com/renode/renode/blob/c43b4d1d8d981d1fadcd17baab93f343b3826ba2/tools/gdb_compare/gdb_compare.py#L516-L654); infrastructure `c47c11a`, [read hook](https://github.com/renode/renode-infrastructure/blob/c47c11a68db3292e0c1c49bd48b4c5658af382c0/src/Emulator/Main/Peripherals/Bus/Wrappers/ReadHookWrapper.cs#L23-L30) | Execution comparison with restart-based localization; a bus read hook can replace a returned value. | The comparator diagnoses separate executions after progress. It does not choose a device model for the same pending controller transaction. A composed hook-based implementation was not tested. |

Public competition-like repositories have substantial overlapping machinery:

| Repository at inspected revision | Implemented or documented behavior | Bounded finding |
| --- | --- | --- |
| Tempo, `65e0a74`: [firmware](https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/firmware/README.md#L69-L99), [core](https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/src/tempo_core.v#L56-L150), [host](https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/software/host.py#L54-L74) | I2C controller firmware holds SCL low at FIFO stalls; a counter advances during stalls; host software moves bytes. External stop/HALT instead releases pads, as its [architecture](https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/docs/architecture.md#L13-L20) explains. | Strongest adjacent competition engine. These are plausible building blocks for the host policy; the inspected sources do not provide the completed paired-model example. No port or superiority benchmark was performed. |
| GP_PAE, `621f432`: [sequencer](https://github.com/sjrai007/gp_pae/blob/621f4326131681d3d76320b83e9d14375961ce3a/hardcaml/lib/sequencer.ml#L124-L284), [protocol design status](https://github.com/sjrai007/gp_pae/blob/621f4326131681d3d76320b83e9d14375961ce3a/hardcaml/lib/protocols/DESIGN.md#L10-L12) | Blocking host transfers and retained lane state are implemented. The referenced I2C protocol document identifies itself as design-only. | No complete paired-model workflow was located. The programmable engine's ability to support one remains open. |
| ProtocolGremlin, `79aa13f`: [I2C slave model](https://github.com/Vedant817/ProtocolGremlin/blob/79aa13f2610650bbae8e0f807b6ef5b644ec9daf/tools/i2c_model.py#L537-L636), [pipeline model](https://github.com/Vedant817/ProtocolGremlin/blob/79aa13f2610650bbae8e0f807b6ef5b644ec9daf/tools/pipeline_model.py#L5-L36) | A stateful Python reference slave model with programmable stretching, and input-dependent transformation/echo. The slave drives its ACK when beginning the stretch. | This single-model path differs from leaving SDA released until disagreement is resolved. No paired model selection or stale-choice authorization was located in the inspected paths. |

BitLoom's current repository and attempted implementation URLs returned 404.
Only the historically cached README at `30389e5` was available to the review;
it describes blocking FIFOs and timing/debug facilities. It is **not** counted
as a current implementation comparison. The [earlier review](three-candidate-originality-review.md)
records that historical source.

Two additional primary documentation leads were checked. MIMIC's pinned
[I2C timing](https://github.com/aegion-dynamic/mimic-docs/blob/18fb178f3f4cb3d3129f4ce68959b1c04b162408/Mimic-Docs/src/I2C_TIMING.md),
[sensor API](https://github.com/aegion-dynamic/mimic-docs/blob/18fb178f3f4cb3d3129f4ce68959b1c04b162408/Mimic-Docs/src/SENSOR_BASE.md),
and [synchronization](https://github.com/aegion-dynamic/mimic-docs/blob/18fb178f3f4cb3d3129f4ce68959b1c04b162408/Mimic-Docs/src/HIL_SYNC.md)
documents describe host-fed replies, clock stretching, model callbacks and time
synchronization; its firmware was not inspected. LabWired's pinned
[golden-reference procedure](https://github.com/w1ne/labwired-core/blob/b11803c5bb605547a82ea6e812f475300c7dd707/docs/golden_reference.md)
describes captured hardware trace comparison, not same-transaction reply
selection. Documentation alone does not verify either system's implementation.

## Evidence for our particular contribution

The implementation is already present; this review does not add a feature to
manufacture a difference. The [recorded result](../results/eeprom_breakpoint.json)
binds the frozen experiment to `6ee173c`. Its 18 passing cases include eight
comparisons with ordinary fixed-model emulation and six controls.

| Obligation | Implementation and recorded evidence |
| --- | --- |
| Both interpretations follow the same actual history until selection. | `EepromSession.observe_*` in [the model](../experiments/eeprom_breakpoint.py) consumes received bytes and observed boundaries; the independent saved-trace audit matches 104 model-input bytes. |
| No disputed reply escapes before authorization. | `Experiment.respond` and `WireObserver` in [the public-pin bench](../test/test_eeprom_breakpoint.py) check the hold and released SDA. `early_ack_rejected` deliberately launches an ungranted ACK and is rejected. |
| Selection completes the pending attempt with the chosen interpretation. | Eight `paired_*` cases cover both choices, old/fixed native helpers and two hold lengths; all match the decoded transactions and software outcomes of their fixed-model baselines. The alternative is retired, not treated as a valid later counterfactual. |
| Holding the bus does not freeze programming. | `EepromModel.advance`, `authorize` and `mark_launched` update time and recheck pending responses. In `stale_choice_rejected`, a 40,000-clock hold lets the busy model finish programming, leaving both models agreeing on `CA`; the old ACK/NACK proposal is refused before release. |
| It explains a real driver assumption. | The instant-ready model makes old and fixed Zephyr helpers succeed. The busy model with declared scheduler oversleep exposes the old missed retry; the fixed helper retries successfully. See the [upstream fix](https://github.com/zephyrproject-rtos/zephyr/commit/62a13fb03b84ab618e6f2a26e36b90d2fcddfb83) and [application review](eeprom-breakpoint-review.md). |

The time-aware launch check uses a conservative 256-clock guard for this
fixture's controller timing. It is not a universal expiration guarantee for
arbitrary controllers. Selection is scripted, message framing is assisted,
and stale rejection aborts the test session; automatic regeneration of a fresh
proposal and recovery after refusal are not demonstrated. The timer is modeled
device time in RTL simulation, not measured wall-clock or silicon behavior.

The ordinary baselines find the same defect. The demonstrated benefit is an
inspectable explanation at the first conflicting response plus chosen
continuation, not increased detection power or measured developer productivity.
The native harness does not run a complete Zephyr system. Physical operation
and human-speed interaction remain unmeasured.

Subsequent evidence: the [report-assisted diagnostic pilot](archive/reviews/diagnostic-pilot-review.md)
gave both ordinary-emulator and breakpoint conditions identical common source,
aligned traffic and state observations. Both participants in each condition
scored 16/16. This supplies no demonstrated added diagnostic accuracy on that
task and does not measure human productivity or live interaction.

## What would defeat or strengthen the claim?

A published tool already demonstrating this timed peripheral interaction
would defeat a first-integration claim. We are not making that claim now.
Finding one would require credit and a revised comparison, not discarding a
working implementation. Generic programmable callbacks establish feasibility
elsewhere; a completed example establishes a stronger predecessor.

The small falsification experiment has already been performed: compare the
selected branch with ordinary fixed-model runs, deliberately release a reply
early, and delay selection until its premise expires. A branch mismatch,
unnoticed early response, or accepted stale choice would invalidate the
demonstrated correctness claim. All recorded controls passed. They do not
test whether developers diagnose problems faster; that would require a separate
usability comparison and should not be inferred from this experiment.

Use this claim in a submission:

> We demonstrate a time-aware peripheral disagreement breakpoint in RTL
> simulation of a tiny programmable ASIC. Two device interpretations follow
> the observed bus history;
> the frontend holds their first conflicting reply for scripted selection, while
> the host rejects choices invalidated by advancing device time. An authentic
> EEPROM driver regression shows the assumption it exposes, with fixed-model
> baselines and deliberate failure controls.

This is a specific, demonstrated engineering contribution. Its originality is
an argument about the application and integration, with named precedents. It
does not establish a new comparison architecture, universal uniqueness,
special-silicon necessity, or a competition outcome.

## Review provenance

The [source manifest](../results/semantic_breakpoint_prior_art.json) records
full commits, public URLs, inspected sections, retrieved-file hashes, search
queries, unavailable sources and the existing project-evidence hashes. Source
snapshots are local, ignored research material under
`build/semantic-originality-review-20260927/`; upstream code and vendor PDFs
are not redistributed in this contribution. Retrieval UTC dates can be the
following day because the review date uses America/Los_Angeles.

This was a targeted counterexample search across differential execution,
peripheral interception, I2C tools and adjacent public competition repositories.
It is not an exhaustive GitHub, literature or patent search. Pinned code improves
repeatability of these observations; it cannot turn absence from inspected
paths into proof of global absence.
