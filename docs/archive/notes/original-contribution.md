# A stronger contribution to investigate

Research date: September 19, 2026. Recommendation based on primary documentation and research papers, with no implementation or benchmark results yet.

Current status: not selected. A subsequent [originality audit](novelty-audit.md) applies a stricter requirement for an original mechanism and leaves architecture selection open.

## Recommendation

Design a programmable protocol ASIC together with a checker that establishes timing and pin-drive properties of its firmware before execution. Connect the checker's cycle-level execution model to the RTL through formal verification.

The potential contribution is an instruction set that makes useful protocol guarantees substantially easier to check automatically. This must be demonstrated against a PIO-style baseline. A timing analyzer added to an ordinary programmable engine would be a weaker result.

This is more promising than generic I2C fault injection because it addresses the difficulty of trusting every new protocol program loaded after fabrication. It also fits Jane Street's explicit interest in both unique functionality and novel verification methods. That is an assessment of fit, not a prediction of selection. [Competition brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)

## What an engineer would see

The engineer supplies a protocol binary and a contract describing permitted input behavior and required outputs. For a programmable SPI target, this could state minimum spacing between sampled clock edges, when response data must become valid, how long it must remain stable, and when the output must be released.

The tool checks the actual binary, independently of its assembler. It returns evidence for a precisely stated property, a concrete failing input trace, or an inconclusive result. A bounded check must report its cycle limit; passing it does not establish correctness for unlimited execution.

The demonstration deliberately changes an instruction to introduce a timing error. The checker identifies an input sequence that exposes the error, and that sequence reproduces the failure in RTL simulation. This demonstrates useful bug detection. Checker soundness and hardware correctness require separate evidence.

## Closest predecessors

| Existing work | What it already establishes | What our project would need to add |
| --- | --- | --- |
| [Raspberry Pi PIO](https://www.raspberrypi.com/documentation/pico-sdk/hardware.html#hardware_pio) | Programmable pin control and synchronized state machines. | A measurable benefit from designing the instruction set around automatic contract checking. |
| [XMOS timing tools](https://www.xmos.com/documentation/XM-001617-PC/html/) | Analysis of UART timing constraints, including checks during compilation. | More than predictable execution or compile-time timing checks. |
| [Foundational Verification of Running-Time Bounds for Interactive Programs, CPP 2026](https://adam.chlipala.net/papers/MetricsCPP26/MetricsCPP26.pdf) | Machine-checked interactive timing bounds through compilation to RISC-V. This timing work does not connect to verified hardware. | A narrow, cycle-level protocol model with both earliest and latest transitions, connected to our RTL. This paper's limitation does not establish an unexplored field. |
| [Proof-Carrying Hardware via IC3](https://arxiv.org/abs/1410.4507) and [Instruction-Level Abstraction](https://arxiv.org/abs/1801.01114) | Existing foundations for hardware proof validation and instruction-based hardware verification. | A useful application and measured architectural result, not a claim to invent these methods. |
| [ARTIQ RTIO](https://m-labs.hk/artiq/manual-legacy/rtio.html) | Timestamped I/O, timing-error reporting, and trace diagnostics. | Runtime timing diagnostics alone would not distinguish us. |

The search does not establish worldwide novelty. The defensible claim is a proposed combination with a concrete experiment, not a first invention.

## Architecture hypothesis

Start with one small programmable engine, writable instruction memory, bounded buffering, and explicit instructions for input sampling, waiting, and output changes. Investigate separating external waits from bounded computation and pin updates so timing obligations can be checked locally. This is a candidate design choice, not an established advantage over PIO.

Keep proof generation and checking on the host. Bind the result to the binary, configuration, initial state, hardware revision, and environmental assumptions. Load the program while the engine is halted and use readback to confirm that the deployed image matches the checked one.

Define instruction semantics independently from the RTL, then establish their cycle-by-cycle correspondence. Record the remaining trusted tools and assumptions. A certificate is useful only if its validation has a defensible correctness argument.

Initial timing properties apply at modeled sampling and output boundaries. Package-pin claims additionally depend on clock accuracy, synchronization, input stability, cell timing, and routing. Logical proofs cannot establish an absolute metastability bound. Physical timing checks remain necessary.

## First experiment and decision rule

1. Specify a UART transmitter and an input-dependent SPI target on the same engine. Include earliest and latest transition times, output enables, and explicit buffering assumptions. Keep I2C as the next protocol required for the full submission.
2. Build a small executable model and binary checker. Start with explicitly bounded checks. Produce replayable counterexamples for delayed output, premature release, and input-dependent timing errors. Include successful traces to rule out impossible input assumptions.
3. Compare the proposed instruction set with a minimal PIO-style execution model using identical workloads, contracts, and assumptions. Measure checking time, state-space size, manual annotations, and implementation effort. Predefine the workloads before optimizing either model.
4. Implement minimal RTL, verify its relationship to the model, and run synthesis and place and route. Report area and timing alongside verification benefits. Hardware cost comparisons require the same process, constraints, and comparable memory capacity.

Continue with this architecture only if it makes meaningful properties easier to establish while preserving useful protocol flexibility and physical fit. If the baseline checks just as easily, reconsider the custom ISA. A proof of one short waveform would not justify the full thesis.

## Alternative considered

A second candidate is an event scheduler that systematically varies the relative timing of otherwise valid SPI and UART traffic to expose firmware races on real boards. Its demo would find a deliberately seeded race, save a small reproducer, and rerun it against corrected firmware.

[CHESS](https://www.microsoft.com/en-us/research/publication/chess-a-systematic-testing-tool-for-concurrent-software/) already explores concurrent schedules, and [SDRacer](https://arxiv.org/abs/2305.17869) targets interrupt races in virtual platforms. The possible distinction is compact hardware for exploration through external interfaces. However, observed pin ordering cannot reveal every internal interrupt ordering, and PIO or FPGA fixtures can implement much of the same workflow. This currently offers a weaker reason to choose a custom ASIC. Keep it as an alternative rather than expanding the initial project to include both.
