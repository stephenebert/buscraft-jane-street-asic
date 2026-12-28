# Did Linux ask again on mainline?

With the stock driver, Linux read 17 °C, waited 2.1 seconds and rejected a reply the driver couldn’t decode. About 2.86 ms after the error the next read returned **17 °C**. The second Buscraft engine was armed, and the wire stayed high. Starting at 31 °C gave the same sequence ending at **31 °C**.

[Mainline commit a79543c10b20](https://github.com/torvalds/linux/commit/a79543c10b2022bbe6bc557a4c2f945f3b959e9e) identified itself as Linux 7.4.0. Its [DHT11 source](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/iio/humidity/dht11.c#L141-L164) was byte-identical to the file tested on [Linux 7.3.8](../../dht11-live/README.md). The driver accepts the checksum of the five decimal bytes `50 0 24 5 79` and refreshes the timestamp before rejecting the nonzero temperature fraction. The next read sees a fresh timestamp on the old value. This reply was deliberately constructed. The experiment gives no estimate of how often a physical sensor might send it.

## Matched retries

For these four **additional** Verilator boots, the [438-word program](triple.py) had a third reply ready. Within each pair the emulated sensor and observer programs were identical. The only change in the driver was [moving the timestamp update](../../dht11-live/linux/comparison.diff) past the format check.

| Boot under `boot/full-rtl-` | Results in °C | Cumulative requests |
|---|---|---|
| `stock17` | 17, EIO, 17 | 1, 2, 2 |
| `comparison17` | 17, EIO, 25 | 1, 2, 3 |
| `stock31` | 31, EIO, 31 | 1, 2, 2 |
| `comparison31` | 31, EIO, 25 | 1, 2, 3 |

The comparison driver still returned EIO. It asked again on the next read and received **25 °C**. These tests exercised an immediate retry in simulation. They do not establish that a physical sensor would be ready to reply that soon.

## Original cases

The original 345-word target and 31-word observer ran on both Verilator and Icarus RTL. The nine schedules agreed with the prior study on values, errors, frames and request counts. On a fresh boot the immediate read after the unsupported frame returned zero without another request. A one-bit checksum change made the stock driver ask again. The fresh-boot case with the unsupported reply also ran on routed functional gates. Its 84 response edges matched both RTL simulations.

ARM64 Linux ran in QEMU with a simulated GPIO adapter. [The clock and pin conventions](../../dht11-live/REPLAY.md) are unchanged. Times in [results.csv](results.csv) use the guest clock for retry gaps. QEMU paused during reply generation. Verilator clocked through every long wait. Icarus skipped 2.1 seconds of released bus time for each of four long RTL waits, while Linux experienced the whole delay. These models assume an ideal pull-up and omit delay annotation.

## Check locally

From the repository root with Python 3.9 or later and Git, run

```sh
python3 -B experiments/mainline-sensors/dht/verify.py
```

The checker applies the three diffs to temporary copies of the [original runner and checker](../../dht11-live/). It checks [23 boots](recordings.zip), 58 reads and 41 wire transactions. Two negative tests then use altered copies. Compare `boot/full-rtl-stock17/` and `boot/full-rtl-comparison17/` in the ZIP. Search `linux.log` for `RETURN READ`, then inspect `link.jsonl` and `chip/pins.csv`. UIO3 marks each repeat request. The checker reassembles the firmware, checks the pins and guest intervals, and reproduces the CSV.

The ZIP contains the kernel configuration, build log, source and binary hash records, console output and traces. Host mount paths and container process IDs were removed from metadata. Icarus finish messages use a relative bench path, with the corresponding log digests updated. The verifier cross-checks recorded identities. It cannot inspect omitted binaries.

## Generate fresh recordings

Use the tools and local Docker image from the [original replay instructions](../../dht11-live/REPLAY.md#generate-new-runs). This build requests ten CPUs and 6 GiB. Set `LINUX_REPO` to an existing local Linux repository and `B7_PHYSICAL` to the absolute path of the Build 7 physical archive. Choose a Docker-shared scratch path. From this directory run

```sh
scratch=$(mktemp -d "$HOME/dht-replay.XXXXXXXX")
export LINUX_TAR="$scratch/linux.tar"
git -C "$LINUX_REPO" archive --format=tar "$(cat COMMIT)" > "$LINUX_TAR"
sh replay.sh "$scratch/run"
```

The [replay script](replay.sh) checks the archive commit, then the offline build checks [the archive hash](tar.sha) and both driver source hashes. The recorded run compiled the RTL and gates from locally available models checked against the same Build 7 hashes. The script extracts them from the physical archive. It runs the same cases serially. The original runs used concurrent guests. A second build and two spot checks reproduced the fresh-boot stock and 31 °C comparison results. The kernel and every file inside each ramdisk matched byte for byte. The compressed ramdisk hashes differed because of cpio inode numbers and permission bits for init. Timing and compiled simulator paths can also vary.
