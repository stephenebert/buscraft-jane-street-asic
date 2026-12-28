# Buscraft RTL sources

[The project configuration](../info.yaml) selects four Verilog modules. Start with [the instruction and loader reference](../docs/isa.md).

| Selected file | Purpose |
|---|---|
| [flex_top_6.v](flex_top_6.v) | Top, bank selection, reset and pad ownership. The 40 MHz four-engine design used the same module name. |
| [flex_core.v](flex_core.v) | Instruction SRAM, fetch and execution. |
| [flex_loader.v](flex_loader.v) | Per-engine commands, identity, readback and route updates. |
| [shared_sram.v](shared_sram.v) | Startup clear and four fixed data slots. |

The [qualification list](../experiments/build7/qualification-inputs.sha256) includes the physical configuration and constraints. The separate `project.v`, `programmable_output.v`, `flex_top.v` and `flex_top_512.v` remain here for [historical test fixtures](../docs/archive/README.md). They are excluded from the submitted top.
