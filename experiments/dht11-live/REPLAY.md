# Checking the DHT11 recordings

From the repository root, use Python 3.9 or later with assertions enabled.

```sh
python3 -B experiments/dht11-live/verify.py
python3 -B experiments/dht11-live/negative.py
```

Both commands work in memory with the standard library. The [verifier](verify.py) checks 19 boots, 46 reads and 31 wire transactions against [results.csv](results.csv). It reassembles both programs, checks every recorded pin change and decodes Linux's pulse intervals. The [second command](negative.py) changes a console temperature and removes a repeat marker in separate copies. The checker must reject both, even after updating the altered pin file's digest.

## Follow a retry

In [recordings.zip](recordings.zip), compare `boot/full-rtl-primary/` with `boot/full-rtl-comparison/`. Each directory is one boot with two engines loaded once. No loader traffic occurs during observation.

1. In `linux.log`, look for `RETURN READ`. The [guest](linux/guest.c) prints the call number, start and end in nanoseconds, errno, temperature in millidegrees Celsius or `NA`, then GPIO state. Error 5 means EIO. The first two state fields count starts and releases. Both stay at one on the original driver's second read. In the comparison run both advance to two.
2. In `link.jsonl`, follow each start to the response and the next read. A repeated GPIO snapshot on a silent retry still describes the preceding transaction. The reader establishes that a new call took place.
3. In `chip/pins.csv`, UIO0 is the shared data wire. UIO2 falls when the observer sees a low. It samples every 2 µs. After 50 low samples it raises UIO1, and UIO3 too if this is a subsequent start. The longest simulated sensor low lasts 80 µs. After 42 response lows and their releases, UIO2 rises again. The [pin audit](chip/audit.py) predicts these transitions from the requested durations and programmed bytes. Python counts starts in `chip/commands.jsonl`. UIO3 is the independent repeat marker from engine 1.
4. Compare `chip/commands.jsonl` with the GPIO samples and driver diagnostics. The bench records 84 sensor transitions relative to host release. Linux samples 83 and prints 82 intervals. The last rise releases the wire after the driver has stopped listening. The maximum interval difference was 112 ns.

The driver tries other alignments after a decode error. Offset 1 starts on a low. At offset 0 the `05` example also passes the checksum with unsupported fields. The `02` example fails the fallback checksum and still produces the silent retry. The one-bit checksum control fails at both plausible alignments.

## Two clocks

The [adapter](linux/link_gpio.c) measures the host low. [QEMU pauses](linux/pace.py) while the running chip generates the next response. The guest schedules those edges relative to its own timer start. The response is buffered once per request. The chip rounds host durations to 20 ns clocks. The guest clock resolves 16 ns. The CSV separates bridge overhead from the retry gap, measured from one call's end to the next call's start.

- `full-rtl-*` used two-state Verilator, including all 105 million clocks in each 2.1-second wait.
- `rtl-*` used four-state Icarus. For the four long waits only, the chip skipped 2.1 seconds of released bus time. Linux experienced the full wait. Both models clocked every immediate retry.
- `gates-primary` used the routed functional netlist for the fresh-driver test only. The 84 response times match both RTL runs. All three simulations use an ideal pull-up without delay annotation.

The [local plan](PLAN.md) preceded these runs. The 17 °C and 31 °C controls came later. Development trials with wall-clock pacing or unmasked interrupts after Linux stopped listening are excluded. The recordings use instruction-counted guest time and honor interrupt masking.

## What the hashes cover

The archive contains the original `SHA256SUMS`, including names and hashes of omitted files. The archived measurements, Linux logs and loaded images are unchanged. I made host mount paths relative and replaced container names in 19 metadata files. I shortened the bench path in ten Icarus finish messages and updated those log hashes in `chip/result.json`. The verifier checks the packaged ZIP hash and compares unchanged files against the original checksums.

The checksum files under `out/` identify the original kernel, modules and ramdisks. The verifier cross-checks those records against the boot metadata and build logs. It cannot inspect the omitted binaries or reproduce a simulation from the recordings alone.

## Generate new runs

Use a fresh checkout on a Docker-shared path. Set `LINUX_TAR` to the absolute path of [linux-7.3.8.tar.xz](https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.3.8.tar.xz) and `B7_PHYSICAL` to [Buscraft-physical.zip](../../docs/current-release.md). Put Verilator with timing support, clang++, make, iverilog and vvp on PATH. The Linux ARM64 build container requests seven CPUs and 5 GiB. If the recorded image is unavailable, follow the two Docker builds in the [Linux setup](../linux_integration/README.md#reproduction-in-a-fresh-checkout) and export `DHT_IMAGE=protocol-linux-integration:20261004`. Build and boot containers run offline.

```sh
cd experiments/dht11-live
sh launch.sh
for model in verilator rtl
do
    for case_name in primary comparison valid checksum other expiry primed cached17 cached31
    do
        python3 -B run.py "$case_name" "$model" || exit 1
    done
done
python3 -B run.py primary gates
python3 -B verify.py boot/*/
```

[prep.sh](linux/prep.sh) checks the Linux source archive and original driver. [build.sh](linux/build.sh) applies the [local change](linux/comparison.diff) in a temporary build tree and checks the modified source hash. The portable [runner](run.py) combines the original launchers and finds chip models through the repository's Build 7 extractor. New runs use fresh directories under `boot/`. Passing directories to the verifier checks their behavior separately from the archived identities and CSV. The packaged launch sequence has not had a fresh end-to-end run. Rebuilt tools and guest scheduling can change hashes and times.
