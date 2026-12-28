# Buscraft source map

The [project configuration](../info.yaml) selects the [four RTL files](../src/README.md) for the 50 MHz chip. The top retains the name `tt_um_stephen_ebert_flex6` for compatibility. Use the `flex-quad-wide-v1` profile.

| Task | Files to open |
|---|---|
| Trace a pin to an engine | [Top and routing](../src/flex_top_6.v), [core](../src/flex_core.v), [loader](../src/flex_loader.v), [shared SRAM](../src/shared_sram.v) |
| Write and load firmware | [Instruction set](isa.md), [assembler](../tools/protocol_program.py), [profiles](../tools/hardware_profile.py), [host driver](../demo/asic-bringup/diagnostic_host.py) |
| Run [Modbus at 50 MHz](../README.md#run-the-modbus-example) | [Firmware](../examples/build7/modbus.py), [testbench](../examples/build7/modbus_tb.sv), [runner](../examples/build7/run.py), [decoder](../examples/build7/decode.py) |
| Run another program | [Examples](../examples/README.md) and [RTL and gate commands](build-and-bringup.md) |
| Check the implementation | [Pin tests](../test/README.md), [independent model](../test/build7_reference/), [engine and loader proof](../test/build7_isa_proof/), [whole-chip proof](../test/build7_whole/), [RTL-to-gate equivalence](../results/build7/equivalence.json), [HX711 timing audit](../experiments/build7/timing_audit/) |
| Check the Linux, four-device and single-engine tests | [Recordings, sources and offline replays](../evidence/README.md), [one command for all three archives](../evidence/verify.py) |
| Trace a reported result | [Experiment sources](../experiments/README.md), [recordings](../results/build7/README.md), [verification tools](../tools/README.md) |
| Reproduce the layout | [Build inputs and routing repair](build-and-bringup.md#layout), [hosted run](submission-provenance.md), [GDS and checksums](current-release.md#physical-implementation) |

## Earlier work

The [design history](archive/README.md) identifies older chips and release tags. The [results table](results.md) shows which tests ran again on the final design.
