# Boot the live HX711 monitor experiment

Four ARM64 Linux guests ask the unchanged HX711 driver for A, A, B, B, A.
Each guest drives the released build-4 RTL through the GPIO bridge at 2.5 µs
per half-clock. The sensor runs its full conversion delay. The four cases
combine correct or stale sensor firmware with engine 1 stopped or running.
Both arms load the same monitor program and configure the same routes before
engine 0 starts. UIO4 carries the alarm; the guest uses only SCK and DOUT.

## Run

Use the ARM64 Linux/EDA runtime, kernel and GPIO module from the HX711 Linux
experiment. For a fresh build, [prepare the Linux runtime and source](../../hx711_linux/README.md#prepare-the-linux-runtime-and-source)
and [boot the four RTL cases](../../hx711_linux/README.md#boot-the-four-rtl-cases).
The output directory contains `Image`, `hx711.upstream.c` and
`nominal/module/gpio_bridge.ko`. This runner verifies those three input hashes
against the source receipt. It makes a new initramfs from the reviewed guest
script and module, compiles the chip RTL, and boots the four guests.

Run from the repository root. Point `kernel` at the experiment directory
containing `Image`. Use an empty output directory.

```sh
kernel=$(cd build/hx711-linux-fresh && pwd)
runtime=$(docker image inspect --format '{{.Id}}' protocol-linux-integration:20261004)
mkdir -p build
out=$(mktemp -d "$PWD/build/hx711-monitor-boot-XXXXXX")
docker run --rm --pull never --network none --cpus 6 --memory 4g \
  -e BUSCRAFT_RUNTIME_DIGEST="$runtime" \
  -v "$PWD":/work:ro -v "$kernel":/kernel:ro -v "$out":/output \
  "$runtime" python3 -B /work/experiments/hx711_monitor/linux/run.py \
  /kernel /kernel/nominal/module/gpio_bridge.ko /output/boots
python3 -B experiments/hx711_monitor/check_linux.py "$out/boots"
```

The runner applies the original application, wire-frame and GPIO checks to
each guest. In each of `nominal-off`, `nominal-on`, `stale-off` and `stale-on`,
`gpio.csv` records requests and responses, `pins.csv` records transitions on
the two sensor wires, and `alarm.csv` records changes in the full chip output
and direction mask. Look for changes in the **alarm** column to see actual
pulses. All three CSVs use picoseconds of simulated chip time. Each `run.json`
records the kernel, initramfs, driver, fixture, RTL and both firmware identities.
QEMU pauses while the simulator advances long conversion polls; its wall time
is separate from chip time. The experiment uses RTL, with routed replay
described in the [monitor experiment](../README.md).
