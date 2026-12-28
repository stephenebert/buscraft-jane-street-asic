# How I read the thermometers

I started each Linux test with a fresh ARM64 guest in QEMU. The stock drivers chose the commands. My [module](slot_master.c) relayed one reset or one bit at a time. The simulator paused between requests, so guest delays tell me nothing about hardware conversion time.

I let Linux 5.6.0 and 7.3.8 search once with only DS18B20 A connected. In 7.3.8 `w1_therm` also checked power and resolution during discovery. Once the [guest](guest.c) reported A, the [adapter](adapter.py) connected B. I read A's `w1_slave` once.

The [controls](../multi/guest.c) reused both kernels and read each sensor in ID order. For the [DS2438 test](../current/linux/guest.c) I read `temperature` with `w1_ds2438` on mainline `7.4.0-mainline-a79543c10b20`.

## Rebuild the guests

Use Python 3.11 or newer and Docker with Linux ARM64 support, six CPUs and at least 3,100 MiB of memory. Run the two Docker builds in the [Linux setup](../../linux_integration/README.md#reproduction-in-a-fresh-checkout) or set `WARM_IMAGE` to an equivalent local image. I used GCC 12.2.0 and QEMU 7.2.22.

In a scratch copy of `experiments/warm-pair`, put [Linux 5.6](https://cdn.kernel.org/pub/linux/kernel/v5.x/linux-5.6.tar.xz) and [Linux 7.3.8](https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.3.8.tar.xz) in `linux/` and the [mainline archive](https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/snapshot/linux-a79543c10b2022bbe6bc557a4c2f945f3b959e9e.tar.gz) in `current/linux/`. Keep the original filenames. The scripts check the archive and driver hashes offline.

```sh
sh linux/rebuild.sh old
sh linux/rebuild.sh new
sh multi/rebuild.sh
sh current/linux/rebuild.sh
python3 -B linux/check_adapter.py
python3 -B multi/check_adapter.py
python3 -B current/linux/check_adapter.py
```

The checks use scripted sensors to test the drivers and relay independently of Buscraft. The commands write to `boot/` and `mock/` in each directory. [My build hashes](artifacts.sha256) are relative to `experiments/warm-pair`. Tool versions and file modes can change them. The guest C code and module use [GPL-2.0-only](../../robust_trigger/LICENSE.GPL-2.0).
