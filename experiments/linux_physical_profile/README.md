# Current MCP23017 pin configuration through a full Linux driver

This separate experiment supplements the historical nine-case Linux matrix.
It retains that matrix and its guest source unchanged. A small link wrapper
reserves GPIO7 and GPIO15 as output-low through real GPIO character-device
ioctls before requesting the GPA0 event. Those two pins are output-only in
Microchip DS20001952E. No fake ioctl result or expected driver outcome is used.

The retained `build/linux-physical-profile-01` run boots three fresh guests:
old driver loses the notification, the intermediate driver blocks the separate
GPIO read, and the complete fix delivers one rising event and completes the
read. The independent wire observer reconstructs `IODIR=0x7f7f`, `OLAT=0`,
`IOCON=0x08`, and the late INTFB stimulus. Five altered-evidence controls are
rejected, including the otherwise valid historical all-input configuration.

The full-kernel runner still pauses RTL time while QEMU/IPC work occurs. This
is configuration and driver evidence, **not a Raspberry Pi execution, physical
bus-timing measurement, or continuous-clock Linux scheduling test**. The
separate continuous-clock board controller has its own evidence. Do not merge
their limits into a claim that the entire physical system was simulated.

Use the kernel, driver modules and local runtime prepared by
`../linux_integration/README.md`. From the repository root, select an unused
output directory and compile/run locally:

```sh
mkdir -p build/linux-physical-profile-binaries-new
docker run --rm --network none -v "$PWD:/work" protocol-linux-integration:20261004 gcc -static -O2 -Wall -Wextra -Werror experiments/linux_integration/guest.c experiments/linux_physical_profile/outputs.c -Wl,--wrap=ioctl -o build/linux-physical-profile-binaries-new/guest
docker run --rm --network none --cpus 6 --memory 3g -v "$PWD:/work" protocol-linux-integration:20261004 python experiments/linux_physical_profile/run.py --output build/linux-physical-profile-new --guest build/linux-physical-profile-binaries-new/guest --fixture experiments/linux_integration/kernel_fixture.ko
python3 -B experiments/linux_physical_profile/audit.py build/linux-physical-profile-new --output build/linux-physical-profile-new/audit.json
python3 -B experiments/linux_physical_profile/test_audit.py build/linux-physical-profile-new --output build/linux-physical-profile-new/audit-controls.json
```

The negative control requires the retained historical `matrix-01`. Kernel
source, full driver sources and licensing remain as recorded by the baseline
experiment; this derivative wrapper is GPL-2.0-only. The runtime dependencies
were reused, not rebuilt from an empty cache for this supplement.
