# IHP 512 × 16 SRAM simulation model

The two Verilog files are unmodified IHP Open PDK sources. The 50 MHz design uses five instances of the same 512 × 16 model in RTL and functional gate simulations. Each of the [four engines](../../../src/flex_top_6.v) has its own [instruction SRAM](../../../src/flex_core.v), and all four share one [data SRAM](../../../src/shared_sram.v). Physical hardening instead resolves the foundry GDS, LEF and Liberty views from the PDK selected by LibreLane. The source license is Apache 2.0 and is included at the repository root.

[Foundry source at the verified revision](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13g2/libs.ref/sg13g2_sram/verilog)
