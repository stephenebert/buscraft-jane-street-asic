# Originality audit

September 19, 2026. This document preserves the initial audit. Architecture selection remains open.

Latest work: [causal sharing for active peripherals](causal-frontier.md) has an
exact restricted algorithm and independent behavioral comparisons, but the
[hardware](frontier-hardware.md) and [transition-cache](transition-cache-comparison.md)
comparisons do not support it as the main ASIC contribution. It is set aside
in that role. The interacting-peripheral witnesses remain useful; they do not
establish an original architecture or a complete chip result.

Subsequent work: the [receiver-agreement proposal](receiver-agreement-engine.md) now defines a specific timing reduction and reports an independently checked behavioral experiment. This audit preserves the earlier findings; the prototype does not establish worldwide novelty.

The subsequent [I2C host experiment](i2c-host-experiment.md) demotes the on-chip
monitor from the central submission thesis. Generic shared execution has close
precedents in [comparative and concurrent simulation](https://link.springer.com/article/10.1007/BF00137248)
and [delta execution](https://damorim.github.io/publications/hotdep2007.pdf).
Timing normalization may support a narrow specialization, but software speedups
and a known bus-fault demonstration do not establish architectural originality.

The [subsequent architecture search](architecture-search.md) records rejected
prepared-response, pooled-event, and virtual I2C controller proposals, including
the stronger baselines that undermine their proposed advantages.

## Result

The current research has not established a clearly original central contribution. The proposed binary timing checker could be useful engineering, but its relationship to established timing analysis and hardware verification is too close to treat it as the project's invention.

Originality remains a requirement. A distinctive name, a new combination of familiar features, or moving software onto a small ASIC does not by itself meet it. Conversely, the fact that an FPGA could implement an idea does not disqualify it: the relevant questions concern its mechanism and useful advantage over the closest existing approach.

## Ideas examined and reasons for withholding a novelty claim

| Candidate | Closest evidence | Assessment |
| --- | --- | --- |
| One protocol description can generate signals, receive data, or interpret a capture. | [ProtoLang, June 2026](https://arxiv.org/abs/2606.13659) describes one specification for driving hardware and reconstructing transactions from waveforms. | This broad capability is already described. A new language alone is insufficient. |
| Execute several possible timed protocol behaviors and prune those inconsistent with inputs. | [US5555434A, 1996](https://patents.google.com/patent/US5555434A/en) describes timed signal representations, unspecified values, alternatives, and unification with external I/O. It expects a unique surviving behavior. | Persistent ambiguity and efficient merging remain narrower questions. The broad execution model has a direct predecessor. This is a comparison of a technical disclosure, not a patent-law conclusion or evidence of fabricated hardware. |
| Identify a peripheral from candidate behaviors, then emulate the survivor. | [Family-Based Fingerprint Analysis](https://damascenodiego.github.io/assets/pdf/fvaanfs2022_damascenostruber.pdf) combines behavioral families and identification. [Learning from Difference](https://www.cs.le.ac.uk/people/mm789/pub/mousavi-splc-2019.pdf) describes succinct family models. | Learning and sharing related behavior are established. No distinct new hardware mechanism has been identified. |
| Delay choosing a peripheral identity until its replies must differ. | Candidate-state tracking and output-based pruning follow established family-model methods. | One physical host receives one concrete reply. Incompatible futures must then be discarded, so this cannot test all host futures in one run. |
| Add deadline scheduling and debugging to PIO-like engines. | A public competition project, [BitLoom](https://github.com/sheehanmunim/bitloom), already describes deadline scheduling, timestamp capture, and debug state. | An especially weak route to distinction within this competition. Its published claims have not been independently validated here. |

## An unresolved problem worth investigating

Can a small programmable engine expose the first point where different receiver models interpret the same waveform differently, while tracking whole ranges of receiver parameters efficiently?

The underlying failure is real and already known. TI describes a 60 ns false clock pulse seen by a controller with a 50 ns filter but rejected by a target with a 70 ns filter. Their bit counts diverge, potentially leaving the bus stuck. [TI SCPA069, section 2](https://www.ti.com/lit/pdf/scpa069)

A proposed experiment would load receiver models, capture one signal sequence, and produce two different decoded histories plus the parameter regions that generate them. An active emulator could then reproduce a selected history on a test board. It would retain ordinary programmable UART, SPI, and I2C operation.

One possible mechanism groups parameter values sharing the same complete decoder state. Incoming events split groups only where their interpretations differ; equivalent states can merge again. Finite memory requires a declared capacity and an explicit inconclusive result on overflow. Exact pulse measurements, model fidelity, and physical timing resolution cannot be assumed.

This mechanism is not established as new. [Parametric timed monitoring](https://doi.org/10.1145/3749848) already uses symbolic state sets to handle uncertain observations. [ngscopeclient](https://www.ngscopeclient.org/manual/Filters.html) already composes signal filters and protocol decoders. Those are necessary comparisons, alongside a bank of ordinary decoders. Merely running two filters and comparing decoded bytes is insufficient.

## Evidence needed before choosing a concept

Write the exact operation the new hardware performs, identify the closest predecessor, and specify the measurable difference. For the receiver question, this would require a state representation or update algorithm with a useful resource or latency advantage, followed by a prototype that both exposes a real disagreement and survives adversarial state growth.

Until that work succeeds, this is an open invention problem. No candidate in this document should be described as a first invention or a likely competition winner.
