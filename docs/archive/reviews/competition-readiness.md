# Historical 6×4 readiness review

This review covers the October 2026 6×4 build. For the current four-engine 8×4 build and
its hosted results, see the [current release guide](../../current-release.md).

We reviewed the brief on October 11 and updated the hosted evidence on October 12.
The chip selected at that time was **Buscraft**: two independent
128 × 16-bit engines and configurable routing onto eight UIO pins. The
engineering baseline remains `39baefd6d366a2acd9d109141b951e8599530738`.
The current [review index](../../submission-index.md) separates that release
from later firmware, Linux and formal supplements.

The earlier [October 2 audit](../notes/competition-readiness-2026-10-02.md) and its
original result record describe the retired
single-engine design. Its pinout, cell counts and hosted passes do not
qualify the selected chip.

## Requirements and evidence

At the time of this review, the [official brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
asked for an open-source, programmable protocol emulator, a CMOS5L design in
6×4 tiles, and a full place-and-route flow with timing checks. UART, SPI and
I2C are the starting protocols; additional families and FPGA testing are
encouraged. The deadline is January 18, 2027. The inspected page still says
the final entry form will follow.

The October 9 organizer email asks for a public repository containing RTL and
tests, passing Tiny Tapeout GDS and precheck results, architecture/ISA
documentation, an assembler/toolchain and protocol examples, and a write-up
covering verification and AI-tool use. It accepts local Tiny Tapeout flow
execution; a hosted rerun is not an additional engineering requirement.
External parts, loading and reset must be documented. A demo or video is
optional, and entrants do not need to purchase or assemble physical hardware.

| Item | Current position | Evidence |
| --- | --- | --- |
| Reprogrammable hardware | Implemented; two 128-word engines, runtime pin routes, explicit output reservations. Firmware and throughput limits are stated. | [Capability table](../notes/flex-v3-capabilities.md), [current datasheet](../../info.md), [selected RTL](../../../info.yaml). |
| UART, SPI and I2C | Demonstrated within bounded digital test conditions, including concurrent UART, recovering SPI and real Linux driver/application paths connected to simulated peripherals. | [Judges' brief](../../judges-brief.md), [experiment index](../../submission-index.md). |
| Additional protocol family | A 34-word JTAG controller reads IDCODE and scans BYPASS beside UART in six synthetic single-device RTL cases. No physical-device or complete-conformance claim. | [JTAG experiment](../../../experiments/jtag_flex/README.md). |
| CMOS5L and 6×4 fit | Local and later hosted implementation passed, including all nine applicable official prechecks. | [Physical review](pin-routing-physical-review.md), [hosted audit](../../hosted-single-job.md#verified-run). |
| Timing at the selected clock | Local and hosted checks agree at 20 MHz in three cell corners, with nominal RC and generic block I/O assumptions. No measured maximum frequency is claimed. | [Physical review](pin-routing-physical-review.md), [hosted result](../../../results/hosted_flex_v3.json). |
| Verification | RTL/routed functional comparisons, independent I2C decoding, deliberate failures and formal ownership/STOP/watchdog checks. These are established methods applied to this implementation. | [Formal review](../notes/formal-safety-review.md), [decoder review](../notes/independent-i2c-review.md). |
| Startup and board handoff | Documented startup, routing, loading and Linux-host sequence. Delivered board mapping and pad characterization remain to be checked. | [Bring-up review](../notes/physical-bringup-review.md). |
| Entry materials | The October handoff indexed RTL and tests, the architecture and ISA, assembler examples, build instructions and evidence. | [Review handoff](../../submission-index.md), [build and bring-up guide](../../build-and-bringup.md). |
| Open source | License and attribution prepared; **public availability pending**. Both repositories remain private by the owner's instruction. | [License](../../../LICENSE), [notices](../../../NOTICE), [source inventory](../../third-party-materials.md). |
| Final entry | **Not submitted.** Recheck the final form and any changed requirements before submitting. | Official brief and review index. |

## Hosted build and physical limits

Hosted run **38198023828** at `5e537ad` passed, and its downloaded evidence was
independently audited: 28 physical metrics, nine official prechecks and five
functional gate cases. It uses pinned official tools with adapted single-job
orchestration and private draft-release transport. The earlier unchanged
workflow failed at artifact upload because of storage quota; it remains a
failed run. The [hosted guide](../../hosted-single-job.md#verified-run) records source
identities, exceptions and downloads. Actions are disabled again. This is
engineering evidence, not publication or acceptance by the final entry form.

The [post-run comparison](../../../results/hosted_local_comparison.json), retained in
`021700c`, binds those outputs to the frozen local qualification: routed
netlists, LEF, DEF and constraints are byte-identical; GDS and nominal SPEF
differ only in their date metadata. It does not count earlier routed tests
as fresh hosted execution or change the `39baefd` engineering baseline.

Digital proofs and simulations do not establish fabricated-silicon behavior.
Functional routed replay has no SDF delays. Final GDS transistor extraction,
pad/package characterization, assembled-board measurements and silicon tests
are outside the current evidence. The board family is ETR, with 3.3 V board I/O;
those facts do not establish the final pad thresholds, loads or timings.
After deselection or power loss, perform startup and reload both engines.

## Remaining entry steps

1. With owner authorization, publish the reviewed Buscraft repository and
   attributed release assets; verify anonymous access and the reviewer path.
2. Check the final entry mechanism and provide the current Buscraft build
   outputs and evidence it requests. Run another build only if the final
   requirements or a source change call for one.
3. Keep the judges' brief and selected release aligned;
   submit through the official form and retain the receipt.
4. Bind the delivered board, shuttle mapping, SDK and pad specifications before
   connecting hardware. Follow the documented first-silicon acceptance tests.

The project has a supported application and engineering case. Creativity and
selection are judging decisions; these checks do not predict an award.
