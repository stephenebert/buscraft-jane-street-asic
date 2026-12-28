# Replay the DHT11 readings

To check the saved runs, use [the offline verifier](../verify.py). The steps below let you check the inputs or watch Linux read the sensor again in a new simulation.

## Which change did I test?

I applied [the timestamp change](../../dht11-live/linux/comparison.diff) first. It moves the timestamp update past the format check. Then I applied [guard.diff](guard.diff) to that copy of `dht11.c`. In the whole-number DHT11 branch, humidity above 100% now returns `-EIO` before the driver stores either value. Applying the guard alone would still let a failed read refresh the timestamp.

The case names use `stock` for unmodified Linux, `comparison` for the timestamp change alone and `guarded` for both changes. Six `trace` boots add [two log messages](trace.diff) to the guarded driver so I can see the cache before and after a read. The driver still can’t read fractional DHT11 values.

## Check the inputs without booting Linux

Run the following commands from this directory with Git and Python 3.9 or later. Set `LINUX_REPO` to an existing Linux Git repository containing [the tested commit](../../mainline-sensors/dht/COMMIT). Leave Python assertions enabled. If you plan to boot Linux, choose scratch space that Docker can mount.

```sh
set -eu
scratch=$(mktemp -d "$HOME/dht-alignment.XXXXXXXX")
commit=$(cat ../../mainline-sensors/dht/COMMIT)
git -C "$LINUX_REPO" show "$commit:drivers/iio/humidity/dht11.c" > "$scratch/dht11.c"
python3 -B replay.py "$scratch/inputs" --prepare-only "$scratch/dht11.c"
```

[The replay script](replay.py) starts with [the earlier mainline setup](../../mainline-sensors/dht/prepare.py). It applies the [guest and runner changes](guest.diff) and the [interrupt control](edge.diff), then reads the six original `cases.json` plans from [recordings.zip](../recordings.zip). It checks the prepared files against `original.sha256` and reassembles both Buscraft programs for every boot. I got 151 matching input files and 294 matching program images.

## Boot Linux

For the next step, put Verilator with timing support, clang++, make, Bash and tar on your path. Use Docker with Linux ARM64 support and allow ten CPUs and 6 GiB for the kernel build. The [mainline build](../../mainline-sensors/dht/mainline.diff) keeps the image ID from [the original launcher](../../dht11-live/launch.sh). If you need to build the image, use the two `docker build` commands in [the Linux setup](../../linux_integration/README.md#reproduction-in-a-fresh-checkout), then run `export DHT_IMAGE=protocol-linux-integration:20261004`. Build and boot containers run without networking or image pulls.

Set `B7_PHYSICAL` to the absolute path of [Buscraft-physical.zip](../../../docs/current-release.md). The simulator uses the two RAM models in that archive and the RTL in this checkout. In the same shell, make a Linux source archive and try these five boots.

```sh
export LINUX_TAR="$scratch/linux.tar"
git -C "$LINUX_REPO" archive --format=tar "$commit" > "$LINUX_TAR"
python3 -B replay.py "$scratch/five" \
    --case stock-align0-tht --case stock-align1-tht --case comparison-align0-tht \
    --case guarded-align0-tht --case guarded-align1-tht
```

Look in `$scratch/five/edge/boot/full-rtl-stock-align1-tht/linux.log` for `RETURN READ`. The order `tht` means temperature, humidity, temperature. The first read failed. The next two returned zero. The observer saw one request in all. Compare `guarded-align1-tht`, where the observer saw a second request and the next reads returned 50% and 25 °C. In both runs the adapter withheld the first interrupt on each reply. All 84 transitions still appear on the wire.

To run all 147 boots, use a new destination and omit the case names.

```sh
python3 -B replay.py "$scratch/all"
```

Each boot gets its own directory under `GROUP/boot/full-rtl-TEST`. Find the group and test in [results.csv](../results.csv). The guest reads the channels in the order given in the plan. An uppercase letter requests a 2.1 second wait before that read. Other follow-up reads request a 1.8 ms wait. The host checks the returned values, errors, cumulative requests and pin traces. The expected values stay outside the guest.

I checked the prepared sources and firmware against the recordings and ran the post-boot checks on all 147 saved boots. I rebuilt Linux and ran the five cases above with this script. All five matched the recorded readings and request counts. The script runs one guest at a time. The original runs used several guests at once. Build hashes and guest timing can vary.
