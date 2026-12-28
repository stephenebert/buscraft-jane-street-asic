# Third-party materials and release scope

The [physical verification package](current-release.md) uses IHP-Open-PDK revision `89d42ee6d2fd9b50b86a1aada6fee6673c3e6008` (Apache-2.0) as recorded by Tiny Tapeout. Original cell and memory headers are retained. The [proof archive](current-release.md) includes LICENSE-IHP.

| Buscraft adaptation | Source and license | Changes |
|---|---|---|
| [LibreLane step](../librelane_plugin_sram_pdn.py) and [stripe generator](../odb_stripes.py) | [Ken Pettit, Prism](https://github.com/kdp1965/ihp-um-janestreet-prism), Apache-2.0 | Extend Metal4 supply stripes across the IHP memories and allocate tracks to cover the arrays and standard-cell band. The files retain their upstream credits. |
| [Two local Linux 6.12 patches](../experiments/build7/driver_matrix/patches/) | [DS1621](https://github.com/torvalds/linux/blob/v6.12/drivers/hwmon/ds1621.c) by Christian W. Zuckschwerdt and contributors, [LM77](https://github.com/torvalds/linux/blob/v6.12/drivers/hwmon/lm77.c) by Andras BALI and contributors, both GPL-2.0-or-later | Preserve read failures when refreshing cached temperatures and report them through sysfs. The patches retain the drivers’ license. No kernel binary is included. |

The [Linux 7.3.8 recordings](../evidence/README.md) include six unmodified hwmon driver sources with their original notices and GPL-2.0-or-later identifiers, plus the local patches. The guest and kernel fixtures carry GPL-2.0-only identifiers. The archive includes `NOTICE`, `LICENSE` and `LICENSE.GPL-2.0` and contains no Linux binaries.

## Earlier packages

The separate [hosted verification supplement](hosted-single-job.md#verified-run)
contains generated layout/netlists/reports and the captured source archive.
Its original and adapted Tiny Tapeout actions retain the pinned upstream
Apache-2.0 LICENSE, modification headers and exact diff. CMOS5L standard cells
come from IHP-Open-PDK `2bbec755dc67ca3db0261c3d6163e15735d66710`; the accompanying
source archive retains LICENSE-IHP and the existing notices. The small review
supplement also includes root LICENSE/NOTICE and this inventory. PDK/tool
runtime binaries are external dependencies, not part of this added handoff.

The source release covers tracked repository files and committed evidence
records. The root [Apache-2.0 license](../LICENSE) applies to project-authored
material unless a file states otherwise. [NOTICE](../NOTICE) records included
adaptations; upstream notices in individual files remain authoritative.
Later Linux application repairs have a separate
[attribution supplement](../experiments/APPLICATION-NOTICE.txt). This retains
their notices without changing the root notice bytes bound to earlier board
builds. Execution-time notices remain in the immutable experiment archives.

## Linux Modbus client evidence

The [Linux Modbus evidence ZIP](modbus-diagnostic.md#linux-client-recovery)
bundles the unmodified [libmodbus 3.2.0 source release](https://github.com/stephane/libmodbus/releases/tag/v3.2.0)
by Stéphane Raimbault. The library source carries LGPL-2.1-or-later notices.
The ZIP retains the upstream tarball with `COPYING.LESSER`, source provenance
and the commands to build the Linux test client.

## Consolidated candidate and generated evidence

The current [consolidated candidate](archive/reviews/final-release-review.md) keeps the root
license, NOTICE, file-level SPDX identifiers and upstream notices. It adds a
reviewer route for the corrected trigger and witness reduction without
relicensing their dependencies. The source handoff excludes host environments,
downloaded tool archives, Docker images and ignored development build products.
Historical archives and receipts remain bound to their recorded source.

The corrected compiler and wire observers are Apache-2.0. The original
`experiments/robust_trigger/native_gate.py` and the repair launcher
`experiments/transaction_lifetime/repair_run.py`, and its new
`experiments/transaction_lifetime/reviewer.py` adapter are explicitly GPL-2.0-only
because they integrate the existing native-handler workflow. Preserve their
SPDX identifiers and [complete GPL text](../experiments/robust_trigger/LICENSE.GPL-2.0).
The reducers and resolved-wire replay code are project-authored Apache-2.0;
they run no native Linux handler or third-party competitor RTL.

The consolidated native trigger gate uses the same three hash-pinned Linux
handler revisions as the autonomous application. Each generated variant must
retain `source.c` with upstream copyright notices, unchanged `handler.inc`,
the separate project-authored GPL `shim.c`, `LICENSE.GPL-2.0`, `NOTICE.txt`,
compile command and file list beside its executable. Keep that complete
corresponding-source and notice set with exported reviewer evidence. Linux
code is not included in the fabricated chip or downloaded instruction words.
The EEPROM and interrupt-effect stages retain their respective full upstream
source, attributed extracts, shims, license text and source file lists as
described below. A standalone executable is not a complete evidence handoff.

The reviewer command with `--fresh-runtime` rebuilds dependencies from the
pinned dependency list with Docker build caching disabled and `--pull`, then runs
offline. The image's verified source store is populated by that build, not
borrowed from a development workspace.
Tool and dependency licenses remain in the installed upstream package contents;
the dependency list and installation receipt identify them. No built runtime image is
part of the prepared source/evidence handoff.

## Full Linux and continuous-clock supplement

The later combined handoff adds a separate source-and-observations export for
the full Linux experiment, Linux host bridge and continuous-clock controller.
It does not change the older reviewer package's native-helper distribution
contract. The new export retains source snapshots, applicable notices, logs,
wire observations, configurations, provenance and reproduction commands. It
lists the hash and size of each excluded build product. The
complete local execution is checked before export; replay regenerates those
products. An exported observation packet is not itself a bootable Linux image.

| Material | Pinned identity and terms | Release handling |
| --- | --- | --- |
| Full Linux kernel and complete MCP drivers | Kernel `50bdc4d44110acb5f45670227b16b9fbbaf08527`; driver changes `897120d41e7afd9da435cb00041a142aeeb53c07` and `884af72c90016cfccd5717439c86b48702cbf184`; GPL-2.0 with authoritative file notices | Fresh preparation obtains the hash-verified full kernel archive and complete driver files. Retain upstream notices and Linux `COPYING`/applicable `LICENSES` texts with exported source. New kernel images, modules and boot archives are excluded from the observation handoff. |
| Project Linux integration adapters | `experiments/linux_integration/kernel_fixture.c`, `guest.c`, `guest_protocol.h`; host bridge and virtual GPIO kernel-test files with GPL-2.0-only SPDX identifiers | Preserve those identifiers and the [complete GPL text](../experiments/robust_trigger/LICENSE.GPL-2.0). Other project files retain their own stated terms. These modules are separate from the fabricated design. |
| Tiny Tapeout board SDK source references | [tt-micropython-firmware `d485c7a`](https://github.com/TinyTapeout/tt-micropython-firmware/tree/d485c7a9986336024e35d790568fca33be1c5665), Copyright Pat Deegan; upstream LGPL-2.1 | Keep unchanged reviewed source files, attribution, source receipts and the [full upstream license](https://raw.githubusercontent.com/TinyTapeout/tt-micropython-firmware/d485c7a9986336024e35d790568fca33be1c5665/LICENSE). Its verified SHA-256 is `20c17d8b8c48a600800dfd14f95d5cb9ff47066a9641ddeab48dc54aec96e331`. |
| microcotb | [Revision `81f2498`](https://github.com/psychogenic/microcotb/tree/81f249849ba6cdbdfa5a54afd727cd7cd8fe7921), Copyright Pat Deegan; root LGPL-2.1 license, with cocotb-derived type files under their individual BSD-3-Clause notices | Preserve upstream source, `LICENSE`, README attribution and file-level notices. The existing loader guide's earlier description of this license as MIT was incorrect. |
| Project controller and instruction image | `demo/asic-bringup/continuous.py`, loader and generated 64-word trigger image; Apache-2.0 | Source and instruction words are project-authored. The test uses an SDK-shaped interface and actual microcotb values; it does not execute a complete RP2350 MicroPython firmware image. |
| MicroPython stream API reference | [Revision `a129b2f`](https://github.com/micropython/micropython/blob/a129b2fba1a3348088c94d0462eef16d20874dea/shared/runtime/sys_stdio_mphal.c) | The receipt records a source review of standard stream behavior. No MicroPython executable or board firmware is distributed or claimed tested. |

The full Linux runtime separately installs QEMU, Debian `busybox-static`,
kernel build utilities and the C runtime from the same signed Debian snapshot
as the reviewer base. Package receipts identify their versions. These runtime
components are not covered by the project's Apache license. The new export
excludes BusyBox, statically linked guest executables, kernel modules/images,
initramfs/rootfs, compiled simulator outputs and built container images. Keep
the local originals for verification; do not treat a hash-only omission record
as a source/license package for redistributing those binaries later.

For a future binary distribution, the full kernel archive, actual driver
variants, configurations and build scripts would need to accompany the
relevant Linux artifacts. BusyBox and the statically linked C runtime would
also need their own complete notice/source arrangements. That additional
binary-distribution package has not been prepared by this source-and-observations
export. The new release does not silently expand the scope of the previous
native-helper license review.

## Included adaptations

The separate [application repairs](archive/notes/application-repairs.md) modify the pinned
historical Linux interrupt predicate and IIO scale helper. The predicate
adapter and handler harness in `experiments/short_pulse_repair/` carry
GPL-2.0-only identifiers; generated complete sources retain their upstream
headers. The MAX31855 patch derives from `tools/iio/iio_utils.c` at
`50bdc4d44110acb5f45670227b16b9fbbaf08527`, Copyright (c) 2008 Jonathan Cameron,
GPL-2.0-only. Its reconstructed source preserves the header. The new archives
retain original and modified source, patch/build identities and applicable
license texts. They exclude compiled modules, executables and boot images.
These software patches are not part of the chip or its instruction words.

The [MAX31855 Linux experiment](max31855-linux.md) separately retains the
unchanged thermocouple driver, IIO example and helper sources from Linux
`50bdc4d44110acb5f45670227b16b9fbbaf08527`, their source hashes and GPL notices.
The kernel fixture, guest, protocol header and scale-probe wrapper carry
GPL-2.0-only identifiers; other project files retain their stated terms.
Its observation archive includes the applicable license texts and excludes
kernel images, modules, guest executables, initramfs, compiled simulators and
container images. It records their local execution identities without
redistributing those binaries. Sources inspected from the later Linux
`58161ead29e50d70a317ea26b472e0c7508e69da` revision are identified separately;
that revision was not executed.

The [retained configurable-routing OCaml checks](../results/pin_routing_ocaml/README.md)
include the compiled client bytecode, with linked OCaml 4.14.2 standard-library
and Unix modules. Their terms are LGPL-2.1 with the OCaml linking exception;
the [adjacent notice supplement](../results/pin_routing_ocaml/supplemental-notices/README.md)
retains the exact upstream license, all 34 linked upstream module notices,
source provenance and hashes binding both original archives and executables.
Keep this supplement with the unchanged evidence archives. The compiler,
`ocamlrun` interpreter and native `dllunix` library are not included. These
client bytecode artifacts are a separate release inclusion from the excluded
Linux build products described above; their project modules keep Apache-2.0.

| Material | Source and terms | Where retained |
| --- | --- | --- |
| Tiny Tapeout CMOS5L template | [Revision b86a2a7](https://github.com/TinyTapeout/ttihp-verilog-template/tree/b86a2a781484bcab7ba522dc5de540086695a430), Apache-2.0 | LICENSE, NOTICE and changed-file comments in configuration, metadata and workflows |
| Diagnostic precheck bootstrap | [tt-gds-action revision 3412659](https://github.com/TinyTapeout/tt-gds-action/tree/3412659307918422f3f0727917cf9b499aaca588/precheck), Apache-2.0 | NOTICE and the diagnostic workflow header |
| Reduced IHP connectivity diagnostic | [IHP-Open-PDK revision 2bbec75](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/2bbec755dc67ca3db0261c3d6163e15735d66710), Apache-2.0 | Copyright 2025 IHP PDK Authors, license, revision and source paths in `experiments/ihp_well_spacing_check.drc` |
| ULX3S generated PLL and board configuration | Project Trellis `ecppll` at `3afe7b5`, ISC; board references at `emard/ulx3s` v3.1.7 `cc1817d2`, modified MIT | [Complete notices and generation command](../fpga/ulx3s/THIRD_PARTY.md); [board source hashes](../fpga/ulx3s/board-sources.json). Build outputs carry notices and the project license beside the FPGA bitstream. |

The diagnostic changes are historical investigations. They are not the
unmodified official precheck used for the recorded passing physical result.

## Downloaded dependencies and reference documents

The reviewer package downloads its Python/Debian base and complete OSS CAD
Suite from the pinned locations in
[the list of runtime dependencies](../demo/reviewer/runtime-manifest.json). It retains
the suite's upstream package contents. These packages contain components
under their own licenses; the repository's Apache license does not replace
them. The prepared source release does not redistribute a built Docker image
or a downloaded tool archive.

The EEPROM reviewer extension also installs GCC/G++, libc development files
and Make from the pinned Debian snapshot, and cocotb plus its build/runtime
dependencies from hash-pinned Python distributions. Their installed upstream
notices remain in the runtime; they are not relicensed as project code. The
dependency list and installation receipt record the package versions and
source artifacts. A built container image is still outside the prepared release.

The FPGA/MCU preparation downloads the pinned Pico SDK, TinyUSB and Arm GNU
toolchain listed by [setup_tools.py](../demo/setup_tools.py). They likewise
retain their original terms. Firmware artifacts containing their code need
the relevant upstream notices alongside the binary; source-only licensing
does not describe those dependencies. The
[notice packager](../demo/package_firmware_notices.py) now collects the pinned
SDK, TinyUSB, pico_printf, Newlib and GCC-runtime terms and source notices,
with firmware hashes and provenance. The hardware-demo workflow requires
successful packaging before uploading firmware and includes the notice folder.
A separate supplement covers the preserved historical firmware archive.

The [EEPROM Pico collector](../demo/eeprom-pico/package_notices.py) covers all
eight new smoke-fixture images. It requires the existing hash-verified notice
cache, gathers compiler dependencies and link maps, and records generated
program provenance plus each ELF/BIN/UF2 digest. SDK source notices include a
conservative boot-stage union; Newlib notices include generic/ARM source
candidates for actual linked archive members, not Arm's exact build recipe.
The cross-build fails if notice packaging fails. Keep its complete generated
notice directory alongside those exact binaries. No vendor PDF, tool archive
or executable toolchain is added to this firmware package.

The GCC license texts are from the pinned upstream 14.3.0 release while the
Arm compiler identifies itself as 14.3.1; the Newlib license text is from its
4.5.0 source release. The source list records those origins. It does not
reconstruct the vendor's complete runtime source. Original historical
artifacts are unchanged; distribute their prepared notice supplement alongside
them. Downloaded tool binaries and Docker images are outside the prepared
source/evidence release.

The later [EEPROM bring-up package](archive/notes/eeprom-bringup-review.md) extends that notice
collection to eleven firmware targets without changing the original packager.
Its twelve notice files cover all 33 ELF/BIN/UF2 artifacts; each four-image case
bundle retains the complete notice set and its checksums. The serial
collector uses separately installed pyserial 3.5 under its upstream BSD terms,
with the wheel digest pinned in
[requirements-serial.txt](../demo/eeprom-bringup/requirements-serial.txt).
The evidence archive records that runtime's identity but does not redistribute
its wheel, downloaded toolchains or vendor pinout documents.

Datasheets and research papers are cited by source, version and, where used
as experiment inputs, digest. The repository does not include those PDFs or
claim that its license applies to vendor documents. The FT232R requirement
record identifies the exact datasheet version used; later vendor revisions
do not silently change that frozen experiment.

## Whole-driver experiments

The separate October 2 whole-driver gates in
`experiments/at24_full_application/` and `experiments/at24_portable_driver/`
download complete sources into ignored `build/`. The former retains the full
Zephyr tree and its file notices at `62a13fb03b84ab618e6f2a26e36b90d2fcddfb83`,
with the complete EEPROM driver from parent `41279af8a416e45b26a08550a3fe882d4aabba5a`
for the old arm. The latter uses LibDriver AT24CXX at
`aa2a2a39375b7e936bc7081526df00bbd66da28e`, Copyright (c) 2015 - present LibDriver,
under MIT. Its pinned source, header and full license stay alongside the native
program. Candidate files are separately identified; deliberate local changes
must not be attributed to upstream. Project-authored callbacks are separate
translation units, and these gates perform no helper extraction. Their new
container images, downloaded trees and generated executables are outside the
existing reviewer release archives; those archives remain unchanged. Keep the
applicable source and notice sets with any later distribution of these outputs.

## Controller timing experiment

The separate `experiments/clock_stretch_race/` gate compiles unchanged Freecores
I2C controller source from parent `48d70f0d7bff743b258832ec728bec203c431bd6`
and repair `8d3edbcfeec0689b4cd354c9987c1e48bd5dfb6e`. Downloaded source and
checksum files stay in the ignored `build/` directory. The controller is not part of our
fabricated design. Richard Herveille's copyright and permissive use/distribution
notice, including its disclaimer and requirement to retain notices, remain in
the upstream files. Retain those complete files/notices with any distribution
of the experiment's compiled simulation. The project-authored loader, stimulus
program, wrapper and observer have separate identities; the project license
does not replace the controller's terms. Vendor timing specifications and
PHiLIP comparison sources are references, not incorporated project code.

## Historical source-extraction experiments

The October 3 `experiments/mcp23017_autonomous/` application compiles the exact
Linux `mcp23s08_irq` function at three pinned revisions through `native.py` and
`shim.c`. Those files and their launcher `run.py` are GPL-2.0-only. Each native
output retains the full upstream driver and its original notices, unchanged
function excerpt, separate shim, full GPL text and attribution beside the
executable. The simulated MCP peer and stimulus program are separate
project-authored components; Linux code is not part of the fabricated chip.
Retain the entire corresponding-source/notice set when distributing generated
executables. The new experiment has not been inserted into older release
archives. See [the application review](../experiments/mcp23017_autonomous/README.md).

The separate autonomous mapped replay copies three pinned IHP CMOS5L cell-model
files, which retain their original notices. Its complete IHP Apache license and
source attribution accompany the compiled inputs. Run01 retains these in a
post-run `supplemental-notices/` directory; the current launcher copies and binds
them automatically. This packaging update has separate tests and does not
relabel the earlier simulation. The [handoff review](archive/notes/reviewer-autonomous-review.md)
records the source distinction. That historical seven-demonstration runtime did not compile these PDK models.
The current nine-chapter release compiles the minimal pinned subset described below.

The EEPROM breakpoint case uses `experiments/at24_driver_source.py` to
obtain two hash-pinned Zephyr revisions and compile three unchanged functions
from `drivers/eeprom/eeprom_at2x.c`. They retain Copyright (c) 2019 Vestas Wind
Systems A/S and Apache-2.0. Each fresh output directory contains the complete
downloaded sources, attributed extracts, the full upstream license, a separate
project-authored shim, and a list of revisions, URLs and hashes. Distribute
that notice/source set with any generated helpers. The repository does not
redistribute the cited Microchip datasheet. This experiment and its artifacts
postdate the September 26 release audit. The reviewer extension downloads
these same files and license during image build and passes an explicit verified
cache to each offline run. Each run still creates its own source/extract/notice
set and freshly compiles the helpers. See the [case review](eeprom-breakpoint-review.md)
and [package validation plan](archive/notes/reviewer-eeprom-plan.md).

The Zephyr regression downloads pinned Zephyr and ST/CMSIS sources into
ignored `build/`. Its committed generator retains source notices, embeds
the ST BSD and CMSIS Apache license files, and its workflow includes those
files in the regression artifact. The September release audit did not cover later working changes to that
experiment; that historical audit is not a validation of the consolidated
candidate's expanded source tree.

The Linux experiments `shared_pin_irq.py`, `mcp23x17_source.py` and
`mlxbf_address_regression.py` download pinned Linux sources and create C
excerpts/shared libraries in ignored `build/`. The generator scripts remain
included in the source release but are not run by the reviewer package.
Their generated C excerpts and shared libraries are excluded from the
prepared source and evidence release and retain the upstream GPL terms.

The October 2 `mcp23017_irq_preflight.py` is separately marked GPL-2.0-only,
including its generated native shim. It reads an offline hash-pinned Linux
cache, compiles an unchanged IRQ-handler excerpt, and preserves the full
upstream source, full GPL license and attribution in its local output. Its
generated output is not added to the existing reviewer release bundle. See
[the application plan](archive/notes/destructive-read-breakpoint-plan.md) and
the archived engineering receipt (SHA-256 `9edf1ad3d9bc1c3f6a1d591eade686488c01d1584ce7c83782e4e626eb6673a4`).

The subsequent `mcp23017_debugfs_source.py` and `mcp23017_debugfs_shim.c`
execute exact Linux debugfs, regmap and driver excerpts. Those two files,
their integrity test, the integration launcher and its receipt auditor are
explicitly GPL-2.0-only.
Each native output retains full pinned upstream source, unchanged extracted
functions, renamed range declarations, the separate shim, complete Linux
GPL license, source notices and a list of checksums. The bytecode firmware and
effect model are project-authored under the root license. This application
is documented in the [effect-breakpoint review](archive/reviews/destructive-read-breakpoint-review.md).
The reviewer extension now downloads the five exact Linux sources and full GPL
license during image build, verifies their hashes, and retains corresponding
source, excerpts, shim, attribution and license beside its freshly compiled
native executable. Keep that complete set with exported reviewer evidence.
The earlier prepared release archives remain historical and are not replaced.

The audit found incomplete notice packaging in those archived generators:
the shared-IRQ excerpt omits Analog Devices' copyright/author notice, the
MCP23x17 excerpt omits Wolfson's notice, and the three do not package a full
GPL license. Do not include these generated directories in a release bundle
without first retaining the upstream notices, identifying local changes and
including the applicable license and corresponding source. The original
experiment outputs and recorded source hashes have been preserved.

Primary sources for those notices are the pinned
[Analog Devices driver](https://raw.githubusercontent.com/torvalds/linux/a87ef09b1fdf75fdc2d6b386ff23a35589173055/drivers/iio/adc/ad_sigma_delta.c),
[Wolfson regmap source](https://raw.githubusercontent.com/torvalds/linux/b9b7fb29433b906635231d0a111224efa009198c/drivers/base/regmap/regmap.c)
and [Linux GPL-2.0 text](https://raw.githubusercontent.com/torvalds/linux/b9b7fb29433b906635231d0a111224efa009198c/LICENSES/preferred/GPL-2.0).

## Current-firmware routed replay inputs

`experiments/repair_routed/physical_inputs/` redistributes three unmodified
CMOS5L Verilog models from IHP-Open-PDK revision
`2bbec755dc67ca3db0261c3d6163e15735d66710`, with their original notices and full
`LICENSE-IHP` (Apache-2.0). The file list gives the source paths and exact
SHA-256 values. The same directory retains the project-generated routed netlist
and matching October physical audit. These files allow offline functional replay
without a developer PDK cache. The generated replay evidence copies the license
and provenance alongside the model inputs; preserve that set when exporting.
The full PDK and simulator binaries are not included in the source handoff.

## External I2C decoder check

The [controller tests](controllers.md) also use the unmodified SPI,
UART and I²C decoders. The [decoder inventory](../experiments/build7/census/external/inventory.md)
identifies the package and modules. The repository includes the pin traces
and decoded annotations. The external decoder code stays in the local image.

The [USB enumeration test](../experiments/build7/usb_device/) stacks sigrok’s
`usb_signalling` and `usb_packet` decoders. Its [guest recipe](../experiments/build7/usb_device/linux/)
identifies the Linux revision and Debian usbutils package used for `lsusb`.
The repository includes the relay, observations and build instructions.
The kernel, guest image and decoder binaries stay local.

The [bounded decoder experiment](archive/notes/independent-i2c-review.md) runs the unmodified
sigrok I2C decoder through Debian's pinned `sigrok-cli`, `libsigrokdecode`
and `libsigrok` packages. It credits the upstream authors and retains package
copyright notices, versions and installed-file hashes in its evidence archive.
The I2C decoder is GPL-2.0-or-later; its source and binaries are installed from
the signed package snapshot when the runtime is built, not redistributed in
this repository. The project-authored converter and comparison scripts are
Apache-2.0. The [runtime recipe](../experiments/independent_i2c_decoder/Dockerfile)
and [provenance](archive/notes/independent-i2c-review.md#provenance-and-limits) identify the
external dependency separately from our observer and peripheral models.

## Formal, timing and board-profile follow-up evidence

The following supplements retain their own source snapshots, notices,
input hashes and archive inventories. They do not change the terms or bytes of
older evidence. Their runtime images and tool executables remain external
prerequisites.

| Supplement | Included material and terms | Where retained |
| --- | --- | --- |
| [Clock envelope](../results/clock_envelope.json) | Six unchanged IHP CMOS5L timing libraries from revision `2bbec755dc67ca3db0261c3d6163e15735d66710`, Apache-2.0; unchanged LibreLane constraint/reporting scripts, Apache-2.0 with the embedded BSD notice in `io.tcl`; project-generated routed netlist, SPEF and reports | The archive preserves library/script headers, `LICENSE-IHP`, root LICENSE/NOTICE, `PDK-SOURCES` and exact runtime-script hashes. The complete embedded BSD conditions and disclaimer remain in `runtime/openroad/common/io.tcl`. OpenSTA and container binary layers are not included. |
| [Formal follow-up](../results/formal_followup.json) | Project RTL, assertion harnesses, abstract-core model, runner and auditor sources, generated Yosys scripts, logs and counterexample traces; Apache-2.0 | Root LICENSE/NOTICE and snapshot copies accompany the final run, replay and retained history. No Yosys or solver implementation or executable is distributed. |
| [JTAG firmware](../results/jtag_flex.json) | Project-authored instruction generator, behavioral TAP fixture, pin observer and unchanged Buscraft RTL; Apache-2.0 | Both source snapshots retain LICENSE/NOTICE. The experiment README cites Altera and Arm protocol references; their documents and third-party JTAG implementations are not copied into the archive. Generated instruction words and traces are included; simulator executables are omitted with identities. |
| [Explicit board profiles](../results/board_profile_selection.json) | Project adapter/test sources plus the same pinned Tiny Tapeout SDK and microcotb sources described in the continuous-clock table above; LGPL-2.1 and authoritative file-level BSD terms remain applicable | The five RTL snapshots preserve upstream headers, microcotb's full LGPL-2.1 text and the complete BSD notice in `microcotb/types/handle.py`. Root NOTICE identifies the SDK's LGPL-2.1 terms. The packet includes offline fixtures, commands, runtime identity and observations; five generated simulator executables are omitted with hashes. |

The additive [clock-margin packet](../results/clock_margin.json) retains new
project-authored runner/auditor sources, a frozen plan and generated reports.
Its source snapshot includes LICENSE/NOTICE. It binds the original timing
archive by SHA-256 rather than duplicating its netlist, libraries or runtime
scripts; both packets and their notices are required for restoration. No
additional third-party implementation or executable is distributed.

The timing libraries and LibreLane sources are newly bundled inputs for the
clock experiment. The board-profile packet reuses the previously identified
SDK dependencies. The formal and JTAG packets add no third-party implementation
source beyond the repository's existing attributed material. These are source
and observation handoffs, not distributions of the external tool runtimes.
