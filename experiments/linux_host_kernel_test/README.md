# Execute the physical host module in a real Linux kernel

`build/linux-host-kernel-test-03` boots the preserved ARM64 Linux kernel in
QEMU and loads the **unchanged** `linux_host_bridge/tt_linux_bridge.c` module.
A separate virtual GPIO chip presents active-low source/parent wires and a
low-level interrupt controller. This executes the module's real probe,
GPIO-descriptor API, kernel clock checks, interrupt handler and userspace ABI.

The test checks exclusive ownership, rejected expired/future/stale/duplicate
leases, a userspace scheduling delay past the deadline, one successful IRQ
and source release, cancellation, a new generation, and descriptor-close
cleanup. The fixture independently records one physical-low assertion and
one release on its **modeled** wire. Both modules unload and Linux powers off.
The earlier `-01` and `-02` runs are retained. `-02` added exclusive open
and descriptor-close checks; `-03` reruns them against the final source that
also supports the upstream 6.11 platform-remove callback signature. Only the
5.13 branch is compiled/executed here; its module binary is unchanged.

It does not model BCM2711 registers, a Pi boot, MCP23017, I2C, the ASIC or USB.
The dummy parent wire is not a substitute for the separate complete-driver
Linux/RTL runs or the continuous-clock board-controller test.

Run from the repository root with the existing local runtime and preserved
kernel volume. Choose a new output path; existing results are not replaced:

```sh
docker run --rm --network none --cpus 2 --memory 1g -v "$PWD:/work" -v protocol-linux-integration-20261004:/kernel-work:ro protocol-linux-integration:20261004 python experiments/linux_host_kernel_test/run.py --output build/linux-host-kernel-test-new
```

`run.py` compiles the actual module, fixture and guest; snapshots sources;
records binary hashes and commands; saves the whole boot log; and checks the
run's evidence. It requires the baseline kernel/runtime described in
`../linux_integration/README.md`. The production RTL and historical evidence
are not changed. These local kernel/module tests do not establish compatibility
with an arbitrary installed Raspberry Pi OS kernel: rebuild against the
selected kernel's own headers and verify its configuration before deployment.
