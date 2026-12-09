# Bounded causal frontier kernel

This is a feasibility kernel for a runtime-programmable four-state pure FSM.
It is not an I2C peripheral or a complete chip. Parameters must satisfy
`N >= 1`, `R >= 1`, `R <= 255`, `TW >= clog2(N+1)`, and `L >= 1`.

Program all 64 table entries while `enable=0`. The six-bit address is
`{state[1:0], old_pins[1:0], new_pins[1:0]}`. The four-bit result is
`{next_state[1:0], commanded_pull_low[1:0]}`. Pins are `{SCL,SDA}`. The
table has no reset initialization. `cfg_initial_state` is sampled on disabled
clock edges. Reset initializes state zero. Initial filtered pins are high and
all outputs release, regardless of any table entry.

Each enabled rising clock edge processes one logical tick, starting at zero.
The external release intent for that tick must be stable before the edge.
Filter expiration precedes new raw input at that tick. The kernel evaluates
aggregate command support, applies the common L-tick transport pipeline, and
resolves the bus. A raw change materializes and merges committed contexts,
then rebuilds at most two provisional transitions per region. Same-anchor
pin transitions execute one table lookup with both new pins.

`drive_low`, `raw`, and debug outputs after the edge describe the completed
tick. `debug_theta` selects a receiver from 1 through N. `debug_command` is
that receiver's current command, not its delayed applied drive. `debug_tick`
is the most recently completed logical tick. Debug ports are instrumentation.

At a raw change, more than R contiguous distinct complete contexts causes
`fault_capacity` immediately. The kernel does not silently drop contexts.
At would-be tick `2**TW-1`, it sets `fault_time` before executing that tick.
Anchor-plus-threshold comparisons have an extra carry bit, so deadlines near
the end of the representable run do not wrap early. Either fault is sticky
until reset or disable and releases both output drives. Fault/disabled `raw`
equals `ext_release`. Disabling also resets execution and the output pipeline.

All algorithm loops depend on R, L, two wires, or three phases, never N.
Bounds use `clog2(N+1)` bits. This first implementation uses parallel
combinational splitting, dynamic region writes, and multiple LUT read ports.
Those choices may be expensive and slow. Simulation and synthesis are needed
before making any performance or area claim. The external-intent interface is
a digital bus-resolution model, not an analog pad interface or synchronizer.
It supplies the external driver's intent separately. A physical open-drain pin
cannot reveal that intent while this chip pulls the line low. Connecting the
observed pad directly to `ext_release` would not preserve these semantics.
A physical wrapper and its reference model must instead use observed raw pins
with a declared common input sampling/synchronizer latency, and measure pad and
output timing. Common input transport latency shifts sustained-edge response
time, but preserves sampled pulse widths and the pulse rejection threshold.

Initial synthesis check, default N=8/R=4/TW=12/L=1 with debug ports and the
runtime table retained: Yosys `proc; opt; check -assert` reports no problems,
and explicit selections find no inferred latches. Icarus accepts the module.
Mapping with the local `sg13cmos5l_stdcell_typ_1p20V_25C.lib` gives 8,198 cells,
including 524 flip-flops, and 113,678.397 Liberty area units. This used
`synth`, `dfflibmap`, and `abc` with the same library; mapped `check -assert`
also passes. These are initial cell-mapping results, not routed area or timing.

The independently authored `frontier_kernel_tb.v` deadline-bank oracle passes
N=4/L=1 exhaustive histories and 64 random tables, plus N=4/L=3, N=8/L=2,
N=64/L=1, N=64/L=7, and N=1/L=1. It checks all selected contexts, the bus,
transport delay, timestamp boundaries, and exact same-edge capacity faults.
