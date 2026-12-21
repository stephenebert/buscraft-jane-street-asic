# Boot one driver against the pins

The guest runs the stock Linux 7.3.8 hwmon driver in ARM64 QEMU. The local
simulator supplies the ACKs and data for each new transfer. Neither the
kernel build nor the live run reads the archived replies.

## Offline run

Start in `experiments/twelve-drivers`. Use Python 3.11+, Icarus Verilog
(`iverilog` and `vvp` on PATH), Docker with Linux ARM64 support and a local
`linux-7.3.8.tar.xz` from kernel.org. [kernel.sh](kernel.sh) checks the
archive SHA-256 before extraction. The scripts use the recorded Docker image
ID in [guest.py](guest.py) by default. For an equivalent locally prepared
image, see the two image builds in the [Linux integration setup](../../linux_integration/README.md)
and export `MATRIX_IMAGE=protocol-linux-integration:20261004`. Prepare these
inputs in advance. Both Docker steps disable networking and image pulls.
The build requests nine CPUs and 5 GiB of container memory.

```sh
scratch=$(mktemp -d)
sh linux/build.sh "$scratch/guest" /path/to/kernel-archives
python3 -B linux/boot.py "$scratch/guest" max6697 challenge "$scratch/run"
for file in exchanges.jsonl pins.csv vote.txt; do
    unzip -p recordings.zip "cases/max6697/rtl-challenge/$file" | cmp - "$scratch/run/$file"
done
```

Expect eight transfers including probe. The seven `MATRIX_SAMPLE` lines in
`linux-console.log` report 20000, 20000, 26000, 52000, 20000, errno 121,
26000 in millidegrees Celsius or the indicated error. Ignore guest timestamps.
A successful `cmp` is silent. Reuse the guest build with another name from
[the draw](../draw.json), `clean` or `challenge`, and a new output directory.
Append `--gates /path/to/Buscraft-physical.zip` for functional gates. Each run
starts a new QEMU and simulator. LTC2991 should exit nonzero after four setup
writes because the requested `temp1_input` is absent. Keep that failure.

## From sysfs to the bench

* [init](init) loads [fixture.c](fixture.c), the virtual I²C adapter.
  [guest.c](guest.c) creates the named client via `new_device`, checks the
  driver symlink and reads `temp1_input` seven times. TMP513 binds to
  `tmp51x`. There is an 8.1-second guest sleep before each read. Guest time
  advances while the simulator works, so completion intervals vary.
* The broker relays [packets](wire.h) from `/dev/buscraft-matrix` over
  `/dev/vport0p1`. [boot.py](boot.py) forwards each write or combined
  write/read to [bench.sv](../bench.sv). UIO0 is open-drain SDA, UIO1 is
  SCL and UIO2 pulses on a change of sample after probe. The bench uses a
  50 MHz chip clock, 1320 ns SCL half-period and 3 ns initial offset.
  Engine 0 runs the selected target image. Engine 1 runs the same checker
  for both arms and drives UIO5. The broker maps a missing read-address
  ACK to `-EREMOTEIO` (−121). The alarm never supplies a Linux reply.
* All scored boots use `-no-reboot` and
  `initcall_blacklist=dme1737_init,sm_lm78_init,sensors_w83781d_init`.
  These skip unrelated ISA probes after a startup panic. The tested
  hwmon drivers are unchanged.

## Provenance

The eight build inputs here are the original `kernels/` files. They include
the [earlier matrix](../../build7/driver_matrix/) adapter, header, Kbuild
and init, with this experiment's guest, base config and build recipes.
[kernel.sh](kernel.sh) requests 126 I²C hwmon symbols and checks which 123
Kconfig enables. [artifacts.sha256](artifacts.sha256) records the original
outputs relative to the guest build directory. Toolchains and file modes
can affect binary hashes. No guest binaries or Linux sources are included.

The `infra/` entries in [recordings.zip](../recordings.zip) retain the
original host scripts. This single-case launcher folds the startup wrapper
into [guest.py](guest.py) and uses the [replay compiler](../replay.py) with
the saved firmware from [first](../first/). The original
[hardware manifest](../hardware.sha256) uses the source paths from the run.
