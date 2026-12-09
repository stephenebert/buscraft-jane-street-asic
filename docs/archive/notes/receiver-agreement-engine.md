# Receiver-agreement engine

September 19, 2026. Behavioral hypothesis retained for host analysis, no longer selected as the central ASIC contribution. No RTL, synthesis, physical timing, or bench results yet. See the subsequent [I2C experiment](i2c-host-experiment.md).

## The entry we could build

A general-purpose protocol emulator that also explains when different receivers would interpret the same waveform differently. It would report the pulse that separates their interpretations, the affected receiver parameters, and the resulting transactions. A selected scenario could then be reproduced through ordinary programmable signal generation.

This addresses a documented failure mechanism. TI describes a false clock pulse accepted by one I2C endpoint and rejected by another because their filters differ, causing desynchronization and a stuck bus. We did not discover this phenomenon. [TI SCPA069, section 2](https://www.ti.com/lit/pdf/scpa069)

The proposed contribution is a small execution architecture that avoids maintaining a separate running decoder for every modeled filter setting. The first mechanism is deliberately narrow enough to state exactly and check independently.

## The concrete reduction

Consider receivers with a stable-level filter threshold `theta` between 1 and `N` sampling ticks. Each receiver uses the same threshold on all monitored wires. A raw transition at `t` reaches the filtered input at `t + theta` if the new level lasts at least `theta` ticks; otherwise it is suppressed. A return to the existing filtered level emits no transition.

Observe the signal with `N` ticks of lookahead. For each raw transition, the monitor now knows its dwell time, capped at `N`. Reinterpret each receiver's accepted events at normalized time:

```
normalized_time = filtered_event_time - theta
```

Every surviving edge returns to its raw transition time. Since all wires share the same threshold within a receiver, relative ordering and simultaneous events are preserved. The parameter affects whether an edge exists, while its normalized time no longer depends on that parameter.

The engine can therefore store a threshold interval and one complete decoder state. A pulse of width `w` splits an interval only at `theta <= w`. Adjacent regions merge when their complete states agree again. Emitted observations must be compared and recorded before merging, since different final bits can emit different bytes and then reset into identical states.

This is a proof sketch for the reduction, supported by finite checks. It is not a machine-checked general theorem. Equality uses filter expiry before a simultaneous raw transition, so width exactly equal to the threshold is accepted.

## What was built and checked

[The experiment](../../../experiments/receiver_family.py) implements the reduction with a small SPI mode-0 decoder. An independent reference schedules cancelable filter deadlines for each concrete receiver and decodes its signals separately. Neither its deadline processing nor its SPI decoding calls the grouped implementation.

Run:

```sh
python3 experiments/receiver_family.py --output experiments/receiver_family_results.json
```

[Recorded results](../../../experiments/receiver_family_results.json):

| Synthetic input | Receiver thresholds | Peak live intervals | Outcome |
| --- | --- | --- | --- |
| Clean SPI exchange | 1 through 64 | 1 | Every receiver decodes `A5 3C`. |
| Same exchange with an extra clock pulse of width 32 | 1 through 64 | 2 | Thresholds 1 through 32 decode `A2 9E`; 33 through 64 decode `A5 3C`. |
| Increasing pulse widths | 1 through 64 | 64 | Interval fragmentation defeats compression; an eight-interval limit reports inconclusive. |

The glitch case identifies divergence at normalized tick 859. A monitor using maximum threshold 64 cannot report it before tick 923, and hardware processing may add further delay. All groups reconverge after chip select is released, while their different decoded histories remain recorded.

Validation covers all 4,096 three-wire histories lasting four ticks for thresholds 1 through 4, plus 500 seeded random histories. It compares final states, every normalized intermediate state, emitted bytes, and the first semantic split. Directed checks cover valid payloads, overflow, and different eighth-bit outputs whose states immediately reconverge.

The clean and glitch examples use 44 and 79 interpreter state visits versus 2,816 and 2,944 for an explicit normalized bank. These are operation counts, not measured speedups or area savings. They exclude buffering, interval splitting, comparisons, and hardware scheduling. The adverse example is part of the result, not an excluded workload.

## Where originality would reside

Symbolic monitoring is established. [SyMon](https://link.springer.com/chapter/10.1007/978-3-030-25540-4_30) reports parameter-conditioned results, while the [inverse method for parametric timed automata](https://lsv.ens-paris-saclay.fr/Publis/PAPERS/PDF/ACEF-rp08.pdf) identifies regions preserving trace behavior. [ngscopeclient](https://www.ngscopeclient.org/manual/Filters.html) already composes filters and protocol decoders.

Our candidate contribution is the hardware specialization: use bounded observation delay and common-delay normalization to eliminate separate filter timers, then run programmable protocol semantics over compact threshold intervals. The sources checked did not identify this exact small-chip architecture. That limited search does not prove it is a first invention.

This is now a concrete architecture hypothesis with a working reduction, rather than a feature name. Its competition case would depend on a routed implementation and a convincing real-board demonstration. Jane Street explicitly encourages unique functionality and verification approaches, but publishes no formula that predicts selection. [Competition brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)

## Hardware scope and limitations

The proposed chip needs a bounded edge-history buffer, pulse classifier, interval/state table, programmable transition engine, and divergence records. Its ordinary protocol engine must still generate and receive UART, SPI, I2C, and future protocols from loaded firmware. The Python decoder is fixed to SPI and does not yet demonstrate that programmability.

The compressed observer is delayed. It cannot use future pulse information to drive an earlier response on a live bus. Active emulation must select a concrete receiver configuration and use causal filtering, or operate within independently established protocol slack.

The reduction currently excludes different thresholds on different wires, independently drifting clocks, analog voltage thresholds, metastability, and absolute-time behavior not preserved by time translation. Results describe the specified receiver family; they do not reveal an arbitrary real device's hidden state.

Resource use is not always small. The stress test reaches 64 adjacent intervals but only eight distinct decoder states, exposing an opportunity for shared state records with separate interval membership. That improvement would still need interval storage and scheduling. Hardware must report capacity or throughput overflow explicitly.

## Next decisive milestone

Dedicated monitor RTL is deferred. First compare useful I2C diagnosis against
host analysis, including a normalized bank and nonadjacent state membership.
The [I2C experiment](i2c-host-experiment.md) provides a causal simulated failure
and a reproducible benchmark. Physical acquisition, real-device validation,
and a concrete application requirement must precede any positive hardware
decision. A slow Python implementation is not evidence that an ASIC is needed.
