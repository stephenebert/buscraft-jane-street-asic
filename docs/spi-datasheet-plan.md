# Real receiver relevance check

September 24, 2026. Freeze this plan and the
[exact declaration](../experiments/spi_datasheet_contract.json) in Git before
running the new comparison. Existing 5/5 program behavior is already known;
this is not a blind firmware test or a search for a new defect.

## Receiver and question

The ASIC is the SPI target, so the receiving peer must be a controller.
Choose STM32F411RE SPI1 in master mode. Its [DS10314 revision 8](https://www.st.com/resource/en/datasheet/stm32f411re.pdf),
Table 60 on pages 108–109, specifies master MISO input setup of 4 ns and hold
of 7.5 ns. Figure 36 on page 110 identifies these input timing relationships.
The table uses OSPEEDR=10, 30 pF loading and measurements at half the supply;
it is characterized rather than production-tested. Select 3.3 V and 25°C.

[RM0383 revision 4](https://www.st.com/resource/en/reference_manual/rm0383-stm32f411xce-advanced-armbased-32bit-mcus-stmicroelectronics.pdf),
sections 6.2.2 and 20.5.1, describes nominal 16 MHz HSI and SPI division by
eight at BR=010. Select undivided APB2, CPOL=0 and CPHA=0, giving nominal
2 MHz SPI. The experiment uses ideal equal 250 ns half-periods, matching the
existing demonstration. This is a chosen nominal waveform, not a guaranteed
STM32 duty/tolerance bound. Do not reuse the table's prescaler-two pulse-width
bound or its slave-only duty limit for this master configuration.

Question: does either unchanged 22-word program reproduce a meaningful timing
failure against this receiver's actual input requirements at the same nominal
rate used in our compact demo? The old 250 ns hold requirement is synthetic.

## Frozen comparison

- Keep both exact firmware images, the 20 MHz core and RTL unchanged.
- Evaluate 4,000 ps setup and 7,500 ps hold exactly. The existing reusable
  contract schema only accepts whole 50 ns periods; this separate experiment
  must not silently round the datasheet limits or claim to extend that schema.
- Model all 256 bytes at phase zero and the open common-phase interval using
  the existing affine phase bounds. All event offsets in the main family are
  whole core periods. No claim covers other rates, jitter or independent skew.
- The ordinary RTL comparator directly measures pins and checks the exact
  limits. It imports no instruction model or predicted observations. It may
  reuse the existing public-pin stimulus/measurement fixture, with that shared
  code stated explicitly.
- Simulate both programs for the eight declared bytes and phases 0, 1/16,
  1/2 and 15/16 of a core period: 64 primary cases. Compare every recorded
  observation and requirement verdict with the model after simulation.
- Run the three separately labeled monitor controls in the declaration:
  a known 3.125 ns setup failure, its reordered passing control, and the
  synthetic 250 ns hold failure. These controls do not count as failures of
  the selected nominal STM32 family.

## Rejection and stopping rules

Reject the real-peer failure demonstration if both unchanged programs meet
the selected modeled requirements. Do not raise the clock, select a new peer
or strengthen its requirements after seeing that result. Preserve the abstract
250 ns demonstration with its synthetic requirement clearly labeled.

Reject the experiment's evidence on any model/RTL observation or verdict
disagreement, incomplete case coverage, rounded requirement, missing failing
phase witness, or failed sensitivity control. If an affine bound fails but no
concrete failing waveform is reproduced, report the result as unresolved.

If ordinary assertions reach the same conclusion, report that plainly. No
runtime or developer-effort advantage is inferred from this small comparison.
Neither nominal digital margins nor a negative relevance result establish
physical compatibility, silicon behavior, originality or competition selection.
