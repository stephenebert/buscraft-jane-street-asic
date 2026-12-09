# Functional simulator compatibility amendment

Recorded November 24, 2026, after the separately committed protocol plan
`cfba5131ab1ed2e256ec34855a9d95e526f2e9e0` and before any successful
Verilator gate execution with the adapter described here. The protocol cases,
acceptance windows and unsupported operations in that plan are unchanged.

## Observed preparation failures

The first native Icarus smoke attempt accepted the PS/2 byte on both RTL engine
placements, but its two gate processes reached the 240-second runtime guard
without a verdict. Their source snapshots, logs and failure records are kept.

Verilator 5.053 compiled the unchanged routed netlist and IHP functional models,
but the gate loader did not acknowledge its first request. An explicit reset
pulse did not fix it. Inspection of generated C++ found that
`delayed_RESET_B` in the used flop model had an initializer and reads, but no
driver from the model's `$recrem` timing-check output. The source cell uses
that delayed signal as its functional reset. In Icarus, the zero-delay signal
follows the reset pin. All 4,799 flops in this netlist are of type
`sg13cmos5l_dfrbpq_1`.

These are retained simulator-preparation failures, not successful protocol
tests and not evidence of a chip defect. The original hardware and model hashes
remain the trust anchors.

## Allowed testbench adapter and checks

For Verilator functional gates only, a separate testbench support module may
connect the model's `delayed_RESET_B` to its `RESET_B` pin. Prefer an explicit
SystemVerilog binding to the used cell type, without editing the cell-model
file or the netlist. This supplies the zero-delay functional alias normally
produced by the timing-check construct. Do not bypass loader handshakes,
initialize internal program memory, force protocol outputs, alter flop data or
clock inputs, or change the DUT RTL.

Before accepting adapted gate runs:

1. Exercise the original single-cell model on Icarus with reset assertions and
   releases both at and between clock edges and changing D values. Compare its
   observed Q with the alias-equipped cell, and with Verilator's alias-equipped
   cell, using the same deterministic stimulus. Preserve complete stimuli,
   outputs, source hashes, compiler commands and failures. This is a bounded
   functional compatibility check, not a proof of analog or four-state behavior.
2. Run an ordinary PS/2 frame through the public loader on the original Icarus
   gate model with a longer runtime allowance, and compare the resulting pin
   trace with the adapted Verilator gate run. Preserve any mismatch or timeout.
3. Hash and retain the adapter separately, alongside the unchanged original
   netlist and both cell-model files. Mark each run's simulator and adapter use.

Verilator's ignored zero-delay specify paths are disclosed. These experiments
continue to use functional gates without SDF or timing checks. They add no
claim about propagation delay, metastability, pads, a board or fabricated
silicon. The separate 100 ns HX711 study retains its own simulator and evidence.
