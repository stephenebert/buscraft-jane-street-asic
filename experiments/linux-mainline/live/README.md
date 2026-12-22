# Boot one driver against the RTL

The DS1621 driver in an ARM64 QEMU guest makes fresh requests. The virtual
I²C adapter passes them to the 50 MHz RTL simulation and waits for each reply.
The [runner](boot.py) loads the [original matrix](../../../evidence/README.md#one-missing-ack)
bench and firmware generator from the checked ZIP. It compares the new run
with the [mainline recordings](../adapter/recordings.zip) after the guest exits.

## Run from the repository root

Use Python 3.11+, Git, `patch`, Icarus Verilog (`iverilog` and `vvp`), Docker
with Linux ARM64 support and a local Linux Git tree containing the commit below.
The build requests six CPUs and 5 GiB of memory. Both scripts use a cached
image with networking and pulls disabled. The default is the image ID in
[build.sh](build.sh). For a local rebuild, follow the two image builds in
[the Linux setup](../../linux_integration/README.md#reproduction-in-a-fresh-checkout)
and set `export MATRIX_IMAGE=protocol-linux-integration:20261004`.

```sh
scratch=$(mktemp -d)
live=experiments/linux-mainline/live
git -C /path/to/linux archive --format=tar -o "$scratch/linux.tar" c912c0c963de8cfd561de2f7711a06eb3a623f6c
sh "$live/build.sh" "$scratch/stock" "$scratch"
python3 -B "$live/boot.py" "$scratch/stock" "$scratch/run"
```

[kernel.sh](kernel.sh) checks the tar, hwmon source list and configuration
by SHA-256. The [guest and adapter](../../twelve-drivers/linux/) use the
same build inputs as the draw with [extra sysfs paths](attributes.patch)
for the voltage and light sensors. The guest patch retains the guest's
[GPL-2.0-only license](../../robust_trigger/LICENSE.GPL-2.0).

Look in `$scratch/run/matrix/rtl/ds1621-6/`. In `linux-console.log`, samples
6 and 8 both say `errno=0 value=0`. In `exchanges.jsonl`, transfer 24
(sample 6) got two zero bytes. Transfer 32 (sample 8) got a NACK that
the adapter mapped to −6. Expect
`PASS` for all 46 transfers. The runner checks firmware, pins and exchanges
byte for byte and ignores guest timestamps when comparing Linux readings.

## Try the six local changes

```sh
sh "$live/build.sh" "$scratch/control" "$scratch" control
python3 -B "$live/boot.py" "$scratch/control" "$scratch/fixed"
```

The [patch](../drivers/controls.patch) applies inside the build container.
Read 6 still gives zero. Read 8 gives `errno=6` and the driver stops the
refresh early, leaving 44 transfers. Reuse either build with a fresh output
directory and `--driver lm63 --errno 121`. All 26 drivers that bound in the
first panel have a stock run with error 121. Only the six in the patch
have error 6 and control runs. This example covers RTL only.
