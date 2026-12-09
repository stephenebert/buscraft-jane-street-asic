# Default-reset candidate qualification

This review follows the [organizer clarification](organizer-reset-clarification.md)
and the [initial reset experiment](../../../experiments/reset_compat/README.md).
The organizers accept the documented controlled startup and recommend default-SDK
reset compatibility when practical. This work evaluates that usability change;
it does not add an originality claim or imply a selection decision.

**Status: the isolated candidate passes the planned qualification.** Protocol,
EEPROM, FPGA, mapped functional, reset-specific timing, full physical-flow and
all nine official layout prechecks pass. The [result record](../../../results/reset_qualification.json)
binds reports, final views and preservation checks. At this qualification
checkpoint production RTL, physical configuration, existing results and
unrelated I2C work remain unchanged. No hardware was accessed or purchased.

## Circuit and host contract

The exact candidate top has SHA-256
`d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c`.
It adds two asynchronously asserted reset qualifier flops. After raw reset
is released, they keep the synchronous core, loader and outputs in reset
through two rising clock edges. The second edge resets the core before its
idle outputs become visible. A pulse occurring entirely while the clock is
stopped is therefore remembered until clocking resumes.

Keep REQ at zero through initialization and both release edges. After those
edges, use the existing bundled-data setup/hold and request/ACK protocol;
load and START explicitly. Reset invalidates the program. Enable-only changes
retain their previous semantics and are not substituted for reset. This change
does not establish board pin ownership, guarantee a reset event on every
selection, or initialize a chip that has never received reset.

The existing controlled helper supplies three idle release edges and remains
compatible with the candidate. The FPGA wrapper adds its own three-edge reset
qualification, so the candidate core completes initialization at edge five.
The wrapper's internal `ready` at edge three is not an external host pin. The
first clock-probe transition is at edge thirteen. The Pico's source-defined
5 microsecond release wait exceeds these delays with its assumed established
20 MHz clock; this is a digital timing check, not measured PLL/GPIO behavior.

## Functional evidence

The [protocol runner](../../../experiments/reset_qualification/README.md) preserves
the original tests and derives an isolated copy of the pin harness with the
explicit two-edge reset contract. Its instruction reference and protocol peers
are unchanged. The original immediate-release assertions fail on the candidate
as expected, and those failures remain available for inspection.

| Check | Result and scope |
| --- | --- |
| Baseline protocol/loader suite | All 15 groups pass with the original pin contract. |
| Candidate protocol/loader suite | All 15 groups pass with the two-edge contract. |
| Earliest permitted host request | All 12 combinations pass: four command classes immediately after edge two, or with one/seven extra idle clocks. |
| Source-grounded EEPROM demonstration | All 18 cases pass, including eight matches to ordinary fixed-model baselines. Native driver sources and firmware are unchanged. |
| Routed mapped netlist | All 15 groups, 12 host-boundary cases, 24 reset scenarios/898 checks, and the separate two-case/42-check stopped-clock replay pass. Functional cell models; no SDF. |
| FPGA wrappers | All 342 generic and 358 ULX3S checks pass on baseline and candidate. The extended ULX3S bench passes 877 checks, including both startup cases. Both deliberately faulty wrappers fail the intended obligations. |
| Candidate FPGA image | Fresh ECP5 placement/routing passes the 20 MHz target, the 30-pin audit and ten report-checker tests. The isolated image does not replace the existing production image. |

The original [reset experiment](../../../results/reset_compatibility.json) also keeps
the decisive negative controls: the unchanged ASIC and a deliberately
synchronous-only qualifier fail the stopped-clock reset obligation from a known
active state. The candidate passes it. This is stronger than observing zero
outputs at simulator startup, but remains finite digital evidence.

## Physical implementation and reset timing

The [fresh physical flow](../../../experiments/reset_physical_qualification/README.md)
starts from candidate RTL, with no imported netlist or placement. It retains
the prior 6x4 floorplan, 50 ns clock, three corners, 250 micrometer route-repair
limit, CTS cluster size eight and unchanged acceptance checks. The configured
80-step flow completes with exit zero; all 28 selected physical checks pass. Worst setup slack
is 26.057116 ns and worst hold slack is 0.107214 ns at the 50 ns target.
Its pinned local ARM64 runtime differs from the earlier hosted x86-64 runner.

The completed routed netlist contains two distinct `sg13cmos5l_dfrbpq_1` cells.
The first has tie-high data and feeds the second through one noninverting hold
delay cell. Its Q has only that one sink. Both stages share the same reset net
and clock leaf. Their final cell origins are (181.92, 699.30) and
(194.88, 699.30) micrometers: 12.96 micrometers apart. This is actual routed
placement, not evidence that an annotation instructed the placer to do it.

The [timing supplement](../../../experiments/reset_timing_qualification/README.md)
checks actual netlist, SDC and extracted interconnect at all three corners.
It finds positive slack on raw-reset recovery/removal, interstage setup/hold
and second-stage release paths. Worst interstage hold slack is 0.107214 ns;
worst interstage setup slack is 48.676346 ns. Explicit register-launched and
program-counter path searches also pass. They avoid the pinned flow summary's
limitation: it selects the worst overall path to each endpoint before filtering
for register-to-register paths, so that summary can omit core-launched paths.

These recovery/removal values use the existing SDC's 10 ns clock-related reset
input delay. They do not bound arbitrary asynchronous release phase. The clock
pulse-width check passes; it does not measure the nonperiodic SDK reset pulse.
The separate Liberty inventory finds a maximum characterized reset-low width
constraint of 4.13818 ns across the inspected table entries. That is a cell
constraint, not a pad-level pulse specification or a measured board margin.
No reset clock or false path was invented to produce a passing result.

### Attribute finding and decision

The vector candidate's `async_reg` annotation does not survive in the mapped
JSON. A separate scalar-declaration diagnostic preserves it in JSON. However,
the pinned flow writes mapped Verilog with `SYNTH_WRITE_NOATTR=true` and OpenROAD
loads that Verilog, not the JSON. Both variants' mapped Verilog lack the
annotation; the inspected pinned flow scripts contain no `async_reg` consumer.
Changing to scalar declarations alone therefore does not add placement behavior
in this flow. The diagnostic has no full-flow qualification and is not adopted.

Evaluate the actual candidate chain, placement and timing instead. Acceptance
must bind to the frozen layout and inspected toolchain; future implementation
changes require renewed review. This is an engineering judgment, not a measured
metastability probability or a guarantee about manufactured silicon.

## Evidence binding and remaining checks

The mapped replay, timing supplement and official precheck can use completed
stage outputs while the slower remaining layout checks run. Their reports
explicitly label that scope. After flow completion, the final netlist, SDC,
SPEF, GDS and LEF were independently confirmed byte-identical to those tested
inputs. The original reports retain their intermediate-stage wording; the
separate identity record supplies the final binding.

The [official precheck runner](../../../experiments/reset_precheck_qualification/README.md)
uses an unchanged copy of the nine-check CMOS5L checker. Two missing native
ARM64 Python wheels were built from pinned, unchanged source archives; all
eight official Python package pins and both CLI versions were verified. No
checker or PDK patch was used. All nine expected checks pass with no errors,
failures or skips, including the CMOS5L KLayout DRC. The checked GDS and LEF
are byte-identical to the final exported files.

Historical failed setup attempts and review repairs are retained: a relocated
physical preflight path; an incorrect protocol inventory name and failure-message
parser; and an unsupported STA report-format field. The final timing runner
also requires an empty coverage report and a nonvacuous clock-width result.
None of these repairs changes candidate RTL, layout constraints or expected
protocol behavior. The extended FPGA bench's global watchdog alone is lengthened
to accommodate a new 2 ms reset pulse; individual deadlines stay unchanged.

Production promotion is separate from qualifying this exact candidate. It must
update the active pin contract, tests, startup documentation and release evidence
together, and rerun the current reviewer entry point. The controlled production
startup remains the documented interface until that integration is complete.
Physical board measurements and final shuttle integration are still outstanding.

## Reproduction and records

Run the linked experiment commands from this qualification checkpoint's full
checkout with the recorded local tool dependencies. Their exact baseline hashes
intentionally reject a later production top. A later production integration must
retain this revision for historical replay rather than rewriting those hashes.
The records below are independent runs with the same candidate source identity:

| Evidence | Local report |
| --- | --- |
| Protocol and native EEPROM | `build/reset-protocol-03/report.json` |
| Mapped protocol and reset | `build/reset-protocol-gates-01/report.json` |
| FPGA wrappers and image | `build/reset-fpga-qualification-02/report.json` |
| Fresh ASIC flow | `build/reset-physical-02/physical-report.json` |
| Reset timing supplement | `build/reset-timing-03/report.json` |
| Official nine-check precheck | `build/reset-precheck-candidate-01/report.json` |

The result record includes their digests, final-export identity comparisons and
supplementary mapped-chain, attribute, timing and environment reviews. These
reports apply to the exact recorded source and physical artifacts, with the
scope limits above. They do not predict competition selection.

After a fresh physical run, replay the final mapped netlist explicitly:

```sh
.venv/bin/python experiments/reset_qualification/run_gates.py \
  --output build/reset-protocol-gates-NEW \
  --netlist build/reset-physical-02/runs/candidate/final/nl/tt_um_stephen_ebert_protocol.nl.v \
  --netlist-sha256 54b9607839f302b6cd075b8f638a54decf3c5d0062532b8bc0339e8d1264ec30 \
  --physical-preparation build/reset-physical-02/preparation.json
```

The digest above identifies this saved run. Use the actual new final netlist's
digest for an independently regenerated layout and retain that run's separate
provenance; byte-identical routing across runtimes is not assumed.
