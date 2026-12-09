# Linux supplement release audit notes

This review started from clean source `9d0d65e` on October 4, 2026. It identifies
release requirements for the new Linux/continuous-clock supplement. It is not
a passing receipt for the later release; the final clean-checkout execution
and package report must identify their own exact source revision and hashes.

## Findings and disposition

| Finding at the reviewed revision | Required disposition |
| --- | --- |
| Linux Dockerfile inherits the mutable local tag `protocol-emulator-reviewer:2a3556117704-arm64`. | Bind the supplement to the newly built reviewer runtime, record its immutable image ID and prove the inherited identity; do not silently consume an older local tag. |
| Build and execution scripts use `build/linux-integration-01` and `/kernel-work`; some standalone instructions refer to a preserved named volume. | Execute from a new clean clone with a new empty kernel volume. Record the clone revision, committed source inventory and dependency/build commands. |
| Historical full-Linux documentation explicitly says the complete cold dependency sequence was not rerun. | Keep that historical statement attached to its old run; the new release's fresh receipt must establish its own result. A documentation edit alone does not close this gap. |
| Existing full-Linux provenance copies a license and three driver source sets but leaves the full kernel archive outside its evidence directory. | Validate against the full local inputs; export the new supplement as source and observations, excluding kernel and guest executables and boot archives. Record every omission with its original size/hash. |
| Continuous-board snapshots include Tiny Tapeout SDK source without separately fetching the upstream SDK license. | Fetch and retain the pinned SDK LGPL-2.1 license and source attribution in the export. |
| Loader guide describes microcotb as MIT although its root license is LGPL-2.1 and cocotb-derived type files retain BSD notices. | Correct the guide; preserve the upstream license, README attribution and individual source notices. |
| Earlier NOTICE and third-party inventory do not describe the new full-kernel/host/SDK evidence. | Add a separate inventory preserving file-specific GPL/LGPL/BSD terms and the Apache-2.0 project controller/firmware boundary. |

The source-and-observations export intentionally leaves compiled new Linux
artifacts out. It must still contain the raw results, logs, source/configuration
identities and commands needed to understand and reproduce the outcome. Its
packager should validate the complete execution before making this export;
the reduced export cannot stand in for the omitted executable's contents.

The preprocessed Pi device tree and generated DT blobs should be omitted as
generated build products unless their original upstream source and notices
are also retained. The resolved pin/IRQ observations remain useful evidence
without distributing those generated files.

## Dependency and notice checks

The retained development runtime's `dpkg-query` identifies:

| Binary package | Binary version | Corresponding Debian source |
| --- | --- | --- |
| `busybox-static` | `1:1.35.0-4+deb12u1+b1` | `busybox`, `1:1.35.0-4+deb12u1` |
| `libc6-dev:arm64` | `2.36-9+deb12u14` | `glibc`, `2.36-9+deb12u14` |
| `libgcc-12-dev:arm64` | `12.2.0-14+deb12u1` | `gcc-12`, `12.2.0-14+deb12u1` |

These are observed development identities; the new build must record its own
installed package inventory. The locally installed BusyBox copyright file
identifies GPL-2.0; the libc copyright file includes LGPL-2.1-or-later and
additional component notices. Merely supplying the project and Linux licenses
would not describe the new static guest/BusyBox binaries. The chosen export
does not distribute them. The unchanged older reviewer package's native
helper inventory remains a separate scope.

The [SDK license at the pinned revision](https://raw.githubusercontent.com/TinyTapeout/tt-micropython-firmware/d485c7a9986336024e35d790568fca33be1c5665/LICENSE)
has 26,526 bytes and SHA-256
`20c17d8b8c48a600800dfd14f95d5cb9ff47066a9641ddeab48dc54aec96e331`.
The pinned microcotb source archive already contains its full root license and
README attribution; preserve both. MicroPython's standard-stream receipt is
a reviewed API reference, not a qualification of an installed firmware image.

## Acceptance limits to preserve

- The tested runtime architecture is Linux ARM64; an untested x86 runtime is
  not implied by the presence of Docker instructions.
- A fresh successful build establishes source/dependency reproducibility for
  that execution. It does not imply byte-identical kernel or archive output
  across timestamps, compiler identities or machines.
- Full Linux/RTL execution uses separate virtual time domains. The Pi host
  module's QEMU test and the continuous-clock board-interface simulation are
  separate tests; combining their reports does not establish a complete
  physical Pi/RP2350/ASIC system.
- Compilation against the preserved 5.13 kernel and applying a Pi4 device tree
  do not qualify an arbitrary current Raspberry Pi OS kernel binary.
- Existing historical physical-design evidence remains bound to its recorded
  source and tool run. A new source package does not rerun fabrication checks
  or establish silicon/analog behavior.

The release README and generated landing page should link the fresh report
and the older reviewer acceptance separately, and identify the exported
observations and omitted build products plainly.
