# MAX31855 userspace repair

This separate lane repairs scale precedence in the Linux 5.13-rc1 IIO helper.
It preserves every original experiment file and prediction. Read the
[scope, observations and reproduction commands](../../docs/max31855-repair.md).

`build.py` applies the source-bound patch and builds the repaired application.
`lookup_controls.py` tests the compiled helper on real filesystem orders.
`run.py` executes eight Linux boots with the original kernel, driver, fixture,
guest, firmware and frozen RTL. `audit.py` checks paired before/after evidence
without revising the original observer. `package.py` creates and safely restores
an observation-only archive, then repeats the independent repair audit.

The display-scale repair intentionally leaves generic fault indication absent.

The Linux-derived patch and reconstructed `iio_utils.c` are GPL-2.0-only;
the original file retains its SPDX notice and Copyright (c) 2008 Jonathan
Cameron attribution. `iio_generic_buffer.c` and `iio_utils.h` remain exact pinned
upstream sources with their original notices. Python experiment tooling carries
its separate Apache-2.0 SPDX notices. The evidence package retains Linux and
Buscraft license texts; it does not redistribute executable binaries.
