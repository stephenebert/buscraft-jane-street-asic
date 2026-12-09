# Programmable baseline comparison

September 19, 2026. Read-only review of public BitLoom commit
[`30389e529ee6177781e8bd4e583f9d15afb962ac`](https://github.com/sheehanmunim/bitloom/tree/30389e529ee6177781e8bd4e583f9d15afb962ac),
dated September 16. No repository code was executed. These comparison questions
do not establish originality for our project.

BitLoom implements three programmable engines, shared 64×16 flip-flop program
memory, input-dependent WAIT/JMP instructions, deadlines, FIFOs, timestamp
capture, and tested step/EXEC/register readback. Some documentation still says
four engines. Its public [GDS, precheck and gate-level jobs](https://github.com/sheehanmunim/bitloom/actions/runs/35142555105)
passed. The [README](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/README.md)
reports 26.8K standard cells and 0.40 mm² for three engines; those are
author-reported figures, not independently inspected physical artifacts.

The [precheck action in that run](https://github.com/sheehanmunim/bitloom/actions/runs/35142555105/job/104985551631)
took 2h04m24s, including a quiet interval of 1h50m57s between connectivity setup
and the next rules-stage message, then completed successfully. Its
[PDK installer](https://github.com/TinyTapeout/tt-gds-action/blob/3412659307918422f3f0727917cf9b499aaca588/install_sg13cmos5l.sh)
pins the same IHP revision `2bbec755dc67ca3db0261c3d6163e15735d66710` as ours.
Both flows use Nixpkgs `cee01fe2c16da2d972b56c595d96b53fdd8ecc3f`, whose
[KLayout package is 0.30.4-1](https://github.com/NixOS/nixpkgs/blob/cee01fe2c16da2d972b56c595d96b53fdd8ecc3f/pkgs/applications/misc/klayout/default.nix).
Its support-tools revision differs from ours: the
[intervening changes](https://github.com/TinyTapeout/tt-support-tools/compare/da63c9927411e3aca350977d653d24bbf5bca972...f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e)
add SRAM/DigiBnd to allowed precheck layers and update unrelated test-build CI,
without changing the connectivity invocation or Nix pin. This is evidence that
a long quiet interval can complete, not a runtime prediction for our different
design or evidence of equal checking complexity.

Our hardware currently supports programmable output with a UART transmitter
example. Our [SPI response result](spi-response-experiment.md) is an executable
specification only. There is no fair matched area comparison yet.

1. **What is the complete external-input-to-response latency?**
   BitLoom's registered fetch imposes a minimum two-clock instruction tick.
   Its unfiltered input path also includes a registered filter-selection stage
   after the two synchronizer flops, so synchronizer latency alone understates
   the complete response path. The shipped programmable SPI firmware is a
   master; the SPI target host interface is fixed RTL. This review found no
   equivalent final-command-bit response benchmark. Run the same eight-bit
   command followed immediately by a dependent response across input phase and
   duty cycle, with matching setup requirements. Compare absolute nanoseconds
   and core clocks, including every pipeline stage. Absence of that test does
   not establish inability to perform the workload.
   [Input pipeline](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/src/project.v#L61),
   [instruction timing](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/src/bitloom_sm.v#L194).

2. **When does capture stop representing the physical edge stream faithfully?**
   Capture is a six-instruction WAIT/IN-time/PUSH loop with a four-word FIFO.
   PUSH blocks when full; physical edges can continue while execution stalls.
   The capture test deliberately leaves 300 ticks between pulses for host
   draining. It verifies pulse-width differences, not arbitrary-phase absolute
   timestamp accuracy or overload behavior. The formal check covers FIFO
   invariants for 24 cycles, not end-to-end capture completeness. A matched
   experiment should measure sustainable capture rate, timestamp error, and
   detectable versus silent loss under identical host-service interruptions.
   [Capture program](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/programs/edge_capture.pio),
   [capture test](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/test/test.py#L433),
   [formal scope](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/formal/check.ys).

3. **Can another instruction-memory organization improve a matched reactive workload?**
   Shared storage feeds separate engine read paths and host readback. BitLoom's
   source identifies the read mux as the reason for registered fetch and the
   two-clock instruction minimum. Compare program storage, read/decode logic,
   routed area and response latency with equal engine count, protocol behavior,
   FIFOs and debug facilities. Our smaller one-engine output sequencer omits
   substantial functionality, so comparing total cell counts would not isolate
   an architectural advantage.
   [Memory implementation](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/src/project.v#L93),
   [documented bottleneck](https://github.com/sheehanmunim/bitloom/blob/30389e529ee6177781e8bd4e583f9d15afb962ac/src/bitloom_sm.v#L10).
