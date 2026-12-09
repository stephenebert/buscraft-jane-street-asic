# MCP23017 board preparation plan

This October 2, 2026 plan adapts the interrupt-effect demonstration to a
ULX3S v3.1.7 85F and three Pico H boards before purchase. Success means a
source-derived, cross-built and digitally tested implementation. It does not
mean that an assembled board has passed electrical or timing measurements.
The existing ASIC, EEPROM fixture and unrelated I2C work remain unchanged.

## Fixed acceptance conditions

1. A separate FPGA profile exposes resolved open-drain SDA/SCL, the P2 IRQ
   pad and an input-only P3 policy. Source-derived header/package assignments,
   reset and PLL-loss release, 20 MHz placement/routing and actual routed pad
   directions must pass. No invented header numbers or relaxed timing gate.
2. The actual portable C host and effect model run through this wrapper's
   public loader. The source-grounded portable controller receives its data
   through real simulated I2C pins. Old/fixed debugfs paths under faithful
   semantics must reproduce zero/one delivered notification. The preserving
   control must retain its stuck IRQ and must not be described as a repair.
   No-dump and no-event controls, ordinary fixed-model comparators, stale
   decisions, capture loss and timeout behavior must be checked. Retain ties
   and failures. Explicit digital service costs are not RP2040 execution time.
3. Policy must be staged before response launch and remain stable through the
   terminal falling edge. An expired choice must not emit a response. Capture
   age is included in timing decisions; buffer overflow and incomplete words
   cannot become valid observations. IRQ effects are checked independently
   against resolved pins, including the eighth falling SCL edge.
4. Host, controller and recorder firmware must cross-build using the existing
   pinned local SDK/toolchain, with bounded static memory and complete source
   and dependency notices. No code downloads or board programming are needed.
5. The eight-channel recorder keeps the existing 160 kB/16 ms acquisition
   budget. Its new channels are SDA, SCL, trigger, clock probe, DONE, IRQ,
   policy and reset. An incompatible old capture format must be rejected.
   Deliberately corrupted framing, IRQ edges and policy changes must fail
   their relevant acceptance checks.

## Wiring decision and remaining physical gates

The trial host uses GP28 as the policy output. Clock-ratio calibration uses a
separate input-only probe image and a separate, isolated wiring arrangement:
disconnect GP28 from policy before connecting it to the FPGA clock probe.
Never join these two push-pull outputs. Power down and isolate before changing
this connection or programming a board. Trial capture retains the recorder's
clock probe. The existing calibration program is reused unchanged.

The planned IRQ pad is GP19/F17; the policy input is GN19/G18, both on J2.
Final wiring must bind these to the independently checked profile map and
physical Pico header pins. A source review cannot confirm a seller's board
revision, header orientation or rail voltage. Those require inspection, then
isolated power-up, continuity/voltage checks and measured bus/IRQ timing.

The application remains a bounded port of historical Linux excerpts, with
explicit cache, lock and MCU transport shims. No full Linux execution,
hardware necessity, productivity improvement or award prediction is implied.
