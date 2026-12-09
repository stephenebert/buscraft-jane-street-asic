# Transaction breakpoints: prior work and target assumptions

September 20, 2026. Source audit only. No physical demonstration has run.

## Verdict

STM32F103C8 is a plausible target if a physical feature demonstration is pursued
later. The review found no fatal documented incompatibility. It did not establish
that the complete function is new. The subsequent
[model comparison](transaction-breakpoint-experiment.md) keeps this as an optional
feature and sets it aside as the main submission contribution.

The defensible candidate is narrow: a postfabrication program recognizes an
I2C transaction boundary, holds SCL low locally, performs a bounded SWD
halt/read/resume exchange on separate pins, then releases the same transaction.
The hold precedes the debug exchange. It preserves wire position while debug
access takes time; it does not capture the processor at the trigger instant.

Clock stretching, protocol triggers, cross-triggered debugging and peripheral
debug freeze all predate this proposal. A useful competition submission could
demonstrate their compact programmable integration. Neither a new processor
architecture nor a first invention follows from this audit.

## Closest documented tools

| Primary source | Established capability | Remaining distinction and caveat |
| --- | --- | --- |
| [Corelis CAS-1000-I2C/E product description](https://www.corelis.com/cas-1000-i2c-e-bus-analyzer/) | Clock-stretch injection, protocol monitoring, configurable discrete I/O and an auxiliary JTAG TAP. The TAP's documented uses include boundary scan and programming. JTAG mode is mutually exclusive with I2C functionality. | This page does not document simultaneous I2C hold and Cortex-M SWD halt/read/resume. The TAP is not evidence of CPU debugging. A separate debugger can still be combined with the instrument. |
| [Corelis advanced-trigger tutorial](https://www.corelis.com/education/tutorials/i2c-tutorial/) | Sequential conditions evaluated per transaction can pulse an external trigger. The documented USB/software path has typical latency of 1.6 ms and a stated 1.5 to 150 ms range. | These figures apply to that path, not every hardware feature. They motivate a local hold before external debug latency; they do not establish the maximum speed of all commercial solutions. |
| [TRACE32 product overview](https://repo.lauterbach.com/product-overview_flyer_web.pdf), logic-analyzer section | Integrated logic analysis and processor debugging, time correlation, programmable triggers that stop recording or program execution, plus pattern/pulse generation. | Cross-protocol debugging is established. The overview does not specify open-drain I2C boundary hold before CPU halt, its timing guarantee, or a complete preservation/resume sequence. It does not rule out configuring those components to perform it. |
| [TRACE32 protocol analysis](https://support.lauterbach.com/kb/articles/how-can-i-do-protocol-analysis-with-the-trace32-logic-analyzers) and [trigger-handler example](https://www2.lauterbach.com/pdf/general_ref_o.pdf), page 11 | I2C and SWDP decoding; a trigger handler can break execution and access memory/registers. | Decode support alone does not establish that a decoded condition drives an immediate hardware action. The example makes trigger-to-debug integration an ordinary baseline. |
| [TI KeyStone I2C guide](https://www.ti.com/lit/ug/sprugv3/sprugv3.pdf), sections 2.14 and 3.10 | With `FREE=0`, a master stops with SCL low at a debug breakpoint, waiting for the low phase if necessary. | Native freeze can preserve transfers after halt on supported controllers. It does not by itself remove progression before halt arrives. Never claim that all autonomous I2C peripherals continue after CPU halt. |

The strongest ordinary implementation is a programmable I/O engine that holds
SCL and signals a conventional debug probe. The probe halts, reads, resumes,
and acknowledges release. A small processor can instead perform both protocols
locally. This is an implementation alternative, not a verified product feature.
Our comparison must measure setup complexity, bounded hold time and program
resources against it. Merely replacing two instruments with one is a modest
integration claim.

## STM32F103C8 assumptions

Use a genuine, identified STM32F103C8 with accessible SWD and a simple known
firmware image. Its [DS5319 datasheet](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf)
documents 20 KB SRAM and the required I2C/debug pins. Use PB6/PB7 for I2C1 and
PA13/PA14 for SWD, compatible voltage levels, common ground and pull-ups.

The following target facts come from [RM0008](https://www.st.com/resource/en/reference_manual/cd00171190.pdf):
I2C1 TX/RX use DMA1 channels 6/7; `DMAEN` enables requests on TXE/RXNE.
`NOSTRETCH` controls slave-generated stretching, not master acceptance of an
external hold. The I2C debug setting freezes only the SMBus timeout. Watchdog
and timer freeze settings are separate. Reading SR1 followed by SR2 clears
ADDR; reading DR consumes receive data. Consequently, arbitrary peripheral
register dumps can change the transaction.

The current indexed manual is Rev 21, sections 26.5 and 31.16. Its full PDF
could not be fetched in this audit. DMA mapping and register details were also
read in ST's [RM0008 Rev 9 copy hosted by Arm Keil](https://www.keil.com/dd/docs/datashts/st/stm32f10xxx.pdf),
table 57 and chapters 24/29. Reconcile exact programming against Rev 21 before
firmware implementation.

| Item | Initial experimental restriction |
| --- | --- |
| Autonomous transfer | I2C1 DMA master write of a fixed multibyte SRAM buffer, 7-bit address, 50 kHz, no repeated START. Let the CPU run an ordinary loop after starting DMA. Do not assume DMA count equals bytes already acknowledged on the wire. |
| Boundary hold | Recognize the chosen address and data-byte count, then assert open-drain SCL at its selected falling edge. Budget input synchronization, program execution and pad delay against the shortest actual low phase. Never introduce a falling edge during a high phase. |
| Debug connection | Connect and initialize SWD before arming the trigger. No reset, flash programming, second debug probe, disabled debug pins, or low-power transition during the demonstration. |
| Halt progress | Request halt and poll its confirmation while SCL remains low. Establish on this target that the CPU and debug memory accesses still progress. Do not infer this solely from the CPU architecture or the I2C protocol. |
| Readout | Read a reserved immutable SRAM word and selected core registers first. Add a CPU-owned diagnostic word only after excluding other writers. Avoid I2C register reads in the initial experiment. |
| Other activity | Disable unrelated DMA and unnecessary interrupts initially. This makes the snapshot interpretable; it does not mean the technique freezes all target activity. |
| Time budget | Start in plain I2C mode with a cooperative target device and a declared maximum hold. Keep watchdogs disabled in the controlled fixture, or configure their documented debug freeze. Include time before confirmed halt and after resume in the watchdog budget. Software and external-device timeouts remain separate. |
| Failure policy | Bound SWD WAIT retries, halt polling and read attempts. On failure release SCL, mark the capture incomplete and report CPU state as uncertain if resume was not confirmed. SCL release alone does not guarantee full system recovery. |

[Arm's Cortex-M3 TRM](https://www.keil.com/dd/docs/datashts/arm/cortex_m3/r1p1/ddi0337e_cortex_m3_r1p1_trm.pdf),
table 10-2, distinguishes a halt request from `S_HALT` confirmation and provides
`S_REGRDY` for core-register transfers. Its `C_SNAPSTALL` mechanism can force a
stalled access to complete, leaving bus state unpredictable. Do not use that
mechanism as a hidden fallback. Record trigger time and confirmation time
separately. Debug reads also consume bus bandwidth; multiword RAM readout is
not an atomic snapshot when another writer remains active.

## Relevant STM32 errata

[ES096 Rev 15](https://www.st.com/resource/en/errata_sheet/es096-stm32f101x8b-stm32f102x8b-and-stm32f103x8b-mediumdensity-device-limitations-stmicroelectronics.pdf)
is the medium-density errata applicable to this part family:

- Section 2.8.1 recommends DMA for several event-servicing limitations, with an
  exception for single-byte master reception. It also recommends GPIO-driven
  SCL holds for sensitive receive sequences. Holding the bus to protect a
  software sequence is therefore explicit prior practice.
- Section 2.8.5 documents a repeated-START timing issue in the 88 to 100 kHz
  region, including clock-stretching cases. The initial 50 kHz write avoids
  making that known corner the demonstration.
- Section 2.8.7 describes an analog-filter BUSY lock and its recovery procedure.
  Begin from a verified healthy bus. Record the chip revision and apply its
  errata rather than attributing a pre-existing startup fault to our tester.

## Cheapest decisive experiment

Before more ASIC logic, use one controller, one cooperative I2C target and an
ordinary programmable tester. Run the same DMA write with (1) SWD halt alone,
(2) the documented native debug settings enabled, and (3) local SCL hold followed
by SWD halt/read/resume. Include a no-intervention reference transaction.

Capture SCL/SDA continuously. Count bus edges between the selected boundary,
halt confirmation and release. Verify the read value, unchanged payload/ACK
sequence after release, successful completion without reset, and the largest
hold duration. Sweep the trigger across byte boundaries and inject SWD WAIT,
FAULT and absent-halt cases into the tester model before physical failure tests.

Reject this target configuration if a precise halt or SRAM access cannot
complete while held. Narrow the function if ordinary CPU halt already preserves
the selected boundary. Retire a broad novelty claim if the ordinary tester and
probe provide the full operation conveniently. A successful experiment would
establish useful functionality and timing on this target, not universal
compatibility or a high probability of winning.
