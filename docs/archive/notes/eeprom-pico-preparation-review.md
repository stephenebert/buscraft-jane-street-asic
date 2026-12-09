# EEPROM Pico preparation result

September 27, 2026. **The firmware preparation gate passes. No board has been
programmed or measured.** Source commit
`f86b7e00d8bcb87fe27a8df16461c46a7def8f9e` supplies the separate C model host,
hardware-I2C smoke controller and finite passive recorder. The
[predeclared plan](../peripherals/eeprom-pico-preparation-plan.md),
[implementation and commands](../../../demo/eeprom-pico/README.md) and
machine-readable record (`results/eeprom_pico_preparation.json`, not included) distinguish
local evidence from the remaining physical work.

The purpose is practical preparation for the existing EEPROM breakpoint:
observe a write, stop where instant-ready and timed-programming interpretations
first disagree, and continue using the prearmed choice. It adds neither ASIC
instructions nor a new novelty claim. The controller is SDK smoke code, not the
historical Zephyr helpers; their source-backed native experiment remains intact.

## What passed

| Check | Evidence and limit |
| --- | --- |
| Portable C model | 12 native tests, 471 operation/state comparisons against the unchanged Python model; covers token replacement/consumption, stale timing, selection, retired state and abort |
| Public-pin host integration | 12 cases through actual ASIC RTL with declared digital GPIO/capture costs; no RP2040 instructions or I2C peripheral simulation |
| Conventional comparison | Both paired personalities reproduce the fixed-model bytes and ACKs; comparison adds a 200 us hold in the declared schedule |
| Capture decoder | Four synthetic groups, 11 fixtures: two valid traces and nine integrity/status/profile rejections; no measured bus data |
| Cross-compilation | Eight ELF/BIN/UF2 image sets using the pinned SDK/TinyUSB/Arm tools; compiler warnings treated as errors |
| Dependency notices | 12 notice files covering all eight maps/dependency sets and 24 firmware artifacts; six separate packaging acceptance/refusal controls |
| Runner/artifact checks | Three refusal controls, committed input hashes, identical generated 58-word headers in native/ARM builds, and inspection of the four assembled PIO instructions |
| Preservation | 99 frozen files remain byte-identical, including 71 prior tracked result files, production RTL, FPGA files and five unrelated work-in-progress files |

The 12 integration cases are paired instant, paired busy, fixed instant, fixed
busy, busy without retry, stale choice, capture loss, missing host ACK, slower
HAL, stopped host, bus already low and premature controller DONE. Successful
read cases return `0xCA`. Busy-without-retry preserves its sampled NACK and does
not invent a read result. Both stale/loss cases stop without launching the
invalid reply. Every terminal path tested leaves reset asserted and the target
outputs released.

Under the declared digital timing, paired instant finishes in 1.131 ms and paired
busy in 6.266 ms; their fixed-model baselines take 0.931 and 6.066 ms. The slower
HAL case takes 6.406 ms. These are simulated service times, not MCU measurements.
A deliberate 14 ms host suspension causes the unchanged ASIC watchdog to release
the bus before software resumes and reports its expired deadline. Software
cleanup is therefore late in that fault case, as intended by the control.

The host images use 55,252 bytes of ELF text and 86,552 bytes of static BSS; the
recorder uses 41,412 and 83,340 respectively. The two controller images use
41,404/41,660 bytes of text and 3,284 bytes of BSS. Data is zero for all eight.
These are linker section sizes, not a dynamic stack high-water measurement.
Each capture buffer is 80,000 bytes: 320,000 two-bit samples over nominal 16 ms.

## Failures retained and corrections

The first exploratory RTL run passed nine cases, then failed its stopped-host
expectation: after a long suspension, stale-model validation ran before the host
checked its expired deadline. No invalid reply launched, but the failure was
reported for the wrong reason. The corrected host checks deadline/loss after
the delay before authorization. That failed run remains in
`build/eeprom-pico-rtl-01`; its preliminary report says incomplete and the log/XML
record the failure. The final committed-source run uses the separate
`build/eeprom-pico-rtl-02` directory.

Review also caught a DONE/STOP race. The controller can raise DONE after detecting
STOP before the synchronized frontend reaches PAUSE. Completion now requires
both that PAUSE and the captured STOP. The test asserts DONE at the STOP
transition, and the premature-DONE control rejects completion after only the
initial write. No test expectation was weakened to call that a complete case.

The final cross-build is `build/eeprom-pico-build-01`; the C differential rerun is
`build/eeprom-pico-session-02`; durable decoder tests are
`build/eeprom-pico-capture-tests-02`. Reports record input/tool identities and
artifact hashes. Earlier exploratory builds and notice tests remain separate.
The prepared local ZIP contains the committed source snapshot, final firmware,
notices, logs and selected test evidence; its inventory and digest are in the
machine-readable record. It does not contain downloaded toolchains or vendor PDFs.

## Next work before a purchase proposal

1. Finish a Mac binary serial collector with explicit device selection, bounded
   waits and loss/truncation rejection. Test it with simulated serial streams
   before opening hardware ports.
2. Prepare clock and trigger/DONE acquisition. The present recorder samples only
   SDA/SCL; GP2 triggers it but is not a sampled channel. The FPGA's 1 MHz probe
   and DONE need a reviewed capture profile or separate instrument. Nominal
   clock metadata does not calibrate either Pico against the FPGA.
3. Complete the connector drawing and verify the offered ULX3S revision,
   assembled headers, bank voltage and total cost before buying anything.
   Then measure GPIO/ACK service, FIFO/DMA capture age, clock error and release
   behavior before accepting a physical breakpoint trace.

The explicit 200 us launch guard and 100 us controller gap are new smoke-fixture
parameters, not changes to the frozen reference experiment. Word packing takes
0.8 us but FIFO/DMA queues add latency; the guard must cover that measured age
and the remaining reply-launch path. Source review and compilation cannot
certify RP2040 peripheral behavior, USB recovery after interrupts are restored,
analog bus timing or worst-case service latency. Failure to meet the bounds
would disprove this physical profile's adequacy and require a separately
reviewed change. Keep the same 58 words and single watchdog for the current gate.

After physical smoke validation, port the unchanged historical helper bodies
with a reviewed SDK shim. Do not describe this preparation as that driver
reproduction, a complete Zephyr system, new universal originality evidence or
assurance of selection by the competition judges.
