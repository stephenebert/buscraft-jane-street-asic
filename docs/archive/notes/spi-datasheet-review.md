# STM32 receiver relevance result

The predeclared experiment **rejects the proposed real-receiver failure
demonstration**. Both unchanged SPI programs meet the STM32F411RE master's
actual MISO input requirements under the selected ideal nominal waveform.
Ordinary pin-level RTL assertions reach the same conclusion. The earlier
250 ns hold counterexample remains a synthetic contract demonstration.

## Declaration and primary sources

Commit `877ee77a9439dd8ccb231b04bd0866bde421a58c` froze the
[plan](../../spi-datasheet-plan.md) and [contract](../../../experiments/spi_datasheet_contract.json)
before the new analysis or simulation. Existing program behavior at these
clock widths was already known; this is a relevance check, not a blind test
or a newly discovered firmware fault. Neither program, the core RTL, the
physical configuration nor the generic contract schema was changed.

[ST DS10314 Rev 8](https://www.st.com/resource/en/datasheet/stm32f411re.pdf),
Table 60, pp.108–109, specifies master MISO setup of **4 ns** and hold of
**7.5 ns**; Figure 36 on p.110 identifies the master input timing.
The table uses OSPEEDR=10, 30 pF and measurement at half the supply, with
characterized rather than production-tested timing. The selection is 3.3 V,
25°C, SPI1 master, mode 0.

[RM0383 Rev 4](https://www.st.com/resource/en/reference_manual/rm0383-stm32f411xce-advanced-armbased-32bit-mcus-stmicroelectronics.pdf),
§6.2.2 p.97 and §20.5.1 pp.599–600, supplies nominal 16 MHz HSI and BR=010
division by eight. With undivided AHB/APB2, that selects nominal 2 MHz SPI.
Equal 250 ns high/low widths are an ideal waveform choice, not a guaranteed
physical clock bound. The datasheet's prescaler-two pulse-width limit and
slave-only duty-cycle range do not apply to this selected master setup.

The manufacturer-hosted indexed text was checked independently. Attempts to
download the PDFs failed; no local PDF hash or visual page audit is claimed.

## Measurements and comparator

The source-hashed report (`results/spi_datasheet.json`, not included) records one successful
run. Each program has 512 modeled byte/phase classes: all 256 bytes at the
phase-zero boundary and at a representative of the open common-phase interval.
Affine bounds cover that interval because all event offsets are whole core
periods in this family. The table separates these infima from the sampled RTL
minimum, which does not reach every open-interval endpoint.

| Program | Modeled setup infimum | Modeled hold infimum | Minimum sampled RTL setup | Minimum sampled RTL hold |
| --- | ---: | ---: | ---: | ---: |
| Original | 50 ns | 400 ns | 53.125 ns | 400 ns |
| Reordered | 100 ns | 200 ns | 103.125 ns | 200 ns |

The model compares integer picoseconds with 4,000 ps and 7,500 ps, without
rounding requirements to 50 ns clocks. All 64 primary RTL cases pass: both
programs, eight declared bytes, and phases 0, 1/16, 1/2 and 15/16. Every
recorded observation and requirement verdict agrees with the model. Both
programs return and capture the correct byte, own only MISO, finish and release
their drive.

The ordinary comparator reconstructs setup/hold from observed MISO transitions
and sample times. It shares the existing public-pin stimulus/measurement
fixture. It does not execute or consult an instruction model or predicted
observations. This corrects the frozen plan's overly literal “imports no
instruction model” wording: the shared `Pins` module contains an unused
reference class, and the fixture selects `model=False`. The independent verdict
comes from the pins; shared stimulus remains a common dependency.

Three declared controls also match:

- Original program, asymmetric 5/4 widths: 3.125 ns setup fails the 4 ns
  requirement, with no other failure.
- Reordered program, the same asymmetric widths: 53.125 ns setup passes.
- Reordered program, nominal 5/5 widths and a synthetic 250 ns hold limit:
  measured 200 ns hold fails that limit, with no other failure.

The asymmetric waveforms and synthetic hold limit are monitor controls outside
the selected real-peer family. They are not counted as STM32 failures. Censored
hold observations must already span the required hold window to be accepted.

## Reproduction and decision

With the native dependencies described in the
[demo instructions](../../../demo/timing/README.md), choose a new output directory:

```sh
.venv/bin/python tools/check_spi_datasheet.py --output build/spi-datasheet/new-run
```

The runner refuses an existing directory, verifies the frozen declaration and
exact firmware, retains model classes, case inputs, RTL measurements, XML and
logs, and checks their identities and source stability. Its successful exit
means valid evidence; here that evidence rejects the relevance hypothesis.
The actual run used Icarus 14 development and cocotb 2.0.1 on macOS. The parent
Python reports 3.9.6; the GPI banner prints 3.9.13 from its compile-time headers,
as shown by [cocotb's version-reporting source](https://github.com/cocotb/cocotb/blob/v2.0.1/src/cocotb/share/lib/embed/gpi_embed.cpp#L85).
The exact interpreter version inside the simulator was not separately logged.
No performance comparison uses these runtimes. This experiment
does not extend the generic whole-clock contract API to fractional limits.

Follow the stopping rule: do not select a different part, higher rate or
stronger limit to rescue this example. Retain the portable-evidence integration
as the contribution candidate, and present the synthetic demonstration honestly.
This test supplies no additional practical advantage over ordinary assertions,
and neither establishes nor disproves that integration's originality.

Digital setup/hold margins exclude clock tolerance, duty error, MOSI delay,
jitter, skew, pads, loading, metastability and extracted delays. They do not
establish complete physical STM32 compatibility or silicon behavior. The
previous physical-flow and clean-checkout results retain their original source
identities and scope. A [fresh native demonstration run](../../../results/submission_demo_datasheet_labels.json)
also passes after the presentation explicitly labels the 250 ns requirement
synthetic. Its five primary RTL cases, detached replay and altered-prediction
control reproduce the earlier decisions; it is separate from the historical
clean-checkout record. No competition-selection claim follows.
