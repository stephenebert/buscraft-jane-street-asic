# Linux clock-profile check

This experiment runs the byte-operation hardware candidate with a real Linux
kernel, MCP driver, GPIO character device and application at 20 and 40 MHz.
It checks a timing migration; it does not change the supported 20 MHz release.

The nine cases are declared in `plan.py` before execution. Four cases run at
both clocks: a rising-edge pulse, an active-low both-edge pulse, a no-event
control and an active-low persistent falling event. The fifth 40 MHz case
repeats the both-edge pulse with bus transitions shifted by half a project
clock, 12.5 ns. The input pulse stays 1.5 ms, the I2C half-period stays 5 us,
and the peer UART bit period stays 6.4 us. Cycle counts change accordingly.

The observed-edge driver is the previously tested kernel extension. These
tests do not claim that an unmodified upstream driver preserves these events.
Public wires, actual GPIO subscriptions, ordered application event labels,
V2 sequence numbers and a final live GPIO read are all checked. UART must
match its isolated reference at the same clock. Its baud is constant across
clock profiles; total stream length and inter-frame overhead need not be.

## Run and inspect

Use the reviewed Linux/QEMU/Icarus environment and a retained dependency
packet from the [GPIO application experiment](../application_gpio_paths/README.md).
The runner verifies the dependency freeze and every reused binary before
booting. This run reuses those kernel and module builds, while compiling new
application guests and freezing all execution sources and programs.

Inside that environment, with the repository at `/work`, dependencies mounted
read-only at `/prepared`, and a fresh writable output directory:

```sh
cd /work
python3 -B -m experiments.clock40_adoption.run_linux \
  --prepared /prepared --output /work/build/NEW_CLOCK_RUN
```

No network access is needed. The recorded execution used image
`sha256:7d05ca9eaa9251de4bdcc00abf357c9c7e5fa8b860bbc763aa0a2d416decb21e`,
two local CPU cores and a 3 GiB container memory limit. A rebuilt environment
is a separate reproducibility check, not something this packet establishes.

Re-audit the retained packet without executing Linux again:

```sh
python3 -B -m experiments.clock40_adoption.check_linux \
  build/NEW_CLOCK_RUN --controls --report build/NEW_CLOCK_AUDIT.json
```

The second command refuses to overwrite its report or write into the retained
packet. It verifies the exact nine-case inventory, source and binary hashes,
compiled RTL selection, actual boot contents, raw observations and application
results. It independently measures clock cadence and SCL phase, requires clock
observations to span each full capture, and tests deliberately damaged evidence.

## Scope

The Linux clock is a virtual fixture clock. Linux and bridge waiting do not
advance it. These cases cannot measure physical interrupt or USB latency,
metastability, pad delay, electrical loading or board behavior. They use RTL,
with no SDF. Physical timing acceptance and controller deadline checks are
separate experiments.

This is a bounded MCP GPIO migration. These tests do not establish MAX31855
Linux operation or production byte-ISA assembler support. The later
[assembler and application migration](../../docs/archive/notes/byte-operations-and-40mhz-applications.md)
records those separate checks and preserves this study's original scope.
