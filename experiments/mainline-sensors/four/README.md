# Four thermometers on mainline Linux

I repeated [the four-thermometer test](../../four-thermometers/) on Linux commit `a79543c10b2022bbe6bc557a4c2f945f3b959e9e`. The kernel reported 7.4.0. Both drivers still read −0.5 °C incorrectly when the low alarm was on.

| Device | Alarm off | Alarm on | Stock reading with alarm on | With the local change |
|---|---|---|---:|---:|
| LM77 | `FFF8` | `FFF9` | 0 °C | −0.5 °C |
| LM92 | `FFC0` | `FFC1` | −0.437 °C | −0.5 °C |

In [the sample log](samples.csv), compare samples 3 and 4 of `A-stock`. The wrong readings moved when the two limits traded places. The alarm adds one to a negative signed word. Division by eight rounds toward zero. I replaced that division in each driver with an arithmetic right shift by three. Both drivers then reported −0.5 °C either way. At +0.5 °C every reading was correct in both builds.

## What I ran

Four independent arm64 QEMU guests used four virtual I²C adapters connected to one live Build 7 RTL simulation. I reused the [two placements and timings](../../four-thermometers/key.json), the [328-word program](../../four-thermometers/target.hex), and the [original scorer](../../four-thermometers/check.py). This was a replication with known inputs.

| Run | Boots across both builds | I²C transfers | Wrong readings, stock | Wrong readings, changed |
|---|---:|---:|---:|---:|
| Placements A and B | 16 | 416 | 8/48 | 0/48 |
| Separate aligned control, placement A | 8 | 208 | 4/24 | 0/24 |

Every read succeeded. In the aligned control I held limit writes until all four guests were ready. After each batch of writes, all four temperature reads shared the same 47 clock rises. The two kernels used the same configuration, adapter module and initial RAM disk. For each schedule the requests, pin recordings and exchanges matched byte for byte across kernels and against the earlier Linux 7.3.8 recording. The original aligned recording used functional gates. All new runs used RTL.

The firmware advances through settled temperatures by counting limit writes. The bridge omits guest idle time. These tests cover a fixed sequence on simulated sensors. They supply no board measurements, propagation-delay results or upstream confirmation.

## Check the recordings

From the repository root with Python 3.9 or newer, run

```sh
python3 -B experiments/mainline-sensors/four/verify.py
```

The [checker](verify.py) reassembles the firmware, decodes the pins and compares the Linux console readings with the predicted results. It reads [the recordings](recordings.zip) in memory. The archive includes the build log and kernel configuration. [Input hashes](inputs.json) identify the driver sources, binaries, container and local scripts. The checker does not boot a kernel.

## Optional live repeat

The [repeat script](repeat.py) needs Icarus Verilog, the exact cached arm64 Docker image in [build.sh](build.sh) and the Linux Git archive identified in [inputs.json](inputs.json). The image and archive are omitted. From the repository root, with a local Linux checkout and an unused output directory, run

```sh
git -C /path/to/linux archive --format=tar a79543c10b2022bbe6bc557a4c2f945f3b959e9e > /path/to/linux.tar
python3 -B experiments/mainline-sensors/four/repeat.py /path/to/linux.tar /path/to/new-directory
```

The [kernel build](kernel.sh) checks the archive and both driver edits. The [runner](live.py) uses the original guest, bench and schedulers. The repeat compares all readings and bus traces. Guest timestamps and archive metadata may vary.
