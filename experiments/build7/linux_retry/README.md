# Linux 7.3.8 read the same wrong temperature twice

The DS1621 and LM77 drivers returned a number when an I²C sensor withheld
its acknowledgement. On the immediate retry both drivers returned the
cached number without a new transfer. The watcher saw only the first fault.
With the original [two local patches](../driver_matrix/patches/) the first
call reported the error and the retry fetched a fresh 28 °C or 32 °C.
See [the results by error code](../../../docs/receive-retry.md#retrying-a-temperature-read).

| Study | Guest boots | Reads | What changed |
|---|---:|---:|---|
| [Adapter alone](plan.txt) | 8 | 48 | Repeat the Linux 6.12 control, including genuine zero and −7.5 °C. |
| [Simulated pins](plan.txt) | 16 | 176 | Repeat the 11-read schedule on RTL and functional gates. |
| [Adapter retry](retry-plan.txt) | 8 | 56 | Read again on call 6 immediately after the failed refresh. |
| [Pin retry](pin-retry/plan.txt) | 16 | 192 | Retry on call 9 and decode the alarms against the actual bus transfers. |

The 48 ARM64 QEMU boots covered 472 reads. All eight stock retries on
simulated pins used the cache. Each patched retry made four transfers for
DS1621 or six for LM77, including auxiliary reads. These two driver paths
used a virtual adapter and functional simulation without propagation
delays. Guest time does not measure physical bus latency. Neither patch has
upstream confirmation.

## Check the archived inputs

Use Python 3.11 or newer from the checkout root. Set `kit` to the
[release download](../../../docs/current-release.md) for the [retry study](../../../docs/receive-retry.md).

```sh
kit=/path/to/Buscraft-receive-retry.zip
python3 -B -m experiments.build7.linux_retry.check_sources "$kit"
```

This checks the ZIP hash, all three plans and the common driver inputs.
[The generator](prepare.py) derives both retry guests from
[guest.c](../driver_matrix/guest.c), changes the expected kernel version
for the standalone control and extends the pin runner to 12 reads.
The check compares these sources, the firmware and the bench byte for
byte with the archive. To check the actual recordings too, extract the
ZIP into an empty folder and run `python3 -B verify.py` there.

## Generate new runs

Use a Linux ARM64 Docker environment, Git, tar, Python 3.11+ and Icarus
Verilog with `iverilog` and `vvp` on PATH. The original tool image is pinned
in [guest.py](../driver_matrix/guest.py). If it is absent, follow only the
two Docker image builds in the [Linux setup](../../linux_integration/README.md#reproduction-in-a-fresh-checkout)
and export `MATRIX_IMAGE=protocol-linux-integration:20261004`. The launcher
records the resolved image ID. Rebuilt images can have different hashes.

Supply [linux-7.3.8.tar.xz](https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.3.8.tar.xz)
and the matching `Buscraft-physical.zip` archive. Choose a new output directory
outside any Git checkout on a path shared with Docker. The build container
requests four CPUs and 5 GiB. Containers run offline.

```sh
sh experiments/build7/linux_retry/reproduce.sh \
  /path/to/linux-7.3.8.tar.xz /path/to/Buscraft-physical.zip /path/to/new-output
```

[The build](build.sh) checks the kernel archive SHA-256, compiles both
variants and reuses the adapter module. [The baseline check](check.py)
compares the pins to [Linux 6.12](../driver_matrix/), and [retry.py](retry.py)
checks the adapter-only retries. [The pin checker](pin-retry/verify.py)
compares each Linux call with the recorded transfers. [Eight altered
controls](pin-retry/negative.py) test whether invented readings, delayed
retries, extra traffic and missing alarms are rejected on each model.
The output records are `verified.json`, `standalone/report.json`,
`retry/report.json` and `pin-retry/report.json`.
