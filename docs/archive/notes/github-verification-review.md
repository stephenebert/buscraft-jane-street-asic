# Public GitHub verification review

Reviewed 2026-10-04, using public HTTPS sources. No competitor simulations,
proofs, or hardware tests were rerun; no competitor code was executed.

**Yes: Loom demonstrates a distinctive, creative verification workflow.**
Combining established techniques into a useful method can be an engineering
contribution. This review does not establish first-ever novelty in the field,
and it makes no claim that our project is superior.

| Project | Revision inspected | Assessment |
|---|---|---|
| Loom | `fdaa854700d72615ca91ea426a8fd3ba22a669df`, 2026-09-29 | Strongest example: mutation feedback, differential checking, conditional isolation proofs, and a public bug ledger form an integrated workflow. |
| Tempo | `65e0a742c1f91ac730c137afea5e154287267d67`, 2026-09-19 | Distinctive evidence handling around model comparisons, architectural proofs, and functional gate simulation. |
| BitLoom | Unavailable | Historical indexed README describes a useful integrated approach; current implementation and revision could not be inspected. |

## Loom: a verification process that checks its own sensitivity

The [verification report][loom-report] documents separate, spec-only authoring
of RTL and the reference model. Source inspection confirms the comparison
infrastructure; it cannot independently establish the authors' session isolation.

Concrete implementation evidence:

- [Co-simulation code][loom-cosim] compares architectural observations cycle by
  cycle while running generated programs and host traffic.
- [Firmware test adapter][loom-fw] imports the same scenario bodies used on the
  model and supplies an RTL backend, including loading through the SPI pads.
- [Two-copy miter][loom-miter] compares one thread's state while other threads'
  inputs can differ. Its assumptions constrain interference through shared state
  and memory. The main isolation claim also requires quiet debug traffic.
- [Formal configuration][loom-iso] preserves expected-failure cases showing that
  broader isolation claims fail when the shared debug port is active.
- [Mutation runner][loom-mutator] uses a sequence of lint, co-simulation, and
  module tests. [Reporting code][loom-mut-report] separates simulation kills from
  lint kills and adjusts the denominator for documented equivalent mutants.

This is more informative than a list of passing tests: deliberately damaged RTL
tests the suite's ability to detect faults, and counterexamples qualify claims.

The strongest concrete example is [bug ledger row 11][loom-bugs]. A surviving
mutation led to a real disagreement between RTL and the model/specification in
host-written pending-memory state. The [regression][loom-regression] explicitly
uses `expect_fail` while the defect remains open. The public ledger is a strength
of the method; defect closure remains outstanding at this revision.

The report attributes 911 mutants and a 99.9% adjusted kill rate, excluding 60
documented equivalents, to a run on `d1ea0ac`. These are author-reported results,
not reproduced measurements. The README's older 823-mutant headline and broad
completion language should not override the newer open-defect record.

## Tempo: traceable evidence across verification levels

The [vector generator][tempo-vectors] builds 24,000 deterministic randomized
cycle comparisons using a Python interpreter. The [testbench][tempo-model-tb]
compares those expectations against the core. The generator presents instructions
directly; separate protocol tests exercise programs fetched through the wrapper.

The [runner][tempo-runner] records hashes for sources, firmware, oracle vectors,
transcripts, and PDK adapter metadata, with separate RTL and gate reports.
I compared downloaded pinned sources with the committed manifests: six source
hashes matched the RTL report and five matched the gate report. This checks
evidence binding only; it does not reproduce execution or validate every artifact.

Committed reports record [six RTL groups][tempo-rtl-result] and
[three gate groups][tempo-gate-result] passing.
The [formal report][tempo-formal-result] records 31 assertions proved using SAT
temporal induction. The actual [properties][tempo-properties] constrain initial
reset and check architectural invariants under arbitrary subsequent inputs.
Those recorded successes remain author-produced results.

The [scope documentation][tempo-scope] states important limits: gate simulation
uses a functional, zero-delay PDK adaptation without SDF; the proof covers core
invariants rather than complete ISA or protocol correctness. The practical
contribution is a reviewable chain connecting claims to exact inputs and outputs.

## BitLoom: historical documentation only

The search-indexed [primary README][bitloom] describes independent Python wire
models driven through the real SPI host, seeded payload/divider variation,
negative tests, host-visible debugging, and FIFO SAT checks bounded to 24 cycles.
Direct GitHub, API, and raw-file requests returned 404 during this review.
No current source, commit, or run result was verified; the cause of unavailability
is unknown. Its documented approach is useful, but cannot support stronger claims.

## Implication for another attempt

Evaluate a concrete verification workflow by the failures it exposes, the
assumptions it makes explicit, and the evidence a reviewer can reproduce.
Loom gives a strong positive example without requiring a new proof calculus.
Our small `causal_link` prototype is under evaluation; this comparison assigns
it no result, superiority, or field-novelty claim.

[loom-report]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/docs/VERIFICATION_REPORT.md
[loom-cosim]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/test/test_cosim.py
[loom-fw]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/test/test_fw.py
[loom-miter]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/formal/iso_miter.v
[loom-iso]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/formal/iso.sby
[loom-mutator]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/tools/mutate/runner.py
[loom-mut-report]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/tools/mutate/report.py
[loom-bugs]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/docs/BUGS.md#L17
[loom-regression]: https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/test/test_mem.py#L630
[tempo-vectors]: https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/test/model_vectors.py
[tempo-model-tb]: https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/test/model_tb.sv
[tempo-runner]: https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/test/run_tests.py
[tempo-rtl-result]: https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/reports/verification_rtl.json
[tempo-gate-result]: https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/reports/verification_gates.json
[tempo-formal-result]: https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/reports/core_formal.json
[tempo-properties]: https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/formal/core_properties.v
[tempo-scope]: https://github.com/satyaammu93/jane-street-asic-2026/blob/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator/test/README.md
[bitloom]: https://github.com/sheehanmunim/bitloom
