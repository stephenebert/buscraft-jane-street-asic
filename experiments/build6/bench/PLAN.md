# Virtual bench acceptance criteria

Run the production four-engine images on eight digital pads. The independent
host clocks continue while the target is busy. No live Linux process, physical
board, analogue transceiver or external instrument participates.

1. Reuse the alternating HX711 fixture and step the host edge through 25
   phases of the 25 ns core period. Sample 625 edges per extracted view with
   10 ns of external delay in each direction. Require the correct bit at
   100 ns and at the late sample. Add 10 ns more to the return path as an
   intentionally out-of-budget control. Report that result separately.
2. Repeat the healthy, one-shot and wrong-address cases with simultaneous
   traffic. Use independent 5,001 ns HX711 and 1,001 ns SPI periods,
   10 ns each way, no pause in the core clock and no host loader traffic
   after arming. Check the sensor at 100 ns and just before falling clock.
   Decode actual SPI edges, the returned CRC and UART at nominal bit
   duration and at ±2% receiver bit duration. Require agreement across
   receive settings. A one-shot fault must raise exactly one alarm during
   overlapping traffic and recover. The deliberately broken mailbox must
   corrupt 13 of the 14 UART pairs while leaving SPI and the sensor correct.
3. Use extracted fast, typical and slow propagation delays. Retain every
   interconnect and cell delay arc, check all five memory models bit by
   bit, and record unsupported simulator timing checks separately. Static
   setup/hold analysis and sampled waveforms answer different questions.
   Simulation cannot establish board behavior, power integrity, analogue
   levels, oscillator quality, metastability rates or measured silicon margin.
